"""Security and lifecycle tests for the host-authenticated executor registry."""
from datetime import datetime, timedelta, timezone

import pytest

from portable.executor_readiness import ExecutorRequirement
from portable.executor_worker_registry import ExecutorIdentityError, ExecutorWorkerRegistry


def _verifier(proof):
    if proof.get("signature") != "host-valid":
        return {"authenticated": False}
    # Canonical identity and capabilities come from the verifier, not the request.
    return {
        "authenticated": True,
        "worker_id": "host-bound-worker-7",
        "capabilities": ["python", "linux", "isolated-worktree"],
    }


def test_registry_uses_host_verified_identity_and_capabilities(tmp_path):
    registry = ExecutorWorkerRegistry(tmp_path / ".auren" / "execution.sqlite3",
                                      identity_verifier=_verifier)
    now = datetime.now(timezone.utc)
    registered = registry.register({"signature": "host-valid", "worker_id": "attacker-choice"},
                                   observed_at=now)
    assert registered.worker_id == "host-bound-worker-7"
    assert registered.capabilities == frozenset({"python", "linux", "isolated-worktree"})
    readiness = registry.readiness(ExecutorRequirement(frozenset({"python", "linux"})), now=now)
    assert readiness.state == "READY"
    assert readiness.eligible_worker_ids == ("host-bound-worker-7",)


def test_forged_identity_is_rejected(tmp_path):
    registry = ExecutorWorkerRegistry(tmp_path / "execution.sqlite3", identity_verifier=_verifier)
    with pytest.raises(ExecutorIdentityError):
        registry.register({"signature": "forged", "worker_id": "worker-admin"})


def test_revocation_immediately_removes_worker_and_prevents_self_reregistration(tmp_path):
    registry = ExecutorWorkerRegistry(tmp_path / "execution.sqlite3", identity_verifier=_verifier)
    now = datetime.now(timezone.utc)
    registry.register({"signature": "host-valid"}, observed_at=now)
    assert registry.revoke("host-bound-worker-7", reason="host operator revoked credential")
    result = registry.readiness(ExecutorRequirement(frozenset({"python"})), now=now)
    assert result.state == "WAITING_FOR_EXECUTOR"
    assert result.eligible_worker_ids == ()
    with pytest.raises(ExecutorIdentityError):
        registry.register({"signature": "host-valid"}, observed_at=now)


def test_expired_registration_is_not_eligible(tmp_path):
    registry = ExecutorWorkerRegistry(tmp_path / "execution.sqlite3", identity_verifier=_verifier)
    observed = datetime.now(timezone.utc) - timedelta(seconds=30)
    registry.register({"signature": "host-valid"}, observed_at=observed, ttl_seconds=10)
    result = registry.readiness(
        ExecutorRequirement(frozenset({"python"}), max_observation_age_seconds=90),
        now=datetime.now(timezone.utc),
    )
    assert result.state == "WAITING_FOR_EXECUTOR"
