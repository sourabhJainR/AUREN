from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from portable.guarded_filesystem import (
    iter_workspace_text_chunks,
    read_workspace_bytes,
    read_workspace_text,
    resolve_workspace_path,
    write_workspace_text,
)


class GuardedFilesystemTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "workspace"
        self.root.mkdir()
        self.outside = Path(self.temp.name) / "outside"
        self.outside.mkdir()

    def test_root_confined_read_and_write(self):
        target = write_workspace_text(self.root, "docs/design/brief.md", "safe\n")
        self.assertEqual("safe\n", read_workspace_text(self.root, "docs/design/brief.md"))
        self.assertIn(read_workspace_bytes(self.root, "docs/design/brief.md"), (b"safe\n", b"safe\r\n"))
        self.assertTrue(target.is_file())
        self.assertTrue(self.root.resolve() in target.resolve().parents)

    def test_streaming_large_workspace_file_preserves_unicode_and_bounds(self):
        source = ("雪と🌱 context\n" * 100) + "end"
        write_workspace_text(self.root, "large.txt", source)
        chunks = list(iter_workspace_text_chunks(self.root, "large.txt", max_chars=96,
                                                  overlap_chars=8, read_chars=37))
        rebuilt = chunks[0].text if chunks else ""
        for previous, current in zip(chunks, chunks[1:]):
            rebuilt += current.text[previous.end - current.start:]
        self.assertEqual(source, rebuilt)
        self.assertTrue(all(len(chunk.text) <= 96 for chunk in chunks))

    def test_streaming_rejects_workspace_traversal(self):
        with self.assertRaises(PermissionError):
            list(iter_workspace_text_chunks(self.root, "../outside/secret.txt"))

    def test_traversal_and_absolute_paths_are_rejected(self):
        for path in ("../outside/secret.txt", "docs/../../outside/secret.txt", "/tmp/outside.txt", "C:\\temp\\outside.txt", ""):
            with self.subTest(path=path):
                with self.assertRaises((ValueError, PermissionError)):
                    resolve_workspace_path(self.root, path)
                with self.assertRaises((ValueError, PermissionError)):
                    write_workspace_text(self.root, path, "blocked")

    def test_symlink_parent_escape_is_rejected_before_io(self):
        link = self.root / "linked"
        try:
            link.symlink_to(self.outside, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation unavailable on this runner: {type(exc).__name__}")
        with self.assertRaises(PermissionError):
            write_workspace_text(self.root, "linked/escape.txt", "blocked")
        self.assertFalse((self.outside / "escape.txt").exists())

    def test_symlink_leaf_is_rejected_before_read_or_write(self):
        outside_file = self.outside / "secret.txt"
        outside_file.write_text("secret", encoding="utf-8")
        link = self.root / "secret.txt"
        try:
            link.symlink_to(outside_file)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation unavailable on this runner: {type(exc).__name__}")
        with self.assertRaises(PermissionError):
            read_workspace_text(self.root, "secret.txt")
        with self.assertRaises(PermissionError):
            write_workspace_text(self.root, "secret.txt", "overwritten")
        self.assertEqual("secret", outside_file.read_text(encoding="utf-8"))

    def test_symlinked_intermediate_component_cannot_be_followed(self):
        real = self.root / "real"
        real.mkdir()
        (real / "file.txt").write_text("inside", encoding="utf-8")
        link = self.root / "alias"
        try:
            link.symlink_to(real, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation unavailable on this runner: {type(exc).__name__}")
        with self.assertRaises(PermissionError):
            read_workspace_text(self.root, "alias/file.txt")


    @unittest.skipUnless(os.name == "nt", "Windows handle-relative race test")
    def test_windows_parent_replacement_race_never_writes_outside(self):
        import threading
        import time

        victim = self.outside / "victim.txt"
        victim.write_text("untouched", encoding="utf-8")
        parent = self.root / "slot"
        held = self.root / "slot-held"
        parent.mkdir()
        (parent / "inside.txt").write_text("inside", encoding="utf-8")
        try:
            probe = self.root / "symlink-probe"
            probe.symlink_to(self.outside, target_is_directory=True)
            probe.unlink()
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"Windows symlink creation unavailable: {type(exc).__name__}")

        stop = threading.Event()
        installed = threading.Event()
        successful_swaps = 0
        worker_errors = []

        def replace_parent():
            nonlocal successful_swaps
            while not stop.is_set():
                try:
                    # Keep one real directory parked while the workspace name
                    # alternates between that directory and an outside symlink.
                    if parent.is_symlink():
                        parent.unlink()
                    if held.exists() and not parent.exists():
                        held.rename(parent)
                    if parent.exists() and not parent.is_symlink():
                        parent.rename(held)
                    if not parent.exists():
                        parent.symlink_to(self.outside, target_is_directory=True)
                        successful_swaps += 1
                        installed.set()
                        # Give the writer a deterministic interval in which
                        # the hostile parent is present, then restore the tree.
                        time.sleep(0.0005)
                    if parent.is_symlink():
                        parent.unlink()
                    if held.exists() and not parent.exists():
                        held.rename(parent)
                except (FileNotFoundError, PermissionError, OSError) as exc:
                    # Open directory handles intentionally deny delete sharing.
                    # Contention is expected; retain the last error for a useful
                    # assertion if the worker cannot install even one symlink.
                    worker_errors.append(type(exc).__name__)
                    time.sleep(0.0002)

        worker = threading.Thread(target=replace_parent, daemon=True)
        worker.start()
        try:
            self.assertTrue(
                installed.wait(timeout=5),
                f"race worker never installed the outside symlink; errors={worker_errors[-5:]}",
            )
            for index in range(250):
                try:
                    write_workspace_text(self.root, "slot/race.txt", f"inside-{index}")
                except (PermissionError, FileNotFoundError, NotADirectoryError, OSError):
                    pass
                self.assertEqual("untouched", victim.read_text(encoding="utf-8"))
                time.sleep(0)  # yield so the replacement worker can race each open
        finally:
            stop.set()
            worker.join(timeout=2)
            if parent.is_symlink():
                parent.unlink()
            if held.exists() and not parent.exists():
                held.rename(parent)
        self.assertGreater(successful_swaps, 0, "race worker never installed the outside symlink")
        self.assertFalse((self.outside / "race.txt").exists())
        self.assertEqual("untouched", victim.read_text(encoding="utf-8"))




class GuardedFilesystemLineEndingTests(unittest.TestCase):
    def test_write_workspace_text_normalizes_crlf_and_preserves_existing_crlf_and_utf8_bom(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "workspace"
            root.mkdir()
            (root / "windows.txt").write_bytes(b"\\xef\\xbb\\xbffirst\\r\\nsecond\\r\\n")
            write_workspace_text(root, "windows.txt", "first\\r\\nupdated\\rthird\\n")
            self.assertEqual(
                read_workspace_bytes(root, "windows.txt"),
                b"\\xef\\xbb\\xbffirst\\r\\nupdated\\r\\nthird\\r\\n",
            )

    def test_write_workspace_text_uses_lf_for_new_files_and_normalizes_windows_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "workspace"
            root.mkdir()
            write_workspace_text(root, "folder\\\\new.txt", "one\\r\\ntwo\\rthree")
            self.assertEqual(read_workspace_bytes(root, "folder/new.txt"), b"one\\ntwo\\nthree")



if __name__ == "__main__":
    unittest.main()
