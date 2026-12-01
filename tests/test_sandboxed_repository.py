import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portable.canonical_execution_plan import CanonicalExecutionPlan, execution_plan_scope
from portable.sandboxed_repository import CommandSpec, SandboxedRepository


class SandboxedRepositoryTests(unittest.TestCase):
    @staticmethod
    def _plan():
        return CanonicalExecutionPlan.from_mapping({
            "target": {
                "repository": "acme/product",
                "branch": "main",
                "base_sha": "a" * 40,
                "allowed_paths": ["output/**"],
                "governance_repository": "acme/auren",
            },
            "requirements": ["Run a synthetic repository validation."],
            "acceptance": ["Unverified subprocess execution is denied in plan scope."],
            "required_capabilities": ["workspace_filesystem"],
            "capabilities": [{
                "name": "workspace_filesystem",
                "available": True,
                "evidence": "synthetic test host",
            }],
            "stopping_condition": "Stop when the command boundary is not verified.",
        })

    def test_plan_scope_denies_execute_before_copy_or_process_launch(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "sample.py").write_text("print('ok')\\n")
            repo = SandboxedRepository(root)
            with execution_plan_scope(self._plan(), repository_root=root):
                with patch("portable.sandboxed_repository.shutil.copytree") as copytree, \\
                     patch("portable.sandboxed_repository.subprocess.run") as run:
                    with self.assertRaisesRegex(PermissionError, "raw subprocess execution is blocked"):
                        repo.execute((CommandSpec("run", ("python", "sample.py")),))
                copytree.assert_not_called()
                run.assert_not_called()

    def test_plan_scope_denies_execute_patch_before_applying_patch(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            repo = SandboxedRepository(root)
            with execution_plan_scope(self._plan(), repository_root=root):
                with patch("portable.sandboxed_repository.shutil.copytree") as copytree:
                    with self.assertRaisesRegex(PermissionError, "raw subprocess execution is blocked"):
                        repo.execute_patch(
                            {"output/result.txt": "synthetic"},
                            (CommandSpec("run", ("python", "-c", "print('ok')")),),
                        )
                copytree.assert_not_called()
                self.assertFalse((root / "output" / "result.txt").exists())

    def test_private_command_runner_cannot_bypass_plan_scope(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            repo = SandboxedRepository(root)
            with execution_plan_scope(self._plan(), repository_root=root):
                with patch("portable.sandboxed_repository.subprocess.run") as run:
                    with self.assertRaisesRegex(PermissionError, "raw subprocess execution is blocked"):
                        repo._execute_one(root, CommandSpec("run", ("python", "-c", "print('no')")), None)
                run.assert_not_called()

    def test_inspection_and_successful_execution(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "sample.py").write_text("print('ok')\n")
            repo = SandboxedRepository(root)
            inspection = repo.inspect()
            self.assertIn("sample.py", inspection.files)
            result = repo.execute((CommandSpec("run", ("python", "sample.py")),))
            self.assertTrue(result.passed)
            self.assertTrue(result.evidence_ids)

    def test_command_allowlist_and_no_source_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            target = root / "sample.py"
            target.write_text("print('ok')\n")
            before = target.read_bytes()
            repo = SandboxedRepository(root)
            with self.assertRaises(PermissionError):
                repo.execute((CommandSpec("shell", ("bash", "-c", "echo bad")),))
            self.assertEqual(before, target.read_bytes())

    def test_failure_is_captured_and_bounded(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "sample.py").write_text("raise SystemExit(3)\n")
            result = SandboxedRepository(root).execute(
                (CommandSpec("run", ("python", "sample.py"), timeout_seconds=5),)
            )
            self.assertFalse(result.passed)
            self.assertEqual(result.failure, "run")
            self.assertEqual(result.commands[0].return_code, 3)


if __name__ == "__main__":
    unittest.main()
