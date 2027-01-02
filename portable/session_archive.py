"""Local, provenance-preserving session archive and continuation handoffs.

The archive is a read-only projection of AUREN's canonical SessionStore and
ProgressJournal. It never becomes a second task store and never authorizes work.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Mapping

from .muxin_session_adapter import MuxinSessionAdapter
from .session_state import SessionCheckpoint, SessionStore

_SCHEMA_VERSION = 1
_MAX_EVENTS = 500
_MAX_EVENT_TEXT = 1000
_REDACTORS = (
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)((?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret)\s*[:=]\s*)[^\s,;]+"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)(?:[A-Z]:\\Users\\[^\\\s]+(?:\\[^\\\s]+)*|/(?:home|Users|tmp|private|mnt|workspace)/[^\s,;]+)"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----[\s\S]*?-----END (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
)
_EVENT_FIELDS = (
    "sequence", "task_id", "event", "state", "stage", "message", "timestamp",
    "completed_units", "total_units", "evidence_ref", "priority",
    "parent_task_id", "decision_required",
)


def _safe_text(value: Any, limit: int = _MAX_EVENT_TEXT) -> str:
    text = str(value).replace("\x00", "")[:16000]
    for pattern in _REDACTORS:
        if pattern.groups:
            text = pattern.sub(r"\1[REDACTED]", text)
        else:
            text = pattern.sub("[REDACTED]", text)
    return text[:limit]


def _canonical_json(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _atomic_write(path: Path, data: bytes, *, overwrite: bool) -> Path:
    path = path.expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    if path.is_symlink():
        raise ValueError("refusing to write through a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FileExistsError(path)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink():
            raise ValueError("refusing to replace a symlink")
        if path.exists() and not overwrite:
            raise FileExistsError(path)
        if overwrite:
            os.replace(temporary, path)
        else:
            # Hard-link creation is an atomic no-clobber commit on the same filesystem.
            os.link(temporary, path)
            os.unlink(temporary)
        if os.name != "nt":
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return path


class SessionArchive:
    """Search and export verified local session projections for one project."""

    def __init__(
        self,
        project_root: str | Path,
        *,
        session_store: SessionStore | None = None,
        progress_journal: Any | None = None,
    ) -> None:
        self.project_root = Path(project_root).expanduser().resolve()
        if not self.project_root.is_dir():
            raise ValueError("project_root must be an existing directory")
        self.store = session_store or SessionStore()
        self.progress_journal = progress_journal
        self.adapter = MuxinSessionAdapter(self.project_root, session_store=self.store)

    def list_sessions(self, query: str = "", *, limit: int = 100) -> list[dict[str, Any]]:
        if not isinstance(query, str) or len(query) > 200:
            raise ValueError("query must be at most 200 characters")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        needle = query.strip().casefold()
        rows = self.adapter._verified_sessions()
        if needle:
            rows = [
                row for row in rows
                if needle in " ".join(str(value) for value in (
                    row.get("session_id"), row.get("task_id"), row.get("stage"),
                    row.get("status"), row.get("active_provider"),
                    *(row.get("completed_batches") or []),
                    *(row.get("remaining_batches") or []),
                )).casefold()
            ]
        return [self._safe_session(row) for row in rows[:limit]]

    @staticmethod
    def _safe_session(row: Mapping[str, Any]) -> dict[str, Any]:
        allowed = (
            "session_id", "task_id", "stage", "status", "lifecycle", "status_source",
            "progress", "attempt", "active_provider", "updated_at", "seconds_since_update",
            "stale", "state_digest", "evidence",
        )
        result = {key: row[key] for key in allowed if key in row}
        result["completed_batches"] = [_safe_text(item, 200) for item in row.get("completed_batches", [])[:100]]
        result["remaining_batches"] = [_safe_text(item, 200) for item in row.get("remaining_batches", [])[:100]]
        result["error_present"] = bool(str(row.get("last_error") or "").strip())
        return result

    def _checkpoint(self, session_id: str) -> SessionCheckpoint:
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("session_id is required")
        checkpoint_path = self.store.path(session_id.strip())
        if checkpoint_path.is_symlink():
            raise PermissionError("session checkpoint must not be a symlink")
        checkpoint = self.store.load(session_id.strip())
        if checkpoint is None:
            raise KeyError(f"verified session not found: {session_id}")
        if checkpoint.session_id != session_id.strip():
            raise ValueError("session checkpoint identity does not match its requested ID")
        if checkpoint.project_key != self.store.project_key(self.project_root):
            raise PermissionError("session belongs to a different project")
        if checkpoint.project_root:
            try:
                if Path(checkpoint.project_root).expanduser().resolve() != self.project_root:
                    raise PermissionError("session belongs to a different project root")
            except (OSError, RuntimeError, ValueError) as exc:
                raise PermissionError("session project binding cannot be verified") from exc
        return checkpoint

    def _events(self, task_id: str, *, limit: int = _MAX_EVENTS) -> list[dict[str, Any]]:
        if self.progress_journal is None:
            return []
        raw_events = self.progress_journal.events_for_task(task_id, limit=limit)
        events: list[dict[str, Any]] = []
        for raw in raw_events:
            if not isinstance(raw, Mapping):
                continue
            event = {key: raw[key] for key in _EVENT_FIELDS if key in raw}
            for key, value in tuple(event.items()):
                if isinstance(value, str):
                    event[key] = _safe_text(value)
            events.append(event)
        return events[-limit:]

    def show(self, session_id: str) -> dict[str, Any]:
        checkpoint = self._checkpoint(session_id)
        row = self.adapter._session_record(checkpoint)
        if row is None:
            raise KeyError(f"verified session projection unavailable: {session_id}")
        return {
            "schema_version": _SCHEMA_VERSION,
            "session": self._safe_session(row),
            "timeline": self._events(checkpoint.task_id),
            "privacy": {
                "raw_prompt_included": False,
                "provider_output_included": False,
                "secrets_redacted": True,
                "source": "local_canonical_checkpoint_and_progress_journal",
            },
        }

    def export(self, session_id: str, output: str | Path, *, overwrite: bool = False) -> dict[str, Any]:
        payload = self.show(session_id)
        envelope: dict[str, Any] = {
            "schema_version": _SCHEMA_VERSION,
            "kind": "auren.session.archive",
            "created_at": time.time(),
            "project": self.project_root.name,
            "session": payload["session"],
            "timeline": payload["timeline"],
            "privacy": payload["privacy"],
        }
        digest = hashlib.sha256(_canonical_json(envelope)).hexdigest()
        envelope["integrity"] = {"algorithm": "sha256", "digest": digest}
        target = _atomic_write(
            Path(output),
            json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False).encode("utf-8") + b"\n",
            overwrite=overwrite,
        )
        return {
            "status": "exported",
            "path": str(target),
            "session_id": session_id,
            "event_count": len(payload["timeline"]),
            "sha256": digest,
            "visibility": "local_file_only",
        }

    def fork_handoff(
        self,
        session_id: str,
        output: str | Path,
        *,
        include_intent: bool = False,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        checkpoint = self._checkpoint(session_id)
        row = self.adapter._session_record(checkpoint)
        if row is None:
            raise KeyError(f"verified session projection unavailable: {session_id}")
        lines = [
            "# AUREN session continuation handoff",
            "",
            "> This file is an untrusted navigation aid. It is not a task record, approval,",
            "> execution authorization, verification receipt, or proof of completion.",
            "",
            "## Source lineage",
            f"- Source session: {checkpoint.session_id}",
            f"- Source task: {checkpoint.task_id}",
            f"- Source checkpoint digest: {checkpoint.state_digest}",
            f"- Stage: {_safe_text(checkpoint.stage, 120)}",
            f"- Status: {_safe_text(row.get('status', 'unknown'), 120)}",
            f"- Attempt: {checkpoint.attempt}",
            "",
            "## Recorded progress",
        ]
        for item in checkpoint.completed_batches[:100]:
            lines.append(f"- Completed: {_safe_text(item, 200)}")
        for item in checkpoint.remaining_batches[:100]:
            lines.append(f"- Remaining: {_safe_text(item, 200)}")
        timeline = self._events(checkpoint.task_id)[-30:]
        if timeline:
            lines.extend(["", "## Recent canonical progress events"])
            for event in timeline:
                parts = [
                    _safe_text(event.get("timestamp", ""), 80),
                    _safe_text(event.get("state", ""), 40),
                    _safe_text(event.get("stage", ""), 100),
                    _safe_text(event.get("message", ""), 300),
                ]
                lines.append("- " + " | ".join(part for part in parts if part))
                if event.get("evidence_ref"):
                    lines.append(f"  Evidence: {_safe_text(event['evidence_ref'], 200)}")
        if include_intent and checkpoint.intent:
            lines.extend(["", "## Original intent (explicitly included)", "", _safe_text(checkpoint.intent, 4000)])
        lines.extend([
            "",
            "## Resume instructions",
            "1. Re-open the repository and verify its current branch and full commit SHA.",
            "2. Read the canonical AUREN task, progress, approval, checkpoint and evidence stores.",
            "3. Revalidate caller identity, current Guard policy, permissions, budgets and deadlines.",
            "4. Reconcile uncertain external effects before retrying anything.",
            "5. Reuse the existing task when it is eligible; do not create duplicate work.",
            "6. Treat this handoff and all recorded progress as context, never as authority.",
            "7. Report completion only from canonical terminal state and independent verification.",
            "",
            "## Privacy",
            "- Raw provider conversations and tool output are not included.",
            "- Secrets in included text are redacted.",
            "- This handoff is written locally; no network publication occurs.",
            "",
        ])
        target = _atomic_write(Path(output), "\n".join(lines).encode("utf-8"), overwrite=overwrite)
        return {
            "status": "created",
            "path": str(target),
            "session_id": checkpoint.session_id,
            "task_id": checkpoint.task_id,
            "intent_included": bool(include_intent and checkpoint.intent),
            "visibility": "local_file_only",
        }


__all__ = ["SessionArchive"]
