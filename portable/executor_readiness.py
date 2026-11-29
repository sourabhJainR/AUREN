"""Fail-closed executor readiness policy for durable task admission.

This module is a policy evaluator, not a worker registry or queue. Observations
are useful only after a host-owned verifier authenticates them.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable, Mapping


@dataclass(frozen=True)
class ExecutorRequirement:
    capabilities: frozenset[str]
    max_observation_age_seconds: int = 90

    def __post_init__(self) -> None:
        if not isinstance(self.capabilities, frozenset):
            raise TypeError("capabilities must be a frozenset")
        if any(not isinstance(item, str) or not item.strip() for item in self.capabilities):
            raise ValueError("capabilities must contain non-empty strings")
        if (isinstance(self.max_observation_age_seconds, bool)
                or not isinstance(self.max_observation_age_seconds, int)
                or not 1 <= self.max_observation_age_seconds <= 86400):
            raise ValueError("max_observation_age_seconds must be between 1 and 86400")


@dataclass(frozen=True)
class ExecutorObservation:
    worker_id: str
    capabilities: frozenset[str]
    observed_at: datetime
    identity_proof: Mapping[str, object]

    def __post_init__(self) -> None:
        if not isinstance(self.worker_id, str) or not self.worker_id.strip():
            raise ValueError("worker_id must be non-empty")
        if not isinstance(self.capabilities, frozenset):
            raise TypeError("capabilities must be a frozenset")
        if any(not isinstance(item, str) or not item.strip() for item in self.capabilities):
            raise ValueError("capabilities must contain non-empty strings")
        if not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")
        if not isinstance(self.identity_proof, Mapping):
            raise TypeError("identity_proof must be a mapping")


@dataclass(frozen=True)
class ExecutorReadiness:
    state: str
    eligible_worker_ids: tuple[str, ...]
    missing_capabilities: tuple[str, ...]
    reason: str


def evaluate_executor_readiness(
    requirement: ExecutorRequirement,
    observations: Iterable[ExecutorObservation],
    *,
    verify_identity: Callable[[ExecutorObservation], bool] | None = None,
    now: datetime | None = None,
) -> ExecutorReadiness:
    """Evaluate fresh, authenticated workers; never trust worker self-assertion.

    The verifier must be supplied by trusted host bootstrap. A missing verifier,
    verifier exception, stale observation, or invalid clock yields no eligibility.
    """
    if not isinstance(requirement, ExecutorRequirement):
        raise TypeError("requirement must be an ExecutorRequirement")
    if not callable(verify_identity):
        return ExecutorReadiness("WAITING_FOR_EXECUTOR", (), tuple(sorted(requirement.capabilities)),
                                 "trusted worker identity verifier is unavailable")
    current = now or datetime.now(timezone.utc)
    if not isinstance(current, datetime) or current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    eligible: set[str] = set()
    for observation in observations:
        if not isinstance(observation, ExecutorObservation):
            continue
        age = (current - observation.observed_at).total_seconds()
        if age < 0 or age > requirement.max_observation_age_seconds:
            continue
        try:
            authenticated = verify_identity(observation) is True
        except Exception:
            authenticated = False
        if not authenticated:
            continue
        if requirement.capabilities.issubset(observation.capabilities):
            eligible.add(observation.worker_id)
    if eligible:
        return ExecutorReadiness("READY", tuple(sorted(eligible)), (), "authenticated executor satisfies requirements")
    return ExecutorReadiness(
        "WAITING_FOR_EXECUTOR", (), tuple(sorted(requirement.capabilities)),
        "no fresh authenticated executor satisfies the required capabilities",
    )
