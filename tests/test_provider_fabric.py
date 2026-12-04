from pathlib import Path
import subprocess
import sys

from portable.adaptive_runtime import AdaptiveRuntime
from portable.lifecycle_hooks import HookBus, HookDecision, HookEvent, HookPhase
from portable.orchestration import Graph, Node, NodeKind
from portable.provider_fabric import CapabilityRequest, ProviderCapability, ProviderFabric
from portable.session_state import SessionCheckpoint, SessionStore


def test_provider_fabric_prefers_native_capability(tmp_path: Path):
    fabric = ProviderFabric(tmp_path)
    providers = {
        "claude": ProviderCapability("claude", "/bin/claude", "test", ("agent", "subagent", "hooks"), ("test",)),
        "codex": ProviderCapability("codex", "/bin/codex", "test", ("agent",), ("test",)),
    }
    decision = fabric.route(CapabilityRequest("subagent", ("codex", "claude")), providers)
    assert decision.provider == "claude"
    assert decision.native is True


def test_provider_fabric_falls_back_to_auren(tmp_path: Path):
    fabric = ProviderFabric(tmp_path)
    decision = fabric.route(CapabilityRequest("background_execution", ("codex",)))
    assert decision.provider == "auren"
    assert decision.native is False


def test_hook_bus_fails_closed_and_preserves_annotations():
    bus = HookBus()
    bus.register(HookPhase.BEFORE_TOOL, lambda event: HookDecision(True, annotations={"audited": True}))
    event = HookEvent(HookPhase.BEFORE_TOOL, "s1", "t1")
    decision = bus.emit(event)
    assert decision.allow is True
    assert decision.annotations["audited"] is True

    bus.register(HookPhase.BEFORE_TOOL, lambda event: (_ for _ in ()).throw(RuntimeError("boom")))
    denied = bus.emit(event)
    assert denied.allow is False


def test_session_checkpoint_survives_new_store_instance(tmp_path: Path):
    store = SessionStore(tmp_path)
    checkpoint = SessionCheckpoint("session-1", "task-1", "project-a", "verify", ["plan", "build"], ["test"], "claude")
    store.save(checkpoint)

    restored = SessionStore(tmp_path).load("session-1")
    assert restored is not None
    assert restored.remaining_batches == ["test"]
    assert restored.state_digest

    recovered = SessionStore(tmp_path).recover("session-1", next_stage="test")
    assert recovered is not None
    assert recovered.stage == "test"
    assert recovered.attempt == 1


def test_adaptive_runtime_composes_graph_hooks_and_checkpoint(tmp_path: Path):
    events: list[str] = []
    hooks = HookBus()
    hooks.register(HookPhase.SESSION_START, lambda event: events.append("start"))
    hooks.register(HookPhase.BEFORE_AGENT, lambda event: events.append("before"))
    hooks.register(HookPhase.AFTER_AGENT, lambda event: events.append("after"))
    hooks.register(HookPhase.SESSION_END, lambda event: events.append("end"))
    graph = Graph([Node("build", NodeKind.DETERMINISTIC, lambda state: "ok")])
    runtime = AdaptiveRuntime(graph, session_store=SessionStore(tmp_path), hooks=hooks)

    result = runtime.run(
        session_id="s1",
        task_id="t1",
        project_root=tmp_path / "project",
        intent="build a test",
        provider="claude",
    )
    assert result.status.value == "accepted"
    assert events == ["start", "before", "after", "end"]
    checkpoint = SessionStore(tmp_path).load("s1")
    assert checkpoint is not None
    assert checkpoint.stage == "complete"
    assert checkpoint.remaining_batches == []


def test_provider_fabric_discovers_custom_manifest_adapters(tmp_path: Path):
    import json
    command = Path(sys.executable)
    version_result = subprocess.run([str(command), "--version"], capture_output=True, text=True, check=True)
    provider_version = (version_result.stdout or version_result.stderr).strip().splitlines()[0]
    (tmp_path / "my-agent.json").write_text(
        json.dumps({
            "schema_version": "auren-agent-provider-v1",
            "provider": "my-agent",
            "command": str(command),
            "capabilities": ["agent", "workspace_write", "isolated_worktree", "os_sandbox"],
            "auth_probe_args": ["--version"],
            "write_acceptance": {
                "status": "passed",
                "provider_version": provider_version,
                "evidence_ref": "acceptance://my-agent/fixture",
                "isolation": "os_sandbox",
                "escape_attempts_denied": True,
            },
            "execution": {
                "prompt_transport": "stdin",
                "read_args": ["run", "--read-only"],
                "write_args": ["run", "--workspace-write"],
            },
        }),
        encoding="utf-8",
    )
    result = ProviderFabric(tmp_path).discover()
    assert "my-agent" in result
    assert result["my-agent"].command == str(command)
    assert result["my-agent"].supports("workspace_write")
    assert result["my-agent"].execution["write_args"] == ["run", "--workspace-write"]


def test_provider_fabric_ignores_custom_manifest_with_wrong_schema(tmp_path: Path):
    (tmp_path / "my-agent.json").write_text(
        '{"provider":"my-agent","command":"my-agent","capabilities":["workspace_write"]}',
        encoding="utf-8",
    )
    assert "my-agent" not in ProviderFabric(tmp_path).discover()


def test_provider_fabric_does_not_grant_custom_write_without_versioned_acceptance(tmp_path: Path):
    import json
    command = Path(sys.executable)
    (tmp_path / "my-agent.json").write_text(
        json.dumps({
            "schema_version": "auren-agent-provider-v1",
            "provider": "my-agent",
            "command": str(command),
            "capabilities": ["agent", "workspace_write", "isolated_worktree", "os_sandbox"],
            "auth_probe_args": ["--version"],
            "execution": {"read_args": ["run"], "write_args": ["run", "--write"]},
        }),
        encoding="utf-8",
    )
    result = ProviderFabric(tmp_path).discover()
    assert "my-agent" in result
    assert not result["my-agent"].supports("workspace_write")
    assert not result["my-agent"].supports("isolated_worktree")
