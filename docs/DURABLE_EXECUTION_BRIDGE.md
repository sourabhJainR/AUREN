# Durable external execution bridge

AUREN's remote execution bridge is a worker adapter around the canonical task
controller, not a second orchestrator. The initial queue primitive is
`portable/durable_execution_queue.py`.

## Current implementation boundary

The SQLite queue persists execution envelopes, task state, attempts, leases,
checkpoints, terminal outcomes and worker receipts. It supports capability-aware
claiming, lease heartbeats, expiry recovery, cancellation, and HMAC receipt
signatures bound to task identity and the pinned base SHA.

A task with no suitable online worker remains `waiting_for_executor`. An
expired lease is re-queued until its attempt budget is exhausted. A stale worker
cannot checkpoint or complete after its lease has been superseded.

## Important security boundary

This queue is not a sandbox. It does not launch processes, clone repositories,
grant credentials, enforce allowed paths, or prove that a worker's claims are
true. A production host must enforce those controls at the OS/process boundary,
keep signing keys outside task payloads, register/revoke worker identities,
and independently verify artifacts and test output. A worker-signed receipt
proves possession of a key, not correctness of the reported test run.

SQLite is suitable for a single-host durable queue. Multi-host deployment needs
a shared transactional database or a carefully specified queue service; do not
put a SQLite file on an arbitrary network filesystem and assume distributed
locking is safe.

## Next integration slices

1. Adapt the canonical ExecutionController to enqueue envelopes and map durable
   queue states to StateGraph states without creating a second source of truth.
2. Add authenticated worker registration, capability heartbeats and revocation.
3. Implement isolated checkout/process execution with OS-level path and network
   controls, bounded output, cancellation and artifact capture.
4. Verify receipt provenance against runner identity, exact PR head and artifact
   hashes; stale SHA evidence must never satisfy a newer head.
5. Add CLI/console visibility and end-to-end CI, restart, race and security tests.

Until these adapters and tests are complete, this is a queue foundation only,
not a production-ready remote execution service.
