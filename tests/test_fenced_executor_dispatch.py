"""Fenced dispatch must bind the live controller lease and host receipt."""
from portable.fenced_executor_dispatch import FencedExecutorDispatch


class Registry:
    def is_active(self, worker_id, *, required_capabilities=frozenset()):
        return worker_id == "verified-worker" and required_capabilities == frozenset({"python"})


def _payload():
    return {
        "task": "run governed work",
        "required_executor_capabilities": ["python"],
        "auren_executor_fence": {
            "task_id": "task-123",
            "worker_id": "verified-worker",
            "lease_generation": 4,
            "lease_token": "a" * 32,
        },
    }


def test_dispatch_passes_only_after_live_fence_and_receipt_verification():
    seen = []
    adapter = FencedExecutorDispatch(
        lambda payload: {"host_receipt": "signed"},
        worker_registry=Registry(),
        fence_verifier=lambda fence: seen.append(("fence", dict(fence))) or True,
        receipt_verifier=lambda fence, result: result.get("host_receipt") == "signed",
    )
    assert adapter(_payload()) == {"host_receipt": "signed"}
    assert len(seen) == 2


def test_dispatch_rejects_stale_fence_before_host_execution():
    invoked = []
    adapter = FencedExecutorDispatch(
        lambda payload: invoked.append(True) or {"host_receipt": "signed"},
        worker_registry=Registry(),
        fence_verifier=lambda fence: False,
        receipt_verifier=lambda fence, result: True,
    )
    try:
        adapter(_payload())
    except PermissionError:
        pass
    else:
        raise AssertionError("stale lease fence must be rejected")
    assert invoked == []


def test_dispatch_rejects_unverified_host_receipt():
    adapter = FencedExecutorDispatch(
        lambda payload: {"status": "completed"},
        worker_registry=Registry(),
        fence_verifier=lambda fence: True,
        receipt_verifier=lambda fence, result: False,
    )
    try:
        adapter(_payload())
    except PermissionError:
        pass
    else:
        raise AssertionError("worker-authored success must not be accepted")

def test_local_vibe_host_adapter_binds_workflow_to_task_and_lease_generation():
    from portable.fenced_executor_dispatch import LocalVibeCodingHostExecutor

    class Host:
        def __init__(self):
            self.calls = []

        def run(self, workflow_id, intent, *, execution_plan=None):
            self.calls.append((workflow_id, intent, execution_plan))
            return {
                "schema_version": "auren-vibe-host-run-v1",
                "workflow_id": workflow_id,
                "digest": "a" * 64,
                "run_status": "accepted",
            }

    host = Host()
    adapter = LocalVibeCodingHostExecutor(host)
    payload = _payload()
    payload["execution_plan"] = {"revision": "abc"}
    result = adapter(payload)
    assert result["host_receipt_digest"] == "a" * 64
    assert host.calls[0][1:] == ("run governed work", {"revision": "abc"})
    assert host.calls[0][0].startswith("exec-")
