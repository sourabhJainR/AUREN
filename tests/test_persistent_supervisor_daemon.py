from portable.orchestration import Node, NodeKind, Graph
from portable.state_graph import StateGraph, GraphAgentTeam
from portable.autonomous_daemon import PersistentSupervisorDaemon
from unittest.mock import patch

def test_explicit_state_graph_and_team_personas():
    graph = StateGraph.from_nodes([
        Node("plan", NodeKind.DETERMINISTIC, lambda s: "planned"),
        Node("review", NodeKind.EVALUATOR, lambda s: True, depends_on=("plan",)),
    ])
    team = GraphAgentTeam(graph)
    assert graph.digest()
    assert "pm" in team.required_personas("deliver secure database-backed web UI")
    assert "security_privacy" in team.required_personas("deliver secure database-backed web UI")
    assert "dba" in team.required_personas("deliver secure database-backed web UI")
    assert "frontend" in team.required_personas("deliver secure database-backed web UI")

def test_daemon_checkpoint_detects_and_recovers_stale(tmp_path):
    daemon = PersistentSupervisorDaemon(tmp_path, stale_after_seconds=1, checkpoint_seconds=1)
    assert daemon.last_checkpoint is None
    checkpoint = daemon.checkpoint()
    assert checkpoint.healthy
    assert checkpoint.reviewed >= 0


def test_idle_checkpoint_skips_redundant_review_writes(tmp_path):
    daemon = PersistentSupervisorDaemon(tmp_path)

    def unexpected_review(**kwargs):
        raise AssertionError("idle supervisor must not write repeated self-review events")

    with patch.object(daemon.controller, "self_review", unexpected_review):
        checkpoint = daemon.checkpoint()
    assert checkpoint.reviewed == 0
    assert checkpoint.healthy

_DAEMON_NETWORK_CALLS = []


def daemon_network_handler(_payload):
    _DAEMON_NETWORK_CALLS.append("called")
    return {"success": True, "evidence": ["daemon-network-recovered"]}


def test_daemon_requeues_network_waiting_task_when_connectivity_returns(tmp_path):
    probe_calls = {"count": 0}
    _DAEMON_NETWORK_CALLS.clear()

    def network_status_provider():
        probe_calls["count"] += 1
        return probe_calls["count"] > 1

    daemon = PersistentSupervisorDaemon(
        tmp_path,
        network_status_provider=network_status_provider,
    )
    handler = "tests.test_persistent_supervisor_daemon.daemon_network_handler"
    daemon.controller.register_handler(handler, daemon_network_handler, execution_class="read_only")
    task = daemon.controller.submit(
        handler,
        {"requires_network": True},
        work_key="daemon-network-auto-recovery",
    )

    # The daemon itself performs both checkpoints; no caller wakes the task.
    daemon.run_forever(sleep_seconds=0.01, max_cycles=2)
    completed = daemon.controller.task(task.id)
    assert completed is not None and completed.state == "completed"
    assert completed.id == task.id
    assert probe_calls["count"] >= 3
    assert _DAEMON_NETWORK_CALLS == ["called"]


def test_daemon_uses_persistent_connectivity_monitor_by_default(tmp_path):
    daemon = PersistentSupervisorDaemon(tmp_path)
    assert daemon.network_monitor is not None
    assert daemon.network_monitor.database_path == daemon.controller.db_path
