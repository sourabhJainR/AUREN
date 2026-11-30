# Network interruption and offline recovery

Network access is an explicit task requirement, not an assumption. A task that
needs remote access sets `requires_network: true` and the host injects a
`NetworkConnectivityMonitor.is_online` callback into `ExecutionController`.
The monitor performs bounded TCP probes against deployment-configured endpoints,
stores the last connectivity state and incident count in the controller's
SQLite database, and uses a short probe interval to avoid tight polling.

When the probe is offline, the controller moves the same task to
`waiting_for_network`, clears its lease, retains its task/work identity and
counts it against queue admission. A bounded supervisor cycle probes again and
returns the same task to `pending` only after connectivity is restored. Remote
MCP task inspection exposes the network wait reason.

A handler interrupted mid-operation may raise `NetworkUnavailable` with a
durable checkpoint. It must set `safe_to_resume=True` only when it knows the
remote operation did not commit or has a provider-enforced idempotency key.
The controller persists that checkpoint under the current lease fence before
releasing the task. The handler receives it on the next attempt as
`_auren_network_resume_checkpoint`. If the remote outcome is ambiguous, the
handler must set `safe_to_resume=False`; the controller moves the task to
`blocked_reconciliation` and never retries it automatically.

The connectivity probe is only a reachability signal. It is not proof that a
remote service is healthy or that a request succeeded. Use provider-native
idempotency, operation lookup, and authenticated receipts for consequential
side effects. Tasks that do not declare `requires_network` remain runnable
offline, so local planning, file work, and local-model tasks can continue.

## Host wiring

```python
from portable.execution_controller import ExecutionController
from portable.network_resilience import NetworkConnectivityMonitor

controller_root = "/var/lib/auren"
monitor = NetworkConnectivityMonitor(
    f"{controller_root}/.auren/execution.sqlite3",
    endpoints=(("your-egress-probe.example", 443),),
)
controller = ExecutionController(
    controller_root,
    network_status_provider=monitor.is_online,
)
```

Choose probe endpoints controlled by the deployment and appropriate for its
network policy. Do not hard-code a single public DNS provider in production.

## Always-on recovery while the host is running

When AUREN is hosted through the Remote MCP ASGI service, its lifespan startup
starts a dedicated durable-execution recovery worker alongside the existing
trigger dispatcher. It calls the canonical controller's bounded
`resume_pending(limit=10)` cycle at the configured dispatcher poll interval,
including while the queue is idle. Each pass rechecks waiting network tasks and
reconciles approval, quota, executor-readiness and eligible lease state. No new
MCP request is required to wake a task after connectivity returns.

The worker shares the service stop signal, is checked by the readiness endpoint,
and is joined during graceful shutdown. If its thread exits unexpectedly, a
subsequent service start recreates only the missing worker. Durable task and
checkpoint state remains in the controller database, so a host restart resumes
from stored state rather than creating replacement tasks.

This is process-level supervision, not a guarantee that a stopped machine can
run. Configure the MCP host itself as an OS-managed service with restart-on-
failure so the ASGI lifespan starts again after a machine or process restart.
The OS service manager is responsible for process resurrection; AUREN is
responsible for task reconciliation once the process is alive.

## Authenticated worker and Vibe Coding host bootstrap

The worker registry is an identity/capability registry only. It uses the same
`.auren/execution.sqlite3` file as the canonical controller and does not own a
queue. Create it with a trusted host identity verifier, then inject
`registry.for_task` as `executor_readiness_provider`. The verifier must derive
the canonical worker ID and capabilities from host-authenticated credentials or
attestation; never forward worker-supplied identity or capability fields as
claims.

For executor-bound tasks, inject a host receipt verifier as
`executor_result_verifier`. Construct `LocalVibeCodingHostExecutor` around the
configured Vibe Coding host, wrap it in `FencedExecutorDispatch` with the registry,
`controller.verify_executor_fence`, and a cryptographic host receipt verifier,
then call `configure_fenced_executor_dispatch` before starting the supervisor.
Register the importable handler reference
`portable.fenced_executor_dispatch:fenced_executor_handler`.

The controller chooses an eligible worker from the host-verified registry and
persists that worker ID with the task lease. Dispatch receives the original task
ID, worker ID, lease generation, and fencing token. The adapter checks the live
lease and worker registration before and after the Vibe host invocation, and
requires the host receipt verifier to approve the result. The controller performs
a second result-verification gate before marking the task complete. The Vibe
workflow ID is derived from the stable task ID, not the lease generation, so a
recovered attempt resumes the same Vibe host workflow/checkpoint.

All identity, receipt, and fence verifier callbacks are trusted bootstrap
dependencies. Missing or failed verification blocks execution; the worker never
chooses its own canonical identity or declares its own success.

## Persistent supervisor connectivity recovery

`PersistentSupervisorDaemon` now wires a connectivity provider into the canonical
`ExecutionController`. By default it creates `NetworkConnectivityMonitor`
against the same `.auren/execution.sqlite3` database, so connectivity state
and incidents survive daemon/controller restarts. Deployments with a trusted
network health probe can inject `network_status_provider` instead.

Each daemon checkpoint asks the controller to wake network-waiting tasks. The controller checks for waiting work before probing, so idle local-only runs do not generate connectivity traffic. A task
returns to the pending queue only after the provider reports `True`; its task
ID and durable handler checkpoint remain unchanged. Probe success is only a
connectivity signal: the handler's authenticated operation receipt and existing
idempotency/reconciliation rules still determine whether a remote effect
succeeded. A missing or failing probe remains fail-closed for tasks marked
`requires_network`.

This recovery runs only while AUREN's own daemon is running. It does not keep an
external chat client alive or guarantee process restart after the host itself
stops; process/service management remains an operator deployment responsibility.
