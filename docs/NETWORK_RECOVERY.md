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
