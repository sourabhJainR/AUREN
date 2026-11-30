# Multi-origin parallel workspace execution

Status: implementation contract; adapter-level implementation and end-to-end acceptance remain pending.

## Canonical ownership

Use the existing ExecutionController, task graph/DAG, Guard, budget accounting, durable task/workspace registry, evidence ledger, leases and supervisor. This capability must not create a second queue, controller, task database or approval authority. Workbench UI is a projection of canonical state.

## Task origin descriptor

A task workspace must persist a validated origin descriptor before provisioning:

- canonical repository identity (normalized URL and provider/repository ID when available)
- access/credential scope identifier (never credential material)
- source type: branch, tag, commit, pull-request head, existing local workspace, or task-produced branch
- source ref and resolved immutable source SHA
- target repository identity and target ref for proposed integration
- workspace provider/host and isolation adapter identity
- task and parent/dependency IDs, owner/worker, lease generation and fencing token
- declared allowed paths, capabilities, budget, deadline, cleanup policy and acceptance rows

Mutable refs are resolved and pinned at admission. Refreshing a ref creates a new provenance record and invalidates affected evidence; it must not silently change an admitted task's source.

## Scheduling and isolation

- Schedule dependency-free tasks concurrently within controller resource limits.
- Provision a dedicated worktree for same-repository work or an isolated clone/workspace for a different repository.
- Verify canonical repository identity, resolved SHA, filesystem root and isolation capabilities before granting write scope.
- Never share mutable worktree paths between workers. Detect duplicate provisioning with controller-owned idempotency keys.
- Host-enforced isolation is required for untrusted execution; repository/path adapter guards alone are not a sandbox.
- Credentials are scoped to repository and operation, never copied between workspace boundaries. Secrets are not embedded in task output or logs.
- Dirty or drifted workspace reuse fails closed until reconciled. Preserve workspace evidence on uncertain cancellation or cleanup.

## Dependencies and handoff

Represent dependencies as graph edges with typed artifact contracts. Downstream tasks consume immutable, verified commit/artifact references and provenance; a worker's self-reported success is not sufficient. A task-produced branch may be used as an origin only after the controller validates ownership, task identity, exact SHA, evidence and scope.

## Integration

Integration is a distinct guarded phase. Check destination identity/ref, source SHA, path scope, conflict status, dependency receipts, security/review requirements, acceptance evidence and exact-head CI. Serialize writes/merge operations for each destination. Cross-repository integration is explicit and must not infer permission from source repository access. No automatic merge or cleanup on failure; preserve workspaces until safe cleanup is authorized by policy.

## Lifecycle and operator surface

Expose canonical state for repo/ref/SHA, workspace location/adapter, task/worker, phase, changed paths, dependency graph, budget/deadline, CI/evidence, conflict, recovery and cleanup. Controls (pause, cancel, resume, approve, retry, integration, cleanup) are typed controller commands and Guard-authorized, not direct UI writes. Reconnect/restart reconciles remote truth and fencing before worker resumption.

## Acceptance test matrix

1. Two independent branches in one repository execute concurrently in distinct worktrees.
2. Three tasks across at least two repositories and distinct source refs run concurrently, with repo-specific credentials and scope.
3. PR head admission pins SHA and rejects drift/replay.
4. Unauthorized repository/ref, missing permission, credential expiration and cross-repository secret access deny before side effects.
5. Path traversal, symlink escape, identity mismatch and stale fencing are rejected.
6. Duplicate provisioning, simultaneous task admission, overlapping path edits and integration races reconcile deterministically.
7. Dependency handoff accepts only verified immutable outputs; failure/blocked dependency prevents downstream mutation.
8. Cancellation, budget exhaustion, worker crash, controller restart, host reconnect and cleanup uncertainty recover without duplicate consequential effects.
9. Integration verifies destination, source provenance, scope, review, acceptance and exact-head CI; rollback preserves task/workspace/evidence records.
10. Demonstrate end-to-end operator navigation from task to repo origin, workspace, worker, commits, evidence, review and integration.

## Delivery slices

1. Origin descriptor schema, canonical registry/controller contracts and validation.
2. Provisioning adapters for same-repo worktrees and cross-repo clones with scope/capability checks.
3. Parallel DAG scheduling, leases/fencing, idempotent provisioning and recovery.
4. Multi-repo workbench projection and typed controls.
5. Guarded integration, conflict detection and evidence.
6. Fault-injection/security acceptance and measured concurrency benchmark.

Related: #1469, #1217, #696, #1055, #1038, #913, #1436, #1256, #1258.
