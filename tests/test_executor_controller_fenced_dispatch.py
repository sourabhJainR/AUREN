"""End-to-end controller -> authenticated worker -> Vibe host execution."""
from pathlib import Path

from portable.execution_controller import ExecutionController
from portable.executor_worker_registry import ExecutorWorkerRegistry
from portable.fenced_executor_dispatch import (
    FencedExecutorDispatch,
    LocalVibeCodingHostExecutor,
    configure_fenced_executor_dispatch,
)


class FakeVibeCodingHost:
    def __init__(self):
        self.calls = []

    def run(self, workflow_id, intent, *, execution_plan=None):
        self.calls.append((workflow_id, intent, execution_plan))
        return {
            "schema_version": "auren-vibe-host-run-v1",
            "workflow_id": workflow_id,
            "digest": "b" * 64,
            "run_status": "accepted",
        }


def test_controller_dispatches_same_task_with_authenticated_fence_to_vibe_host(tmp_path: Path):
    database = tmp_path / ".auren" / "execution.sqlite3"
    registry = ExecutorWorkerRegistry(
        database,
        identity_verifier=lambda _proof: {
            "authenticated": True,
            "worker_id": "host-verified-worker",
            "capabilities": ["python", "vibe-coding"],
        },
    )
    registry.register({"opaque_host_attestation": "verified-by-host"})

    controller = ExecutionController(
        tmp_path,
        executor_readiness_provider=registry.for_task,
        executor_result_verifier=lambda _task, result: (
            isinstance(result, dict)
            and result.get("host_receipt_digest") == "b" * 64
            and result.get("vibe_host_report", {}).get("digest") == "b" * 64
        ),
    )
    vibe_host = FakeVibeCodingHost()
    host_executor = LocalVibeCodingHostExecutor(vibe_host)
    dispatch = FencedExecutorDispatch(
        host_executor,
        worker_registry=registry,
        fence_verifier=controller.verify_executor_fence,
        receipt_verifier=lambda _fence, result: (
            result.get("host_receipt_digest") == "b" * 64
            and result.get("vibe_host_report", {}).get("schema_version") == "auren-vibe-host-run-v1"
        ),
    )
    configure_fenced_executor_dispatch(dispatch)
    controller.register_handler(
        "portable.fenced_executor_dispatch",
        "portable.fenced_executor_dispatch:fenced_executor_handler",
        execution_class="read_only",
    )

    task = controller.submit(
        "portable.fenced_executor_dispatch",
        {
            "task": "Run the repository's governed implementation workflow",
            "required_executor_capabilities": ["python", "vibe-coding"],
            "execution_plan": {"revision": "exact-head"},
        },
        work_key="worker-vibe-end-to-end",
    )

    controller.run_once(task.id)

    completed = controller.task(task.id)
    assert completed is not None
    assert completed.id == task.id
    assert completed.state == "completed"
    assert completed.executor_worker_id == "host-verified-worker"
    assert len(vibe_host.calls) == 1
    workflow_id, intent, plan = vibe_host.calls[0]
    assert workflow_id.startswith("exec-")
    assert intent == "Run the repository's governed implementation workflow"
    assert plan == {"revision": "exact-head"}
