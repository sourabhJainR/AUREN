"""Fenced dispatch adapter for the existing Vibe Coding host.

The adapter does not own tasks or leases. It forwards only a controller-issued
fence and accepts output only after a host receipt verifier approves it.
"""
from __future__ import annotations

import hashlib
from threading import Lock
from typing import Any, Callable, Mapping


class LocalVibeCodingHostExecutor:
    """Adapt LocalVibeCodingHost.run to the controller's fenced handler contract."""

    def __init__(self, vibe_host: Any) -> None:
        if not callable(getattr(vibe_host, "run", None)):
            raise TypeError("vibe_host must implement LocalVibeCodingHost.run")
        self.vibe_host = vibe_host

    def __call__(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        fence = payload.get("auren_executor_fence") if isinstance(payload, Mapping) else None
        if not isinstance(fence, Mapping):
            raise PermissionError("controller-issued executor fence is required")
        task_id = fence.get("task_id")
        generation = fence.get("lease_generation")
        intent = payload.get("task", payload.get("intent"))
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("fenced task identity is required")
        if type(generation) is not int or generation < 1:
            raise ValueError("fenced lease generation is required")
        if not isinstance(intent, str) or not intent.strip():
            raise ValueError("Vibe Coding intent is required")
        # The workflow identity is stable across lease generations so a
        # recovered task resumes the same Vibe host checkpoint instead of
        # creating a second workflow after a lost acknowledgement.
        workflow_id = "exec-" + hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:32]
        report = self.vibe_host.run(
            workflow_id, intent,
            execution_plan=payload.get("execution_plan"),
        )
        if not isinstance(report, Mapping) or report.get("schema_version") != "auren-vibe-host-run-v1":
            raise RuntimeError("Local Vibe Coding host returned an invalid report")
        if report.get("workflow_id") != workflow_id or not isinstance(report.get("digest"), str):
            raise RuntimeError("Local Vibe Coding host report is not bound to this task attempt")
        return {"vibe_host_report": dict(report), "host_receipt_digest": report["digest"]}


class FencedExecutorDispatch:
    """Bind Vibe host execution to a selected, authenticated worker and lease."""

    def __init__(
        self,
        host_executor: Callable[[Mapping[str, Any]], Mapping[str, Any]],
        *,
        worker_registry: Any,
        fence_verifier: Callable[[Mapping[str, Any]], bool],
        receipt_verifier: Callable[[Mapping[str, Any], Mapping[str, Any]], bool],
    ) -> None:
        if not callable(host_executor):
            raise TypeError("host_executor must be callable")
        if not callable(getattr(worker_registry, "is_active", None)):
            raise TypeError("worker_registry must implement is_active")
        if not callable(fence_verifier) or not callable(receipt_verifier):
            raise TypeError("host fence and receipt verifiers are required")
        self.host_executor = host_executor
        self.worker_registry = worker_registry
        self.fence_verifier = fence_verifier
        self.receipt_verifier = receipt_verifier

    def __call__(self, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        if not isinstance(payload, Mapping):
            raise TypeError("executor payload must be a mapping")
        fence = payload.get("auren_executor_fence")
        if not isinstance(fence, Mapping):
            raise PermissionError("controller-issued executor fence is missing")
        task_id = fence.get("task_id")
        worker_id = fence.get("worker_id")
        generation = fence.get("lease_generation")
        token = fence.get("lease_token")
        if (not isinstance(task_id, str) or not task_id.strip()
                or not isinstance(worker_id, str) or not worker_id.strip()
                or type(generation) is not int or generation < 1
                or not isinstance(token, str) or len(token) < 32):
            raise PermissionError("executor fence is malformed")
        requirements = payload.get("required_executor_capabilities", ())
        if not isinstance(requirements, (list, tuple, set, frozenset)):
            raise PermissionError("executor capability requirements are malformed")
        required = frozenset(item for item in requirements if isinstance(item, str) and item.strip())
        if len(required) != len(requirements):
            raise PermissionError("executor capability requirements are malformed")
        if self.fence_verifier(fence) is not True:
            raise PermissionError("controller rejected stale or forged executor fence")
        if not self.worker_registry.is_active(worker_id, required_capabilities=required):
            raise PermissionError("selected executor is revoked, expired, or lacks required capabilities")
        result = self.host_executor(payload)
        if not isinstance(result, Mapping):
            raise RuntimeError("Vibe Coding host returned no structured execution receipt")
        # Recheck after execution. A revoked worker or replaced lease cannot report success.
        if self.fence_verifier(fence) is not True:
            raise PermissionError("executor lease was revoked or replaced before result acceptance")
        if self.receipt_verifier(fence, result) is not True:
            raise PermissionError("Vibe Coding host receipt failed host authentication")
        return dict(result)

_dispatch_lock = Lock()
_dispatch_adapter: "FencedExecutorDispatch | None" = None


def configure_fenced_executor_dispatch(adapter: "FencedExecutorDispatch") -> None:
    """Install the trusted host adapter before the durable controller starts.

    Configuration is one-way within a process. A second, different adapter is
    rejected so an untrusted task cannot replace the host executor at runtime.
    The host bootstrap repeats this step after every process restart.
    """
    if not isinstance(adapter, FencedExecutorDispatch):
        raise TypeError("trusted FencedExecutorDispatch adapter is required")
    global _dispatch_adapter
    with _dispatch_lock:
        if _dispatch_adapter is not None and _dispatch_adapter is not adapter:
            raise RuntimeError("fenced executor adapter is already configured")
        _dispatch_adapter = adapter


def fenced_executor_handler(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    """Importable durable handler registered by trusted host bootstrap."""
    with _dispatch_lock:
        adapter = _dispatch_adapter
    if adapter is None:
        raise PermissionError("trusted fenced executor host adapter is not configured")
    return adapter(payload)

