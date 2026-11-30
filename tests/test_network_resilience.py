"""Network-loss recovery tests for the canonical execution controller."""
from pathlib import Path
import sqlite3

from portable.execution_controller import ExecutionController
from portable.network_resilience import NetworkUnavailable


_CALLS = {}


def offline_handler(payload):
    _CALLS.setdefault("offline", []).append(payload.get("_auren_network_resume_checkpoint"))
    return {"success": True, "evidence": ["network-recovered"]}


def checkpoint_handler(payload):
    _CALLS.setdefault("checkpoint", []).append(payload)
    if len(_CALLS["checkpoint"]) == 1:
        raise NetworkUnavailable(
            "remote fetch interrupted", checkpoint={"cursor": "page-3", "etag": "v7"},
            safe_to_resume=True,
        )
    checkpoint = payload["_auren_network_resume_checkpoint"]["checkpoint"]
    assert checkpoint == {"cursor": "page-3", "etag": "v7"}
    return {"success": True, "evidence": ["verified-resume"]}


def ambiguous_handler(_payload):
    _CALLS.setdefault("ambiguous", []).append("called")
    raise NetworkUnavailable(
        "connection dropped after request submission", checkpoint={"request_id": "r-1"},
        safe_to_resume=False,
    )


def _controller(tmp_path: Path, online):
    controller = ExecutionController(tmp_path, network_status_provider=lambda: online["value"])
    return controller


def test_offline_task_waits_without_claim_and_resumes_same_identity(tmp_path: Path):
    online = {"value": False}
    _CALLS.pop("offline", None)
    controller = _controller(tmp_path, online)
    controller.register_handler("tests.test_network_resilience.offline_handler", offline_handler, execution_class="read_only")
    task = controller.submit(
        "tests.test_network_resilience.offline_handler", {"requires_network": True, "intent": "fetch"},
        work_key="network-offline-same-task",
    )
    assert controller.run_once(task.id) is None
    waiting = controller.task(task.id)
    assert waiting is not None and waiting.state == "waiting_for_network"
    assert waiting.network_wait_reason
    assert controller.queue_admission_snapshot()["pending_tasks"] == 1
    assert _CALLS.get("offline", []) == []

    online["value"] = True
    assert controller.wake_waiting_network_tasks() == [task.id]
    controller.resume_pending(limit=1)
    completed = controller.task(task.id)
    assert completed is not None and completed.state == "completed"
    assert completed.id == task.id
    assert len(_CALLS["offline"]) == 1


def test_mid_operation_network_loss_persists_checkpoint_before_resume(tmp_path: Path):
    online = {"value": True}
    _CALLS.pop("checkpoint", None)
    controller = _controller(tmp_path, online)
    controller.register_handler("tests.test_network_resilience.checkpoint_handler", checkpoint_handler, execution_class="read_only")
    task = controller.submit(
        "tests.test_network_resilience.checkpoint_handler", {"requires_network": True},
        work_key="network-checkpoint-resume",
    )
    assert controller.run_once(task.id) is None
    paused = controller.task(task.id)
    assert paused is not None and paused.state == "waiting_for_network"
    assert paused.payload["_auren_network_resume_checkpoint"]["checkpoint"]["cursor"] == "page-3"
    controller.resume_pending(limit=1)
    final = controller.task(task.id)
    assert final is not None and final.state == "completed"
    assert final.id == task.id
    assert len(_CALLS["checkpoint"]) == 2


def test_ambiguous_remote_outcome_is_blocked_not_replayed(tmp_path: Path):
    online = {"value": True}
    _CALLS.pop("ambiguous", None)
    controller = _controller(tmp_path, online)
    controller.register_handler("tests.test_network_resilience.ambiguous_handler", ambiguous_handler, execution_class="read_only")
    task = controller.submit(
        "tests.test_network_resilience.ambiguous_handler", {"requires_network": True},
        work_key="network-ambiguous-no-replay",
    )
    assert controller.run_once(task.id) is None
    blocked = controller.task(task.id)
    assert blocked is not None and blocked.state == "blocked_reconciliation"
    controller.resume_pending(limit=10)
    assert _CALLS["ambiguous"] == ["called"]


