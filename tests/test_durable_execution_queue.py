"""Regression tests for the durable execution queue."""
from datetime import datetime, timedelta, timezone

import pytest

from portable.durable_execution_queue import (
    DurableExecutionQueue, ExecutionEnvelope, ExecutionState, EvidenceReceipt,
)


def envelope(task_id="task-1"):
    return ExecutionEnvelope(task_id, "owner/repo", "a" * 40, "run tests",
                             required_capabilities=("python",), allowed_paths=("portable",))


def test_task_waits_until_capable_worker_claims(tmp_path):
    queue = DurableExecutionQueue(tmp_path / "queue.db")
    queue.enqueue(envelope())
    assert queue.get("task-1")["state"] == ExecutionState.WAITING.value
    assert queue.claim("worker-nope", set()) is None
    lease = queue.claim("worker-1", {"python"})
    assert lease is not None
    assert lease.attempt == 1
    assert queue.get("task-1")["state"] == ExecutionState.CLAIMED.value


def test_lease_heartbeat_checkpoint_and_completion_require_receipt(tmp_path):
    queue = DurableExecutionQueue(tmp_path / "queue.db")
    queue.enqueue(envelope())
    lease = queue.claim("worker-1", {"python"})
    queue.heartbeat(lease)
    queue.save_checkpoint(lease, {"phase": "tests", "completed": ["lint"]})
    assert queue.get("task-1")["checkpoint"]["phase"] == "tests"
    with pytest.raises(ValueError):
        queue.finish(lease, ExecutionState.SUCCEEDED)
    queue.finish(lease, ExecutionState.SUCCEEDED, receipt={"base_sha": "a" * 40})
    assert queue.get("task-1")["state"] == ExecutionState.SUCCEEDED.value


def test_expired_lease_returns_to_waiting_then_fails_after_budget(tmp_path):
    queue = DurableExecutionQueue(tmp_path / "queue.db")
    queue.enqueue(envelope(), max_attempts=1)
    now = datetime.now(timezone.utc)
    lease = queue.claim("worker-1", {"python"}, now=now)
    assert lease
    assert queue.recover_expired(now=now + timedelta(minutes=2)) == 1
    assert queue.get("task-1")["state"] == ExecutionState.FAILED.value


def test_old_worker_cannot_complete_after_lease_recovery(tmp_path):
    queue = DurableExecutionQueue(tmp_path / "queue.db")
    queue.enqueue(envelope())
    now = datetime.now(timezone.utc)
    old = queue.claim("worker-1", {"python"}, now=now)
    queue.recover_expired(now=now + timedelta(minutes=2))
    fresh = queue.claim("worker-2", {"python"}, now=now + timedelta(minutes=3))
    assert fresh
    with pytest.raises(RuntimeError):
        queue.finish(old, ExecutionState.FAILED, failure="late result")


def test_receipt_is_bound_to_task_and_exact_base_sha():
    receipt = EvidenceReceipt("task-1", "worker-1", "a" * 40, "b" * 40,
                              "c" * 64, ({"command": "pytest", "exit_code": 0},),
                              (), datetime.now(timezone.utc).isoformat())
    key = b"k" * 32
    signature = receipt.sign(key)
    assert receipt.verify(key, signature, task_id="task-1", base_sha="a" * 40)
    assert not receipt.verify(key, signature, task_id="task-1", base_sha="d" * 40)


def test_path_escape_and_invalid_sha_are_rejected():
    with pytest.raises(ValueError):
        ExecutionEnvelope("x", "owner/repo", "not-a-sha", "do work")
    with pytest.raises(ValueError):
        ExecutionEnvelope("x", "owner/repo", "a" * 40, "do work", allowed_paths=("../secrets",))
