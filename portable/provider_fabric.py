"""Provider-native capability discovery and routing for AUREN.

The fabric keeps AUREN provider-neutral while preferring capabilities that a
local coding agent already exposes. It never assumes a provider has a feature:
capabilities are discovered from explicit environment/command evidence and can
be overridden by a provider manifest. The result is a small routing contract
that works across repositories and survives new sessions.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Mapping


CAPABILITIES = (
    "agent",
    "subagent",
    "hooks",
    "session_resume",
    "structured_output",
    "tool_interception",
    "mcp",
    "background_execution",
    "workspace_write",
    "isolated_worktree",
    "os_sandbox",
)


@dataclass(frozen=True)
class ProviderCapability:
    provider: str
    command: str | None
    version: str | None
    capabilities: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    execution: Mapping[str, Any] = field(default_factory=dict)
    authenticated: bool | None = None
    auth_evidence: str | None = None

    def supports(self, capability: str) -> bool:
        return capability in self.capabilities


@dataclass(frozen=True)
class CapabilityRequest:
    capability: str
    preferred_providers: tuple[str, ...] = ()
    allow_fallback: bool = True


@dataclass(frozen=True)
class RoutingDecision:
    provider: str
    capability: str
    native: bool
    reason: str
    command: str | None = None


DEFAULT_PROVIDERS: dict[str, tuple[str, ...]] = {
    "claude": ("agent", "subagent", "hooks", "session_resume", "structured_output", "tool_interception", "mcp", "background_execution"),
    "codex": ("agent", "subagent", "session_resume", "structured_output", "mcp", "workspace_write", "isolated_worktree", "os_sandbox"),
    "gemini": ("agent", "subagent", "hooks", "session_resume", "structured_output", "mcp"),
    "copilot": ("agent", "subagent", "hooks", "structured_output", "mcp"),
}


class ProviderFabric:
    """Discover provider capabilities and select native execution when possible."""

    def __init__(self, manifest_dir: Path | str | None = None) -> None:
        self.manifest_dir = Path(manifest_dir or (Path.home() / ".auren" / "providers")).expanduser()

    def discover(self, *, refresh: bool = False) -> dict[str, ProviderCapability]:
        discovered: dict[str, ProviderCapability] = {}
        manifest_names = {
            path.stem for path in self.manifest_dir.glob("*.json")
            if path.is_file() and path.stem != "capabilities"
        } if self.manifest_dir.is_dir() else set()
        for provider in sorted(set(DEFAULT_PROVIDERS) | manifest_names):
            if not provider or len(provider) > 64 or not all(
                character.isalnum() or character in "_-" for character in provider
            ):
                continue
            capabilities = DEFAULT_PROVIDERS.get(provider, ("agent",))
            manifest = self._manifest(provider)
            if provider not in DEFAULT_PROVIDERS and (
                not isinstance(manifest, dict)
                or manifest.get("schema_version") != "auren-agent-provider-v1"
                or manifest.get("provider") != provider
            ):
                continue
            command = shutil.which(provider)
            execution: Mapping[str, Any] = {}
            if manifest:
                declared = manifest.get("capabilities", [])
                if not isinstance(declared, list) or any(
                    not isinstance(item, str) or not item.strip() for item in declared
                ):
                    continue
                capabilities = tuple(sorted(set(capabilities) | set(declared)))
                execution_value = manifest.get("execution", {})
                if isinstance(execution_value, Mapping):
                    execution = dict(execution_value)
                manifest_command = manifest.get("command")
                if isinstance(manifest_command, str) and manifest_command.strip():
                    command = shutil.which(manifest_command) or (
                        manifest_command if Path(manifest_command).is_absolute()
                        and Path(manifest_command).is_file()
                        and (os.name == "nt" or os.access(manifest_command, os.X_OK))
                        else None
                    )
            version = self._version(command) if command else None
            auth_args = manifest.get("auth_probe_args") if isinstance(manifest, Mapping) else None
            if provider == "codex" and auth_args is None:
                auth_args = ["login", "status"]
            elif provider == "claude" and auth_args is None:
                auth_args = ["auth", "status"]
            authenticated: bool | None = True if manifest and manifest.get("auth_required") is False else None
            auth_evidence: str | None = "auth_not_required" if authenticated is True else None
            if command and isinstance(auth_args, list) and 1 <= len(auth_args) <= 32 and all(
                isinstance(item, str) and item and len(item) <= 256 for item in auth_args
            ):
                try:
                    auth_result = subprocess.run(
                        [command, *auth_args], capture_output=True, text=True,
                        timeout=5, check=False,
                    )
                    authenticated = auth_result.returncode == 0
                    auth_evidence = f"auth_probe_exit_code:{auth_result.returncode}"
                except (OSError, subprocess.SubprocessError):
                    authenticated = False
                    auth_evidence = "auth_probe_failed"
            if provider != "codex" and "workspace_write" in capabilities:
                acceptance = manifest.get("write_acceptance", {}) if isinstance(manifest, Mapping) else {}
                accepted = (
                    isinstance(acceptance, Mapping)
                    and acceptance.get("status") == "passed"
                    and isinstance(acceptance.get("evidence_ref"), str)
                    and bool(acceptance.get("evidence_ref").strip())
                    and isinstance(acceptance.get("provider_version"), str)
                    and acceptance.get("provider_version") == version
                    and "isolated_worktree" in capabilities
                    and "os_sandbox" in capabilities
                    and acceptance.get("isolation") == "os_sandbox"
                    and acceptance.get("escape_attempts_denied") is True
                )
                if not accepted:
                    capabilities = tuple(
                        item for item in capabilities
                        if item not in {"workspace_write", "isolated_worktree", "os_sandbox"}
                    )
            evidence: list[str] = []
            if command:
                evidence.append(f"command:{command}")
                evidence.append(f"version:{version or 'unknown'}")
            if manifest:
                evidence.append("manifest")
            if command:
                discovered[provider] = ProviderCapability(
                    provider, command, version, tuple(sorted(capabilities)),
                    tuple(evidence), execution, authenticated, auth_evidence,
                )
        if refresh:
            self.persist(discovered)
        return discovered

    def route(self, request: CapabilityRequest, providers: Mapping[str, ProviderCapability] | None = None) -> RoutingDecision:
        if request.capability not in CAPABILITIES:
            raise ValueError(f"unsupported capability: {request.capability}")
        available = providers or self.discover()
        candidates = request.preferred_providers or tuple(available.keys())
        for name in candidates:
            capability = available.get(name)
            if capability and capability.supports(request.capability):
                return RoutingDecision(name, request.capability, True, "native provider capability discovered", capability.command)
        if request.allow_fallback:
            return RoutingDecision("auren", request.capability, False, "no native capability discovered; use AUREN fallback")
        raise RuntimeError(f"no provider supports capability: {request.capability}")

    def persist(self, providers: Mapping[str, ProviderCapability]) -> Path:
        self.manifest_dir.mkdir(parents=True, exist_ok=True)
        target = self.manifest_dir / "capabilities.json"
        temp = target.with_suffix(".tmp")
        payload = {name: asdict(value) for name, value in sorted(providers.items())}
        temp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temp, target)
        return target

    def _manifest(self, provider: str) -> dict[str, Any] | None:
        path = self.manifest_dir / f"{provider}.json"
        if not path.is_file():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    @staticmethod
    def _version(command: str | None) -> str | None:
        if not command:
            return None
        try:
            result = subprocess.run([command, "--version"], capture_output=True, text=True, timeout=3, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        text = (result.stdout or result.stderr).strip().splitlines()
        return text[0][:200] if text else None


__all__ = ["CAPABILITIES", "CapabilityRequest", "ProviderCapability", "ProviderFabric", "RoutingDecision"]
