"""Regression tests for fail-closed executor readiness evaluation."""
import unittest
from datetime import datetime, timedelta, timezone

from portable.executor_readiness import (
    ExecutorObservation, ExecutorRequirement, evaluate_executor_readiness,
)


class ExecutorReadinessTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 11, 29, 12, tzinfo=timezone.utc)
        self.requirement = ExecutorRequirement(frozenset({"python", "linux"}))

    def observation(self, worker="worker-1", capabilities=None, age=5):
        return ExecutorObservation(
            worker, frozenset(capabilities or {"python", "linux"}),
            self.now - timedelta(seconds=age), {"certificate": "opaque"},
        )

    def test_fresh_authenticated_worker_is_ready(self):
        result = evaluate_executor_readiness(
            self.requirement, [self.observation()],
            verify_identity=lambda item: item.worker_id == "worker-1", now=self.now,
        )
        self.assertEqual(result.state, "READY")
        self.assertEqual(result.eligible_worker_ids, ("worker-1",))
        self.assertEqual(result.missing_capabilities, ())

    def test_missing_verifier_waits(self):
        result = evaluate_executor_readiness(self.requirement, [self.observation()], now=self.now)
        self.assertEqual(result.state, "WAITING_FOR_EXECUTOR")
        self.assertFalse(result.eligible_worker_ids)

    def test_forged_or_unverified_worker_is_not_eligible(self):
        result = evaluate_executor_readiness(
            self.requirement, [self.observation()],
            verify_identity=lambda item: False, now=self.now,
        )
        self.assertEqual(result.state, "WAITING_FOR_EXECUTOR")

    def test_verifier_exception_fails_closed(self):
        def broken(_item):
            raise RuntimeError("identity provider unavailable")
        result = evaluate_executor_readiness(
            self.requirement, [self.observation()], verify_identity=broken, now=self.now,
        )
        self.assertEqual(result.state, "WAITING_FOR_EXECUTOR")

    def test_stale_and_future_observations_are_rejected(self):
        stale = self.observation(age=91)
        future = ExecutorObservation(
            "future-worker", frozenset({"python", "linux"}),
            self.now + timedelta(seconds=1), {},
        )
        result = evaluate_executor_readiness(
            self.requirement, [stale, future], verify_identity=lambda _: True, now=self.now,
        )
        self.assertEqual(result.state, "WAITING_FOR_EXECUTOR")

    def test_capability_mismatch_reports_missing_requirements(self):
        result = evaluate_executor_readiness(
            self.requirement, [self.observation(capabilities={"python"})],
            verify_identity=lambda _: True, now=self.now,
        )
        self.assertEqual(result.missing_capabilities, ("linux", "python"))

    def test_multiple_eligible_workers_are_deterministically_sorted(self):
        result = evaluate_executor_readiness(
            self.requirement, [self.observation("z"), self.observation("a")],
            verify_identity=lambda _: True, now=self.now,
        )
        self.assertEqual(result.eligible_worker_ids, ("a", "z"))

    def test_requirement_rejects_unbounded_age(self):
        with self.assertRaises(ValueError):
            ExecutorRequirement(frozenset({"python"}), max_observation_age_seconds=0)


if __name__ == "__main__":
    unittest.main()
