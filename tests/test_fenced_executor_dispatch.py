"""Fenced dispatch must bind the live controller lease and host receipt."""
import unittest

from portable.fenced_executor_dispatch import FencedExecutorDispatch, LocalVibeCodingHostExecutor


class Registry:
    def is_active(self, worker_id, *, required_capabilities=frozenset()):
        return worker_id == "verified-worker" and required_capabilities == frozenset({"python"})


def payload():
    return {
        "task": "run governed work",
        "required_executor_capabilities": ["python"],
        "auren_executor_fence": {
            "task_id": "task-123", "worker_id": "verified-worker",
            "lease_generation": 4, "lease_token": "a" * 32,
        },
    }


class FencedExecutorDispatchTests(unittest.TestCase):
    def test_dispatch_requires_live_fence_and_verified_receipt(self):
        seen = []
        adapter = FencedExecutorDispatch(
            lambda request: {"host_receipt": "signed"}, worker_registry=Registry(),
            fence_verifier=lambda fence: seen.append(dict(fence)) or True,
            receipt_verifier=lambda fence, result: result.get("host_receipt") == "signed",
        )
        self.assertEqual(adapter(payload()), {"host_receipt": "signed"})
        self.assertEqual(len(seen), 2)

    def test_stale_fence_is_rejected_before_host_invocation(self):
        invoked = []
        adapter = FencedExecutorDispatch(
            lambda request: invoked.append(True) or {"host_receipt": "signed"},
            worker_registry=Registry(), fence_verifier=lambda fence: False,
            receipt_verifier=lambda fence, result: True,
        )
        with self.assertRaises(PermissionError):
            adapter(payload())
        self.assertEqual(invoked, [])

    def test_unverified_host_receipt_is_rejected(self):
        adapter = FencedExecutorDispatch(
            lambda request: {"status": "completed"}, worker_registry=Registry(),
            fence_verifier=lambda fence: True, receipt_verifier=lambda fence, result: False,
        )
        with self.assertRaises(PermissionError):
            adapter(payload())

    def test_local_vibe_host_adapter_binds_workflow_to_task_attempt(self):
        class Host:
            def __init__(self):
                self.calls = []

            def run(self, workflow_id, intent, *, execution_plan=None):
                self.calls.append((workflow_id, intent, execution_plan))
                return {"schema_version": "auren-vibe-host-run-v1", "workflow_id": workflow_id,
                        "digest": "a" * 64, "run_status": "accepted"}

        host = Host()
        request = payload()
        request["execution_plan"] = {"revision": "abc"}
        result = LocalVibeCodingHostExecutor(host)(request)
        self.assertEqual(result["host_receipt_digest"], "a" * 64)
        self.assertEqual(host.calls[0][1:], ("run governed work", {"revision": "abc"}))
        self.assertTrue(host.calls[0][0].startswith("exec-"))
        retry = payload()
        retry["auren_executor_fence"]["lease_generation"] = 5
        retry["auren_executor_fence"]["lease_token"] = "b" * 32
        LocalVibeCodingHostExecutor(host)(retry)
        self.assertEqual(host.calls[1][0], host.calls[0][0])


if __name__ == "__main__":
    unittest.main()
