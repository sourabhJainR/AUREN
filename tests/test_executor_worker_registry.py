"""Security and lifecycle tests for the host-authenticated executor registry."""
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from portable.executor_readiness import ExecutorRequirement
from portable.executor_worker_registry import ExecutorIdentityError, ExecutorWorkerRegistry


def verifier(proof):
    if proof.get("signature") != "host-valid":
        return {"authenticated": False}
    return {"authenticated": True, "worker_id": "host-bound-worker-7",
            "capabilities": ["python", "linux", "isolated-worktree"]}


class ExecutorWorkerRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.registry = ExecutorWorkerRegistry(
            Path(self.temp.name) / ".auren" / "execution.sqlite3",
            identity_verifier=verifier,
        )

    def test_identity_and_capabilities_come_from_host_verifier(self):
        now = datetime.now(timezone.utc)
        registered = self.registry.register(
            {"signature": "host-valid", "worker_id": "attacker-choice"}, observed_at=now,
        )
        self.assertEqual(registered.worker_id, "host-bound-worker-7")
        self.assertEqual(registered.capabilities, frozenset({"python", "linux", "isolated-worktree"}))
        readiness = self.registry.readiness(ExecutorRequirement(frozenset({"python", "linux"})), now=now)
        self.assertEqual(readiness.state, "READY")
        self.assertEqual(readiness.eligible_worker_ids, ("host-bound-worker-7",))

    def test_forged_identity_is_rejected(self):
        with self.assertRaises(ExecutorIdentityError):
            self.registry.register({"signature": "forged", "worker_id": "worker-admin"})

    def test_revocation_is_immediate_and_cannot_be_overridden_by_worker(self):
        now = datetime.now(timezone.utc)
        self.registry.register({"signature": "host-valid"}, observed_at=now)
        self.assertTrue(self.registry.revoke("host-bound-worker-7", reason="operator revoked credential"))
        result = self.registry.readiness(ExecutorRequirement(frozenset({"python"})), now=now)
        self.assertEqual(result.state, "WAITING_FOR_EXECUTOR")
        self.assertFalse(result.eligible_worker_ids)
        with self.assertRaises(ExecutorIdentityError):
            self.registry.register({"signature": "host-valid"}, observed_at=now)

    def test_expired_registration_is_not_eligible(self):
        observed = datetime.now(timezone.utc) - timedelta(seconds=30)
        self.registry.register({"signature": "host-valid"}, observed_at=observed, ttl_seconds=10)
        result = self.registry.readiness(
            ExecutorRequirement(frozenset({"python"}), max_observation_age_seconds=90),
            now=datetime.now(timezone.utc),
        )
        self.assertEqual(result.state, "WAITING_FOR_EXECUTOR")


if __name__ == "__main__":
    unittest.main()
