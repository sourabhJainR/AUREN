"""Controller integration tests for durable executor waiting and recovery."""
import tempfile
import unittest
from pathlib import Path

from portable.execution_controller import ExecutionController


class ExecutionControllerExecutorReadinessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_missing_executor_waits_then_resumes_same_task_with_fence(self):
        calls = []
        readiness = {"state": "WAITING_FOR_EXECUTOR", "eligible_worker_ids": (), "reason": "no eligible worker"}

        def handler(request):
            calls.append(request["id"])
            calls.append(request["auren_executor_fence"]["worker_id"])
            return {"success": True, "detail": "executed", "evidence": [request["id"]]}

        controller = ExecutionController(
            self.root, executor_readiness_provider=lambda _task: readiness,
            executor_result_verifier=lambda _task, result: result.get("success") is True,
        )
        controller.register_handler("tests.executor_bridge_handler", handler, execution_class="read_only")
        task = controller.submit(
            "tests.executor_bridge_handler",
            {"id": "same-task", "required_executor_capabilities": ["python", "linux"]},
            work_key="executor-bridge-stable-work",
        )
        self.assertIsNone(controller.run_once(task.id))
        waiting = controller.task(task.id)
        self.assertIsNotNone(waiting)
        self.assertEqual(waiting.state, "waiting_for_executor")
        self.assertEqual(waiting.executor_wait_reason, "no eligible worker")
        self.assertEqual(waiting.id, task.id)
        self.assertEqual(controller.queue_admission_snapshot()["pending_tasks"], 1)
        self.assertEqual(calls, [])

        readiness.update(state="READY", eligible_worker_ids=("worker-a",), reason="")
        self.assertEqual(controller.wake_waiting_executor_tasks(), [task.id])
        self.assertEqual(controller.task(task.id).state, "pending")
        controller.resume_pending(limit=1)
        completed = controller.task(task.id)
        self.assertIsNotNone(completed)
        self.assertEqual(completed.id, task.id)
        self.assertEqual(completed.state, "completed")
        self.assertEqual(calls, ["same-task", "worker-a"])

    def test_missing_trusted_provider_fails_closed(self):
        calls = []

        def handler(request):
            calls.append(request["id"])
            return {"success": True, "detail": "executed", "evidence": [request["id"]]}

        controller = ExecutionController(self.root)
        controller.register_handler("tests.executor_bridge_handler", handler, execution_class="read_only")
        task = controller.submit(
            "tests.executor_bridge_handler",
            {"id": "blocked", "required_executor_capabilities": ["python"]},
            work_key="executor-bridge-no-provider",
        )
        self.assertIsNone(controller.run_once(task.id))
        stored = controller.task(task.id)
        self.assertIsNotNone(stored)
        self.assertEqual(stored.state, "waiting_for_executor")
        self.assertEqual(stored.executor_wait_reason, "trusted executor readiness provider is unavailable")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
