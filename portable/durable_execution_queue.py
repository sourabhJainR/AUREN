"""Durable worker-dispatch primitives for AUREN.

This module persists execution envelopes and leases. It does not execute code or
grant authority; hosts must enforce workspace isolation and Guard policies.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from contextlib import contextmanager
import hashlib
import hmac
import json
import sqlite3
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4


class ExecutionState(str, Enum):
    WAITING = "waiting_for_executor"
    CLAIMED = "claimed"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"


TERMINAL = {ExecutionState.SUCCEEDED, ExecutionState.FAILED, ExecutionState.BLOCKED, ExecutionState.CANCELLED}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _stamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat()


def _json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class ExecutionEnvelope:
    task_id: str
    repository: str
    base_sha: str
    request: str
    acceptance_criteria: tuple[str, ...] = ()
    allowed_paths: tuple[str, ...] = ()
    required_capabilities: tuple[str, ...] = ()
    budget_seconds: int = 1800
    policy_digest: str = ""

    def __post_init__(self) -> None:
        for key in ("task_id", "repository", "base_sha", "request"):
            if not getattr(self, key).strip():
                raise ValueError(f"{key} is required")
        if len(self.base_sha) not in (40, 64) or any(c not in "0123456789abcdef" for c in self.base_sha.lower()):
            raise ValueError("base_sha must be a full hexadecimal Git object ID")
        if isinstance(self.budget_seconds, bool) or not 1 <= self.budget_seconds <= 86400:
            raise ValueError("budget_seconds must be between 1 and 86400")
        for path in self.allowed_paths:
            normalized = path.replace("\\", "/")
            if normalized.startswith("/") or any(p in {"", ".", ".."} for p in normalized.split("/")):
                raise ValueError("allowed_paths must be normalized relative paths")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def digest(self) -> str:
        return hashlib.sha256(_json(self.as_dict()).encode()).hexdigest()


@dataclass(frozen=True)
class WorkerLease:
    task_id: str
    worker_id: str
    token: str
    expires_at: str
    attempt: int
    envelope: Mapping[str, Any]


@dataclass(frozen=True)
class EvidenceReceipt:
    task_id: str
    worker_id: str
    base_sha: str
    result_sha: str
    environment_digest: str
    command_results: tuple[Mapping[str, Any], ...]
    artifact_digests: tuple[str, ...]
    completed_at: str

    def payload(self) -> dict[str, Any]:
        return asdict(self)

    def sign(self, key: bytes) -> str:
        if len(key) < 32:
            raise ValueError("signing key must be at least 32 bytes")
        return hmac.new(key, _json(self.payload()).encode(), hashlib.sha256).hexdigest()

    def verify(self, key: bytes, signature: str, *, task_id: str, base_sha: str) -> bool:
        return self.task_id == task_id and self.base_sha == base_sha and hmac.compare_digest(
            self.sign(key), signature
        )


class DurableExecutionQueue:
    """SQLite lease queue; multi-host deployments need a shared durable DB service."""

    def __init__(self, database: str | Path):
        self.database = str(database)
        if self.database != ":memory:":
            Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS execution_tasks(
                task_id TEXT PRIMARY KEY, envelope TEXT NOT NULL, digest TEXT NOT NULL,
                state TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                worker_id TEXT, lease_token TEXT, lease_expires_at TEXT,
                attempt INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL DEFAULT 3,
                checkpoint TEXT, receipt TEXT, failure TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS execution_claim_idx ON execution_tasks(state,created_at)")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.database, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            yield db
        finally:
            db.close()

    def enqueue(self, envelope: ExecutionEnvelope, *, max_attempts: int = 3) -> str:
        if isinstance(max_attempts, bool) or not 1 <= max_attempts <= 20:
            raise ValueError("max_attempts must be between 1 and 20")
        now = _stamp(_now())
        with self._db() as db:
            db.execute("INSERT INTO execution_tasks(task_id,envelope,digest,state,created_at,updated_at,max_attempts) VALUES(?,?,?,?,?,?,?)",
                       (envelope.task_id, _json(envelope.as_dict()), envelope.digest, ExecutionState.WAITING.value, now, now, max_attempts))
        return envelope.task_id

    def recover_expired(self, *, now: datetime | None = None) -> int:
        stamp = _stamp(now or _now())
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT task_id,attempt,max_attempts FROM execution_tasks WHERE state IN (?,?) AND lease_expires_at<=?",
                              (ExecutionState.CLAIMED.value, ExecutionState.RUNNING.value, stamp)).fetchall()
            for row in rows:
                state = ExecutionState.FAILED if row["attempt"] >= row["max_attempts"] else ExecutionState.WAITING
                db.execute("UPDATE execution_tasks SET state=?,worker_id=NULL,lease_token=NULL,lease_expires_at=NULL,updated_at=?,failure=? WHERE task_id=?",
                           (state.value, stamp, "worker lease expired", row["task_id"]))
            db.commit()
        return len(rows)

    def claim(self, worker_id: str, capabilities: set[str] | None = None, *, lease_seconds: int = 60,
              now: datetime | None = None) -> WorkerLease | None:
        if not worker_id.strip() or not 5 <= lease_seconds <= 3600:
            raise ValueError("worker_id and lease_seconds (5..3600) are required")
        instant = now or _now()
        stamp, expires = _stamp(instant), _stamp(instant + timedelta(seconds=lease_seconds))
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT * FROM execution_tasks WHERE state=? ORDER BY created_at,task_id",
                              (ExecutionState.WAITING.value,)).fetchall()
            for row in rows:
                envelope = json.loads(row["envelope"])
                if not set(envelope["required_capabilities"]).issubset(capabilities or set()):
                    continue
                token, attempt = uuid4().hex, row["attempt"] + 1
                db.execute("UPDATE execution_tasks SET state=?,worker_id=?,lease_token=?,lease_expires_at=?,attempt=?,updated_at=? WHERE task_id=? AND state=?",
                           (ExecutionState.CLAIMED.value, worker_id, token, expires, attempt, stamp, row["task_id"], ExecutionState.WAITING.value))
                db.commit()
                return WorkerLease(row["task_id"], worker_id, token, expires, attempt, envelope)
            db.commit()
        return None

    def heartbeat(self, lease: WorkerLease, *, lease_seconds: int = 60, now: datetime | None = None) -> str:
        instant = now or _now()
        stamp, expires = _stamp(instant), _stamp(instant + timedelta(seconds=lease_seconds))
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        with self._db() as db:
            cur = db.execute("UPDATE execution_tasks SET state=?,lease_expires_at=?,updated_at=? WHERE task_id=? AND worker_id=? AND lease_token=? AND state IN (?,?) AND lease_expires_at>?",
                             (ExecutionState.RUNNING.value, expires, stamp, lease.task_id, lease.worker_id, lease.token,
                              ExecutionState.CLAIMED.value, ExecutionState.RUNNING.value, stamp))
        if cur.rowcount != 1:
            raise RuntimeError("lease is expired, stale, or not owned by this worker")
        return expires

    def save_checkpoint(self, lease: WorkerLease, checkpoint: Mapping[str, Any]) -> None:
        with self._db() as db:
            cur = db.execute("UPDATE execution_tasks SET checkpoint=?,updated_at=? WHERE task_id=? AND worker_id=? AND lease_token=? AND state=?",
                             (_json(checkpoint), _stamp(_now()), lease.task_id, lease.worker_id, lease.token, ExecutionState.RUNNING.value))
        if cur.rowcount != 1:
            raise RuntimeError("checkpoint requires an active worker lease")

    def finish(self, lease: WorkerLease, state: ExecutionState, *, receipt: Mapping[str, Any] | None = None,
               failure: str | None = None) -> None:
        if state not in TERMINAL:
            raise ValueError("finish requires a terminal state")
        if state == ExecutionState.SUCCEEDED and receipt is None:
            raise ValueError("success requires an evidence receipt")
        with self._db() as db:
            cur = db.execute("UPDATE execution_tasks SET state=?,receipt=?,failure=?,updated_at=?,lease_token=NULL,lease_expires_at=NULL WHERE task_id=? AND worker_id=? AND lease_token=? AND state IN (?,?)",
                             (state.value, _json(receipt) if receipt is not None else None, failure, _stamp(_now()),
                              lease.task_id, lease.worker_id, lease.token, ExecutionState.CLAIMED.value, ExecutionState.RUNNING.value))
        if cur.rowcount != 1:
            raise RuntimeError("completion rejected: active worker lease required")

    def cancel(self, task_id: str) -> bool:
        with self._db() as db:
            cur = db.execute("UPDATE execution_tasks SET state=?,updated_at=?,lease_token=NULL,lease_expires_at=NULL WHERE task_id=? AND state NOT IN (?,?,?,?)",
                             (ExecutionState.CANCELLED.value, _stamp(_now()), task_id, *(s.value for s in TERMINAL)))
        return cur.rowcount == 1

    def get(self, task_id: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT * FROM execution_tasks WHERE task_id=?", (task_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        for key in ("envelope", "checkpoint", "receipt"):
            if result[key] is not None:
                result[key] = json.loads(result[key])
        return result
