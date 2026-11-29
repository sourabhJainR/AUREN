"""Offline-aware network probes and explicit resumable network interruption.

Connectivity is advisory. A successful probe permits an attempt; only the
operation's own authenticated response can prove that a remote action succeeded.
"""
from __future__ import annotations

import json
import socket
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping, Any


class NetworkUnavailable(ConnectionError):
    """A handler stopped at a safe checkpoint because network access was lost.

    Set safe_to_resume only after the handler has established that the interrupted
    operation was not committed remotely, or that its idempotency key makes replay
    safe. Ambiguous external outcomes must use ProviderOutcomeBlocked instead.
    """

    def __init__(self, message: str, *, checkpoint: Mapping[str, Any], safe_to_resume: bool):
        if not isinstance(checkpoint, Mapping):
            raise TypeError("network checkpoint must be a mapping")
        if type(safe_to_resume) is not bool:
            raise TypeError("safe_to_resume must be a boolean")
        self.checkpoint = dict(checkpoint)
        self.safe_to_resume = safe_to_resume
        super().__init__(str(message)[:500])


@dataclass(frozen=True)
class NetworkSnapshot:
    online: bool
    checked_at: str
    successful_endpoints: tuple[str, ...]
    failed_endpoints: tuple[str, ...]
    next_probe_after: float


class NetworkConnectivityMonitor:
    """Bounded TCP connectivity detector with a persistent incident record.

    The monitor does not download data, inspect captive portals, or infer that a
    business operation succeeded. Configure endpoints appropriate to deployment.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        endpoints: Iterable[tuple[str, int]] = (("1.1.1.1", 443), ("8.8.8.8", 443)),
        timeout_seconds: float = 1.5,
        failure_threshold: int = 1,
        recovery_threshold: int = 1,
        minimum_probe_interval_seconds: float = 2.0,
    ) -> None:
        normalized = tuple((str(host).strip(), int(port)) for host, port in endpoints)
        if not normalized or any(not host or not 1 <= port <= 65535 for host, port in normalized):
            raise ValueError("at least one valid connectivity endpoint is required")
        if not 0.1 <= timeout_seconds <= 10:
            raise ValueError("timeout_seconds must be between 0.1 and 10")
        if type(failure_threshold) is not int or not 1 <= failure_threshold <= 10:
            raise ValueError("failure_threshold must be between 1 and 10")
        if type(recovery_threshold) is not int or not 1 <= recovery_threshold <= 10:
            raise ValueError("recovery_threshold must be between 1 and 10")
        self.database_path = Path(database_path).expanduser().resolve()
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.endpoints = normalized
        self.timeout_seconds = float(timeout_seconds)
        self.failure_threshold = failure_threshold
        self.recovery_threshold = recovery_threshold
        self.minimum_probe_interval_seconds = max(0.25, float(minimum_probe_interval_seconds))
        self._last_probe_monotonic = 0.0
        self._snapshot: NetworkSnapshot | None = None
        with closing(sqlite3.connect(self.database_path, timeout=10)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS network_connectivity_state (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    online INTEGER NOT NULL,
                    consecutive_successes INTEGER NOT NULL,
                    consecutive_failures INTEGER NOT NULL,
                    checked_at TEXT NOT NULL,
                    successful_endpoints_json TEXT NOT NULL,
                    failed_endpoints_json TEXT NOT NULL,
                    incident_started_at TEXT,
                    incident_count INTEGER NOT NULL DEFAULT 0
                )
            """)
            db.execute(
                "INSERT OR IGNORE INTO network_connectivity_state "
                "(singleton,online,consecutive_successes,consecutive_failures,checked_at,"
                "successful_endpoints_json,failed_endpoints_json,incident_started_at,incident_count) "
                "VALUES(1,0,0,0,?, '[]','[]',NULL,0)",
                (datetime.now(timezone.utc).isoformat(),),
            )

    def probe(self, *, force: bool = False) -> NetworkSnapshot:
        now_mono = time.monotonic()
        if not force and self._snapshot is not None and (
            now_mono - self._last_probe_monotonic < self.minimum_probe_interval_seconds
        ):
            return self._snapshot
        succeeded: list[str] = []
        failed: list[str] = []
        for host, port in self.endpoints:
            label = f"{host}:{port}"
            try:
                with socket.create_connection((host, port), timeout=self.timeout_seconds):
                    succeeded.append(label)
            except OSError:
                failed.append(label)
        raw_online = bool(succeeded)
        checked_at = datetime.now(timezone.utc).isoformat()
        with closing(sqlite3.connect(self.database_path, timeout=10)) as db, db:
            row = db.execute(
                "SELECT online,consecutive_successes,consecutive_failures,incident_started_at,incident_count "
                "FROM network_connectivity_state WHERE singleton=1"
            ).fetchone()
            old_online, successes, failures, incident_started, incident_count = row
            successes = successes + 1 if raw_online else 0
            failures = failures + 1 if not raw_online else 0
            online = bool(old_online)
            if raw_online and successes >= self.recovery_threshold:
                online = True
            elif not raw_online and failures >= self.failure_threshold:
                online = False
            if online:
                incident_started = None
            elif old_online or not incident_started:
                incident_started = checked_at
                incident_count += 1
            db.execute(
                "UPDATE network_connectivity_state SET online=?,consecutive_successes=?,"
                "consecutive_failures=?,checked_at=?,successful_endpoints_json=?,"
                "failed_endpoints_json=?,incident_started_at=?,incident_count=? WHERE singleton=1",
                (int(online), successes, failures, checked_at, json.dumps(succeeded),
                 json.dumps(failed), incident_started, incident_count),
            )
        self._last_probe_monotonic = now_mono
        self._snapshot = NetworkSnapshot(
            online, checked_at, tuple(succeeded), tuple(failed),
            now_mono + self.minimum_probe_interval_seconds,
        )
        return self._snapshot

    def is_online(self) -> bool:
        return self.probe().online

    def status(self) -> dict[str, Any]:
        snapshot = self.probe()
        with closing(sqlite3.connect(self.database_path)) as db:
            row = db.execute(
                "SELECT incident_started_at,incident_count FROM network_connectivity_state WHERE singleton=1"
            ).fetchone()
        return {
            "online": snapshot.online,
            "checked_at": snapshot.checked_at,
            "successful_endpoints": list(snapshot.successful_endpoints),
            "failed_endpoints": list(snapshot.failed_endpoints),
            "incident_started_at": row[0],
            "incident_count": int(row[1]),
        }