def test_network_monitor_persists_offline_and_recovery_state(tmp_path: Path, monkeypatch):
    from portable.network_resilience import NetworkConnectivityMonitor

    class FakeSocket:
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False

    online = {"value": False}

    def fake_connect(_address, timeout):
        if not online["value"]:
            raise OSError("offline")
        return FakeSocket()

    monkeypatch.setattr("socket.create_connection", fake_connect)
    monitor = NetworkConnectivityMonitor(
        tmp_path / "controller.sqlite3", endpoints=(("probe.invalid", 443),),
        failure_threshold=1, recovery_threshold=1, minimum_probe_interval_seconds=0.25,
    )
    assert monitor.probe(force=True).online is False
    assert monitor.status()["incident_count"] >= 1
    online["value"] = True
    assert monitor.probe(force=True).online is True
    assert monitor.status()["online"] is True


def test_offline_probe_never_revokes_another_workers_live_lease(tmp_path: Path):
    online = {"value": True}
    controller = _controller(tmp_path, online)
    controller.register_handler(
        "tests.test_network_resilience.offline_handler", offline_handler, execution_class="read_only"
    )
    task = controller.submit(
        "tests.test_network_resilience.offline_handler", {"requires_network": True},
        work_key="network-live-lease-preserved",
    )
    claimed = controller._claim(task.id)
    assert claimed is not None and claimed.lease_token
    online["value"] = False
    assert controller.run_once(task.id) is None
    with sqlite3.connect(controller.db_path) as db:
        state, token, generation = db.execute(
            "SELECT state,lease_token,lease_generation FROM tasks WHERE id=?", (task.id,)
        ).fetchone()
    assert state == "running"
    assert token == claimed.lease_token
    assert generation == claimed.lease_generation


def test_safe_checkpoint_survives_controller_restart_and_resumes_same_task(tmp_path: Path):
    """A fresh controller process must resume the durable checkpoint, not replay from zero."""
    online = {"value": True}
    _CALLS.pop("checkpoint", None)

    first_controller = _controller(tmp_path, online)
    first_controller.register_handler(
        "tests.test_network_resilience.checkpoint_handler",
        checkpoint_handler,
        execution_class="read_only",
    )
    submitted = first_controller.submit(
        "tests.test_network_resilience.checkpoint_handler",
        {"requires_network": True},
        work_key="network-checkpoint-process-restart",
    )
    assert first_controller.run_once(submitted.id) is None

    interrupted = first_controller.task(submitted.id)
    assert interrupted is not None
    assert interrupted.state == "waiting_for_network"
    assert interrupted.payload["_auren_network_resume_checkpoint"]["checkpoint"] == {
        "cursor": "page-3",
        "etag": "v7",
    }

    # Re-open the same durable controller database as a new service instance.
    restarted_controller = _controller(tmp_path, online)
    restarted_controller.register_handler(
        "tests.test_network_resilience.checkpoint_handler",
        checkpoint_handler,
        execution_class="read_only",
    )
    restarted_controller.resume_pending(limit=1)

    resumed = restarted_controller.task(submitted.id)
    assert resumed is not None
    assert resumed.id == submitted.id
    assert resumed.state == "completed"
    assert len(_CALLS["checkpoint"]) == 2
    assert _CALLS["checkpoint"][1]["_auren_network_resume_checkpoint"]["checkpoint"] == {
        "cursor": "page-3",
        "etag": "v7",
    }

def test_network_recovery_does_not_probe_when_no_tasks_are_waiting(tmp_path: Path):
    def unexpected_probe():
        raise AssertionError("connectivity should not be probed without waiting network tasks")

    controller = ExecutionController(tmp_path, network_status_provider=unexpected_probe)
    assert controller.wake_waiting_network_tasks() == []
