"""Host-authenticated executor registry stored beside canonical task state.

This is a worker identity/capability registry, not a task queue. Registration
claims are derived by a trusted host verifier; caller-supplied worker IDs and
capabilities are never accepted as authority.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from .executor_readiness import (
    ExecutorObservation,
    ExecutorReadiness,
    ExecutorRequirement,
    evaluate_executor_readiness,
)


@dataclass(frozen=True)
class RegisteredExecutor:
    worker_id: str
    capabilities: frozenset[str]
    observed_at: datetime
    expires_at: datetime
    identity_digest: str


class ExecutorIdentityError(PermissionError):
    """Host identity verification failed or did not bind the worker identity."""


class ExecutorWorkerRegistry:
    """Persist host-verified workers in the controller's existing SQLite database.

    The verifier is supplied only by trusted host bootstrap. It must validate the
    credential/attestation and return canonical claims:
    {authenticated: True, worker_id: <verified id>, capabilities: [verified claims]}.
    Never expose this object directly to an untrusted worker transport.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        identity_verifier: Callable[[Mapping[str, Any]], Mapping[str, Any]],
        max_ttl_seconds: int = 90,
    ) -> None:
        if not callable(identity_verifier):
            raise TypeError("host identity_verifier is required")
        if type(max_ttl_seconds) is not int or not 10 <= max_ttl_seconds <= 86400:
            raise ValueError("max_ttl_seconds must be between 10 and 86400")
        self.database_path = Path(database_path).expanduser().resolve()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._identity_verifier = identity_verifier
        self.max_ttl_seconds = max_ttl_seconds
        with closing(sqlite3.connect(self.database_path, timeout=10)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS executor_workers (
                    worker_id TEXT PRIMARY KEY,
                    capabilities_json TEXT NOT NULL,
                    identity_digest TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT,
                    updated_at TEXT NOT NULL
                )
            """)
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_executor_workers_live "
                "ON executor_workers(revoked_at, expires_at, worker_id)"
            )

    @staticmethod
    def _timestamp(value: datetime | None) -> datetime:
        current = value or datetime.now(timezone.utc)
        if not isinstance(current, datetime) or current.tzinfo is None:
            raise ValueError("observed_at must be timezone-aware")
        return current.astimezone(timezone.utc)

    def register(
        self,
        identity_proof: Mapping[str, Any],
        *,
        ttl_seconds: int | None = None,
    ) -> RegisteredExecutor:
        if not isinstance(identity_proof, Mapping) or not identity_proof:
            raise ExecutorIdentityError("host-verifiable identity proof is required")
        ttl = self.max_ttl_seconds if ttl_seconds is None else ttl_seconds
        if type(ttl) is not int or not 10 <= ttl <= self.max_ttl_seconds:
            raise ValueError("ttl_seconds exceeds the host policy")
        try:
            claims = self._identity_verifier(identity_proof)
        except Exception as exc:
            raise ExecutorIdentityError("host identity verification failed") from exc
        if not isinstance(claims, Mapping) or claims.get("authenticated") is not True:
            raise ExecutorIdentityError("worker identity is not authenticated")
        worker_id = claims.get("worker_id")
        capabilities = claims.get("capabilities")
        if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 200:
            raise ExecutorIdentityError("host verifier did not return a canonical worker identity")
        if (not isinstance(capabilities, (list, tuple, set, frozenset))
                or any(not isinstance(item, str) or not item.strip() for item in capabilities)):
            raise ExecutorIdentityError("host verifier did not return verified capabilities")
        normalized = frozenset(item.strip() for item in capabilities)
        if not normalized or len(normalized) > 128:
            raise ExecutorIdentityError("verified capability set is empty or too large")
        # Observation time is assigned by the trusted host, never by the worker.
        now = datetime.now(timezone.utc)
        expires = now + timedelta(seconds=ttl)
        proof_digest = hashlib.sha256(
            json.dumps(dict(identity_proof), sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()
        with closing(sqlite3.connect(self.database_path, timeout=10)) as db, db:
            row = db.execute(
                "SELECT revoked_at FROM executor_workers WHERE worker_id=?", (worker_id,)
            ).fetchone()
            if row and row[0] is not None:
                raise ExecutorIdentityError("revoked worker identity cannot self-register again")
            db.execute(
                "INSERT INTO executor_workers(worker_id,capabilities_json,identity_digest,observed_at,"
                "expires_at,revoked_at,updated_at) VALUES(?,?,?,?,?,NULL,?) "
                "ON CONFLICT(worker_id) DO UPDATE SET capabilities_json=excluded.capabilities_json,"
                "identity_digest=excluded.identity_digest,observed_at=excluded.observed_at,"
                "expires_at=excluded.expires_at,updated_at=excluded.updated_at "
                "WHERE executor_workers.revoked_at IS NULL",
                (worker_id, json.dumps(sorted(normalized)), proof_digest, now.isoformat(),
                 expires.isoformat(), now.isoformat()),
            )
        return RegisteredExecutor(worker_id, normalized, now, expires, proof_digest)

    def revoke(self, worker_id: str, *, reason: str) -> bool:
        """Host-operator action. Revocation is immediate and cannot be undone by a worker."""
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id is required")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 500:
            raise ValueError("a bounded revocation reason is required")
        now = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path, timeout=10)) as db, db:
            cursor = db.execute(
                "UPDATE executor_workers SET revoked_at=?,updated_at=? "
                "WHERE worker_id=? AND revoked_at IS NULL",
                (now, now, worker_id),
            )
            return cursor.rowcount == 1

    def is_active(self, worker_id: str, *, required_capabilities: frozenset[str] = frozenset()) -> bool:
        if not isinstance(worker_id, str) or not worker_id.strip():
            return False
        if not isinstance(required_capabilities, frozenset):
            raise TypeError("required_capabilities must be a frozenset")
        now = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path, timeout=10)) as db:
            row = db.execute(
                "SELECT capabilities_json FROM executor_workers WHERE worker_id=? "
                "AND revoked_at IS NULL AND expires_at>?",
                (worker_id, now),
            ).fetchone()
        if row is None:
            return False
        try:
            return required_capabilities.issubset(frozenset(json.loads(row[0])))
        except (TypeError, ValueError, json.JSONDecodeError):
            return False

    def observations(self, *, now: datetime | None = None) -> tuple[ExecutorObservation, ...]:
        current = self._timestamp(now)
        with closing(sqlite3.connect(self.database_path, timeout=10)) as db, db:
            rows = db.execute(
                "SELECT worker_id,capabilities_json,identity_digest,observed_at "
                "FROM executor_workers WHERE revoked_at IS NULL AND expires_at>? ORDER BY worker_id",
                (current.isoformat(),),
            ).fetchall()
        result = []
        for worker_id, raw_caps, digest, raw_time in rows:
            try:
                observed = datetime.fromisoformat(raw_time)
                capabilities = frozenset(json.loads(raw_caps))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            result.append(ExecutorObservation(
                worker_id, capabilities, observed,
                {"registry_identity_digest": digest},
            ))
        return tuple(result)

    def for_task(self, task: Any) -> ExecutorReadiness:
        """Controller-compatible provider; requirements are task intent, not worker claims."""
        payload = getattr(task, "payload", None)
        required = payload.get("required_executor_capabilities", ()) if isinstance(payload, Mapping) else ()
        if not isinstance(required, (list, tuple, set, frozenset)):
            raise ValueError("task executor capability requirements are malformed")
        normalized = frozenset(item.strip() for item in required if isinstance(item, str) and item.strip())
        if len(normalized) != len(required):
            raise ValueError("task executor capability requirements are malformed")
        return self.readiness(ExecutorRequirement(normalized))

    def readiness(
        self,
        requirement: ExecutorRequirement,
        *,
        now: datetime | None = None,
    ) -> ExecutorReadiness:
        current = self._timestamp(now)
        observations = self.observations(now=current)

        def verify_registry_identity(observation: ExecutorObservation) -> bool:
            digest = observation.identity_proof.get("registry_identity_digest")
            if not isinstance(digest, str):
                return False
            with closing(sqlite3.connect(self.database_path, timeout=10)) as db:
                row = db.execute(
                    "SELECT 1 FROM executor_workers WHERE worker_id=? AND identity_digest=? "
                    "AND revoked_at IS NULL AND expires_at>?",
                    (observation.worker_id, digest, current.isoformat()),
                ).fetchone()
            return row is not None

        return evaluate_executor_readiness(
            requirement, observations, verify_identity=verify_registry_identity, now=current,
        )
