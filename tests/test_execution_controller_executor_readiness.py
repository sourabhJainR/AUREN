"""Controller integration tests for durable executor waiting and recovery."""
from pathlib import Path

from portable.execution_controller import ExecutionController


def test_missing_executor_keeps_task_durable_and_resumes_same_identity(tmp_path: Path):
    calls = []
    readiness = {"state": "WAITING_FOR_EXECUTOR", "eligible_worker_ids": (), "reason": "no eligible worker"}

    def handler(payload):
        calls.append(payload["id"])
        calls.append(payload["auren_executor_fence"]["worker_id"])
        return {"success": True, "detail": "executed", "evidence": [payload["id"]]}

    controller = ExecutionController(
        tmp_path, executor_readiness_provider=lambda _task: readiness,
        executor_result_verifier=lambda _task, result: result.get("success") is True,
    )
    controller.register_handler("tests.executor_bridge_handler", handler, execution_class="read_only")
    task = controller.submit(
        "tests.executor_bridge_handler",
        {"id": "same-task", "required_executor_capabilities": ["python", "linux"]},
        work_key="executor-bridge-stable-work",
    )

    assert controller.run_once(task.id) is None
    waiting = controller.task(task.id)
    assert waiting is not None
    assert waiting.state == "waiting_for_executor"
    assert waiting.executor_wait_reason == "no eligible worker"
    assert waiting.id == task.id
    assert controller.queue_admission_snapshot()["pending_tasks"] == 1
    assert calls == []

    readiness.update(state="READY", eligible_worker_ids=("worker-a",), reason="")
    assert controller.wake_waiting_executor_tasks() == [task.id]
    assert controller.task(task.id).state == "pending"

    controller.resume_pending(limit=1)
    completed = controller.task(task.id)
    assert completed is not None
    assert completed.id == task.id
    assert completed.state == "completed"
    assert calls == ["same-task", "worker-a"]


def test_executor_requirements_fail_closed_without_trusted_provider(tmp_path: Path):
    calls = []

    def handler(payload):
        calls.append(payload["id"])
        return {"success": True, "detail": "executed", "evidence": [payload["id"]]}

    controller = ExecutionController(tmp_path)
    controller.register_handler("tests.executor_bridge_handler", handler, execution_class="read_only")
    task = controller.submit(
        "tests.executor_bridge_handler",
        {"id": "blocked", "required_executor_capabilities": ["python"]},
        work_key="executor-bridge-no-provider",
    )

    assert controller.run_once(task.id) is None
    stored = controller.task(task.id)
    assert stored is not None
    assert stored.state == "waiting_for_executor"
    assert stored.executor_wait_reason == "trusted executor readiness provider is unavailable"
    assert calls == []
