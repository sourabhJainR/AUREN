"""Network-loss recovery tests for the canonical execution controller."""
from pathlib import Path

from portable.execution_controller import ExecutionController
from portable.network_resilience import NetworkUnavailable


def _controller(tmp_path: Path, online):
    controller = ExecutionController(tmp_path, network_status_provider=lambda: online["value"])
    return controller


def test_offline_task_waits_without_claim_and_resumes_same_identity(tmp_path: Path):
    online = {"value": False}
    calls = []

    def handler(payload):
        calls.append(payload.get("_auren_network_resume_checkpoint"))
        return {"success": True, "evidence": ["network-recovered"]}

    controller = _controller(tmp_path, online)
    controller.register_handler("tests.network_recovery_handler", handler, execution_class="read_only")
    task = controller.submit(
        "tests.network_recovery_handler", {"requires_network": True, "intent": "fetch"},
        work_key="network-offline-same-task",
    )
    assert controller.run_once(task.id) is None
    waiting = controller.task(task.id)
    assert waiting is not None and waiting.state == "waiting_for_network"
    assert waiting.network_wait_reason
    assert controller.queue_admission_snapshot()["pending_tasks"] == 1
    assert calls == []

    online["value"] = True
    assert controller.wake_waiting_network_tasks() == [task.id]
    controller.resume_pending(limit=1)
    completed = controller.task(task.id)
    assert completed is not None and completed.state == "completed"
    assert completed.id == task.id
    assert len(calls) == 1


def test_mid_operation_network_loss_persists_checkpoint_before_resume(tmp_path: Path):
    online = {"value": True}
    calls = []

    def handler(payload):
        calls.append(payload)
        if len(calls) == 1:
            raise NetworkUnavailable(
                "remote fetch interrupted", checkpoint={"cursor": "page-3", "etag": "v7"},
                safe_to_resume=True,
            )
        checkpoint = payload["_auren_network_resume_checkpoint"]["checkpoint"]
        assert checkpoint == {"cursor": "page-3", "etag": "v7"}
        return {"success": True, "evidence": ["verified-resume"]}

    controller = _controller(tmp_path, online)
    controller.register_handler("tests.network_checkpoint_handler", handler, execution_class="read_only")
    task = controller.submit(
        "tests.network_checkpoint_handler", {"requires_network": True},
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
    assert len(calls) == 2


def test_ambiguous_remote_outcome_is_blocked_not_replayed(tmp_path: Path):
    online = {"value": True}
    calls = []

    def handler(_payload):
        calls.append("called")
        raise NetworkUnavailable(
            "connection dropped after request submission", checkpoint={"request_id": "r-1"},
            safe_to_resume=False,
        )

    controller = _controller(tmp_path, online)
    controller.register_handler("tests.network_ambiguous_handler", handler, execution_class="read_only")
    task = controller.submit(
        "tests.network_ambiguous_handler", {"requires_network": True},
        work_key="network-ambiguous-no-replay",
    )
    assert controller.run_once(task.id) is None
    blocked = controller.task(task.id)
    assert blocked is not None and blocked.state == "blocked_reconciliation"
    controller.resume_pending(limit=10)
    assert calls == ["called"]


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
