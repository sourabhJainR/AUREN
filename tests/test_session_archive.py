from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from portable.session_archive import SessionArchive
from portable.session_state import SessionCheckpoint, SessionStore


class FakeJournal:
    def __init__(self, events):
        self.events = events

    def events_for_task(self, task_id, *, limit=100):
        return [dict(item) for item in self.events if item.get("task_id") == task_id][-limit:]


class SessionArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "repo"
        self.root.mkdir()
        self.store = SessionStore(Path(self.temp.name) / "sessions")
        self.checkpoint = SessionCheckpoint(
            session_id="session-1",
            task_id="task-1",
            project_key=self.store.project_key(self.root),
            stage="testing",
            completed_batches=["unit"],
            remaining_batches=["integration"],
            active_provider="codex",
            attempt=2,
            project_root=str(self.root),
            intent="Fix the issue using api_key=do-not-export",
        )
        self.store.save(self.checkpoint)
        self.journal = FakeJournal([
            {
                "sequence": 1, "task_id": "task-1", "event": "started",
                "state": "running", "stage": "planning",
                "message": "Authorization: Bearer abc.def.ghi",
                "timestamp": "2026-12-28T10:00:00Z",
                "metadata": {"private": "must not be exported"},
            },
            {
                "sequence": 2, "task_id": "other-task", "event": "started",
                "state": "running", "stage": "planning", "message": "other project",
            },
        ])
        self.archive = SessionArchive(
            self.root, session_store=self.store, progress_journal=self.journal,
        )

    def tearDown(self):
        self.temp.cleanup()

    def test_show_projects_only_allowlisted_redacted_events_and_omits_intent(self):
        result = self.archive.show("session-1")
        self.assertEqual(result["session"]["session_id"], "session-1")
        self.assertEqual(len(result["timeline"]), 1)
        self.assertIn("[REDACTED]", result["timeline"][0]["message"])
        self.assertNotIn("metadata", result["timeline"][0])
        self.assertNotIn("intent", json.dumps(result))
        self.assertFalse(result["privacy"]["raw_prompt_included"])

    def test_search_uses_verified_project_scoped_sessions(self):
        self.assertEqual([row["session_id"] for row in self.archive.list_sessions("codex")], ["session-1"])
        self.assertEqual(self.archive.list_sessions("missing"), [])

    def test_export_is_content_addressed_private_and_refuses_overwrite(self):
        output = self.root / "session.json"
        result = self.archive.export("session-1", output)
        payload = json.loads(output.read_text(encoding="utf-8"))
        integrity = payload.pop("integrity")
        digest = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")).hexdigest()
        self.assertEqual(integrity["digest"], digest)
        self.assertEqual(result["visibility"], "local_file_only")
        self.assertNotIn("do-not-export", output.read_text(encoding="utf-8"))
        with self.assertRaises(FileExistsError):
            self.archive.export("session-1", output)
        self.archive.export("session-1", output, overwrite=True)
        if os.name != "nt":
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)

    def test_fork_handoff_keeps_source_immutable_and_excludes_intent_by_default(self):
        before = self.store.load("session-1").state_digest
        output = self.root / "handoff.md"
        result = self.archive.fork_handoff("session-1", output)
        body = output.read_text(encoding="utf-8")
        self.assertIn("untrusted navigation aid", body)
        self.assertIn("Recent canonical progress events", body)
        self.assertIn("[REDACTED]", body)
        self.assertNotIn("Fix the issue", body)
        self.assertNotIn("do-not-export", body)
        self.assertEqual(result["intent_included"], False)
        self.assertEqual(self.store.load("session-1").state_digest, before)

    def test_intent_requires_explicit_opt_in_and_is_redacted(self):
        output = self.root / "handoff-with-intent.md"
        self.archive.fork_handoff("session-1", output, include_intent=True)
        body = output.read_text(encoding="utf-8")
        self.assertIn("Fix the issue", body)
        self.assertNotIn("do-not-export", body)
        self.assertIn("[REDACTED]", body)

    def test_rejects_cross_project_session(self):
        other = Path(self.temp.name) / "other"
        other.mkdir()
        archive = SessionArchive(other, session_store=self.store)
        with self.assertRaises((KeyError, PermissionError)):
            archive.show("session-1")

    def test_refuses_symlink_output(self):
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        target = self.root / "target"
        target.write_text("safe", encoding="utf-8")
        link = self.root / "link"
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("symlink creation is not permitted")
        with self.assertRaises(ValueError):
            self.archive.export("session-1", link)


if __name__ == "__main__":
    unittest.main()
