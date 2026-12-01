# Multi-origin parallel workspace execution

Status: validated origin descriptor and deterministic provisioning-plan admission implemented in PR #1472. Actual provisioning, controller persistence/scheduling, host isolation, workbench and end-to-end concurrency remain pending.

## Canonical ownership

Use the existing ExecutionController, task graph/DAG, Guard, budget accounting, durable task/workspace registry, evidence ledger, leases and supervisor. This capability must not create a second queue, controller, task database or approval authority. Workbench UI is a projection of canonical state.

## Task origin descriptor

Persist a validated origin before provisioning: canonical repository identity; credential-scope ID (never credential material); source type/ref and resolved immutable SHA; optional target repository/ref; host and isolation adapter; task/dependency IDs; owned paths, capabilities, budget, deadline, cleanup policy and acceptance rows. Mutable refs are resolved and pinned at admission; refresh creates new provenance and invalidates affected evidence.

## Scheduling and isolation

Schedule dependency-free tasks concurrently within controller resource limits. Provision dedicated same-repository worktrees or isolated cross-repository clones. Verify canonical identity, SHA, filesystem root and isolation capabilities before granting scope. Never share mutable paths. Host isolation is required for untrusted execution. Credentials remain repository/operation scoped. Dirty/drifted reuse fails closed and uncertain cancellation preserves evidence.

## Dependencies and integration

Represent dependencies as graph edges with typed artifact contracts. Downstream tasks consume immutable, verified commit/artifact refs and provenance. Integration is distinct, opt-in and Guarded: verify destination, source SHA, scope, conflicts, dependency receipts, security/review requirements, acceptance and exact-head CI; serialize writes per destination. No automatic merge or cleanup on failure.

## Lifecycle and operator surface

Expose origin, workspace, worker, phase, changed paths, graph, budget/deadline, CI/evidence, conflict, recovery and cleanup from canonical state. Controls are typed controller commands, not direct UI writes. Reconnect/restart reconciles remote truth and fencing before resume.

## Acceptance matrix

1. Two independent branches in one repository execute concurrently in distinct worktrees.
2. Three tasks across at least two repositories and distinct refs run concurrently, with repo-specific credentials and scope.
3. PR-head admission pins SHA and rejects drift/replay.
4. Unauthorized repo/ref, missing/expired permission and cross-repository secret access deny before side effects.
5. Traversal, symlink escape, identity mismatch and stale fencing are rejected.
6. Duplicate provisioning, simultaneous admission, conflicting edits and integration races reconcile deterministically.
7. Verified immutable dependency handoffs only; failed/blocked dependencies prevent downstream mutation.
8. Cancellation, budget exhaustion, crash, restart, reconnect and cleanup uncertainty recover without duplicate effects.
9. Integration validates destination, provenance, scope, review, acceptance and exact-head CI; rollback preserves evidence.
10. Demonstrate operator navigation from task/origin/workspace/worker/commits/evidence/review to integration.

## Delivery slices

1. Origin descriptor and deterministic admission plan are in PR #1472; controller binding and persistence remain pending.
2. Same-repository worktree and cross-repository clone adapters with scope/capability checks.
3. Parallel DAG scheduling, leases/fencing, idempotent provisioning and recovery.
4. Workbench projection and typed controls.
5. Guarded integration, conflict detection and evidence.
6. Fault-injection/security acceptance and concurrency benchmark.

Related: #1469, #1217, #696, #1055, #1038, #913, #1436, #1256, #1258.
