"""End-to-end tests for canonical plan admission and write-boundary enforcement."""
import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from portable.canonical_execution_plan import (
    CanonicalExecutionPlan, execution_plan_scope,
)
from portable.execution_controller import ExecutionController
from portable.engineering_design_guard import EngineeringDesignGuard
from portable.guarded_filesystem import write_workspace_text
from portable.bounded_subprocess import run_bounded_command


def _plan_write_handler(payload):
    write_workspace_text(payload["root"], payload["path"], "plan-scoped write")
    criteria = payload["_auren_execution_plan"]["acceptance"]
    return {
        "success": True, "detail": "written", "evidence": ["workspace-write"],
        "acceptance_evidence": {criterion: ["workspace-write"] for criterion in criteria},
    }




def structured_plan_write_handler(payload):
    write_workspace_text(payload["root"], payload["path"], "matrix-scoped write")
    try:
        write_workspace_text(payload["root"], "secrets/result.txt", "must be denied")
    except PermissionError:
        pass
    else:
        raise AssertionError("out-of-scope write was not rejected")
    criterion = payload["_auren_execution_plan"]["acceptance"][0]
    return {
        "success": True,
        "acceptance_evidence": {
            criterion: {
                "implementation": "portable/guarded_filesystem.py",
                "positive_test": "tests/test_canonical_execution_plan.py::matrix_positive",
                "negative_test": "tests/test_canonical_execution_plan.py::matrix_negative",
                "integration_test": "tests/integration/fileoperations_execution_plan.py",
                "evidence_uri": "urn:auren:test:acceptance-matrix",
                "residual_risk": "Synthetic signer used only by this regression.",
            },
        },
    }


def legacy_matrix_handler(payload):
    criterion = payload["_auren_execution_plan"]["acceptance"][0]
    return {"success": True, "acceptance_evidence": {criterion: ["legacy-reference"]}}

class CanonicalExecutionPlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        subprocess.run(["git", "init", "-b", "main", str(self.root)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.name", "AUREN Tests"], check=True)
        subprocess.run(["git", "-C", str(self.root), "config", "user.email", "auren-tests@example.invalid"], check=True)
        (self.root / "README.md").write_text("fixture\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.root), "add", "README.md"], check=True)
        subprocess.run(["git", "-C", str(self.root), "commit", "-m", "fixture"], check=True, capture_output=True)
        self.head = subprocess.run(
            ["git", "-C", str(self.root), "rev-parse", "HEAD"],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        self.env = patch.dict(os.environ, {"AUREN_REPOSITORY_SLUG": "acme/fileoperations"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def plan(self, allowed_paths=("output/**",)):
        return {
            "target": {
                "repository": "acme/fileoperations",
                "branch": "main",
                "base_sha": self.head,
                "allowed_paths": list(allowed_paths),
                "governance_repository": "acme/auren",
            },
            "requirements": ["REQ-1"],
            "acceptance": ["Output is written only inside the approved path."],
            "required_capabilities": ["workspace_filesystem"],
            "capabilities": [{
                "name": "workspace_filesystem",
                "available": True,
                "evidence": "guarded-filesystem integration test",
            }],
            "stopping_condition": "All required checks pass or execution is blocked.",
        }

    def test_plan_digest_is_stable_and_runtime_identity_is_exact(self):
        plan = CanonicalExecutionPlan.from_mapping(self.plan())
        self.assertNotIn("acceptance_matrix_required", plan.payload())
        self.assertEqual(plan.digest, CanonicalExecutionPlan.from_mapping(plan.payload()).digest)
        plan.validate_runtime(repository="acme/fileoperations", branch="main", head_sha=self.head)
        with self.assertRaises(PermissionError):
            plan.validate_runtime(repository="acme/other", branch="main", head_sha=self.head)
        with self.assertRaises(PermissionError):
            plan.validate_runtime(repository="acme/fileoperations", branch="main", head_sha="b" * 40)

        with self.assertRaises(PermissionError):
            plan.validate_runtime(
                repository="acme/fileoperations", branch="main", head_sha=self.head,
                host_capabilities={"workspace_filesystem": False},
            )
        with self.assertRaises(PermissionError):
            plan.validate_runtime(
                repository="acme/fileoperations", branch="main", head_sha=self.head,
                host_capabilities={},
            )

        sandbox_plan = self.plan()
        sandbox_plan["required_capabilities"].append("isolated_sandbox")
        sandbox_plan["capabilities"].append({
            "name": "isolated_sandbox",
            "available": True,
            "evidence": "operator-declared sandbox requirement",
        })
        with self.assertRaises(PermissionError):
            CanonicalExecutionPlan.from_mapping(sandbox_plan).validate_runtime(
                repository="acme/fileoperations",
                branch="main",
                head_sha=self.head,
                host_capabilities={
                    "workspace_filesystem": True,
                    "isolated_sandbox": False,
                },
            )

    def test_guarded_filesystem_enforces_plan_scope(self):
        plan = CanonicalExecutionPlan.from_mapping(self.plan())
        with execution_plan_scope(plan, repository_root=self.root):
            write_workspace_text(self.root, "output/result.txt", "allowed")
            with self.assertRaises(PermissionError):
                write_workspace_text(self.root, "secrets/result.txt", "denied")
        self.assertEqual((self.root / "output/result.txt").read_text(encoding="utf-8"), "allowed")
        self.assertFalse((self.root / "secrets/result.txt").exists())

    def test_unbound_plan_scope_denies_write_before_side_effect(self):
        plan = CanonicalExecutionPlan.from_mapping(self.plan())
        with execution_plan_scope(plan):
            with self.assertRaisesRegex(PermissionError, "bound repository root"):
                write_workspace_text(self.root, "output/unbound.txt", "denied")
        self.assertFalse((self.root / "output/unbound.txt").exists())

    def test_bound_plan_scope_rejects_another_workspace_root(self):
        plan = CanonicalExecutionPlan.from_mapping(self.plan())
        with tempfile.TemporaryDirectory() as other:
            with execution_plan_scope(plan, repository_root=self.root):
                with self.assertRaisesRegex(PermissionError, "does not match"):
                    write_workspace_text(other, "output/escaped.txt", "denied")
            self.assertFalse((Path(other) / "output/escaped.txt").exists())

    def test_bound_plan_scope_rejects_symlink_to_another_workspace_root(self):
        plan = CanonicalExecutionPlan.from_mapping(self.plan())
        with tempfile.TemporaryDirectory() as other:
            link = self.root / "external-workspace"
            try:
                link.symlink_to(other, target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"directory symlinks are unavailable: {exc}")
            with execution_plan_scope(plan, repository_root=self.root):
                with self.assertRaisesRegex(PermissionError, "does not match"):
                    write_workspace_text(link, "output/escaped.txt", "denied")
            self.assertFalse((Path(other) / "output/escaped.txt").exists())

    def test_plan_scoped_work_denies_raw_subprocess(self):
        plan = CanonicalExecutionPlan.from_mapping(self.plan())
        with execution_plan_scope(plan):
            with self.assertRaises(PermissionError):
                run_bounded_command(["python", "-c", "print('must not run')"], timeout_seconds=2)

    def test_controller_binds_plan_and_allows_scoped_write(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        task = controller.submit(
            "plan_write",
            {"root": str(self.root), "path": "output/result.txt"},
            execution_plan=self.plan(),
        )
        controller.run_once(task.id)
        self.assertEqual((self.root / "output/result.txt").read_text(encoding="utf-8"), "plan-scoped write")
        self.assertEqual(controller.task(task.id).state, "completed")
        acceptance = controller.evidence_ledger.resolve(
            f"acceptance:{task.id}:0", repository="acme/fileoperations", head_sha=self.head,
        )
        self.assertIsNotNone(acceptance)
        self.assertEqual(acceptance["evidence_type"], "execution_acceptance")
        self.assertEqual(acceptance["status"], "unknown")  # no trusted signer configured


    def test_controller_records_signed_acceptance_matrix(self):
        controller = ExecutionController(
            self.root,
            evidence_signer=lambda value: {
                "signer_id": "synthetic-test-signer",
                "signature": hashlib.sha256(value).hexdigest(),
            },
        )
        controller.register_handler(
            "structured_plan_write", structured_plan_write_handler, execution_class="read_only"
        )
        plan = self.plan()
        plan["acceptance_matrix_required"] = True
        canonical = CanonicalExecutionPlan.from_mapping(plan)
        self.assertEqual(
            canonical.digest,
            CanonicalExecutionPlan.from_mapping(canonical.payload()).digest,
        )
        task = controller.submit(
            "structured_plan_write",
            {"root": str(self.root), "path": "output/matrix.txt"},
            execution_plan=plan,
        )
        controller.run_once(task.id)
        completed = controller.task(task.id)
        self.assertIsNotNone(completed)
        self.assertEqual(completed.state, "completed")
        matrix = controller.evidence_ledger.resolve(
            f"acceptance-matrix:{task.id}:{completed.attempts}",
            repository="acme/fileoperations", head_sha=self.head,
        )
        self.assertIsNotNone(matrix)
        self.assertEqual(matrix["evidence_type"], "acceptance_matrix")
        self.assertEqual(matrix["status"], "passed")
        self.assertFalse((self.root / "secrets/result.txt").exists())

    def test_controller_records_unknown_matrix_without_signer(self):
        controller = ExecutionController(self.root)
        controller.register_handler(
            "structured_plan_write", structured_plan_write_handler, execution_class="read_only"
        )
        plan = self.plan()
        plan["acceptance_matrix_required"] = True
        task = controller.submit(
            "structured_plan_write",
            {"root": str(self.root), "path": "output/matrix-unknown.txt"},
            work_key="acceptance-matrix-unsigned",
            execution_plan=plan,
        )
        controller.run_once(task.id)
        completed = controller.task(task.id)
        self.assertIsNotNone(completed)
        self.assertEqual(completed.state, "completed")
        matrix = controller.evidence_ledger.resolve(
            f"acceptance-matrix:{task.id}:{completed.attempts}",
            repository="acme/fileoperations", head_sha=self.head,
        )
        self.assertIsNotNone(matrix)
        self.assertEqual(matrix["status"], "unknown")
        self.assertEqual(matrix["evidence_type"], "acceptance_matrix")

    def test_required_acceptance_matrix_rejects_legacy_references(self):
        controller = ExecutionController(self.root)
        controller.register_handler(
            "legacy_matrix", legacy_matrix_handler, execution_class="read_only"
        )
        plan = self.plan()
        plan["acceptance_matrix_required"] = True
        task = controller.submit(
            "legacy_matrix", {"root": str(self.root)}, execution_plan=plan,
        )
        try:
            controller.run_once(task.id)
        except RuntimeError:
            pass
        failed = controller.task(task.id)
        self.assertIsNotNone(failed)
        self.assertEqual(failed.state, "failed")
        matrix = controller.evidence_ledger.resolve(
            f"acceptance-matrix:{task.id}:{failed.attempts}",
            repository="acme/fileoperations", head_sha=self.head,
        )
        self.assertIsNone(matrix)

    def test_controller_blocks_out_of_scope_write_before_file_creation(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        task = controller.submit(
            "plan_write",
            {"root": str(self.root), "path": "outside/result.txt"},
            execution_plan=self.plan(),
        )
        with self.assertRaises(PermissionError):
            controller.run_once(task.id)
        self.assertFalse((self.root / "outside/result.txt").exists())
        self.assertEqual(controller.task(task.id).state, "failed")

    def test_feasibility_receipt_surfaces_existing_implementation_to_reuse(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        plan = self.plan()
        plan["requirements"] = ["Improve durable retry and resume behavior."]
        runtime_review = EngineeringDesignGuard.recommend_approaches(
            Path(__file__).resolve().parents[1],
            "Improve durable retry and resume behavior.",
            risk="medium",
        )
        reviewed_paths = sorted({
            f"runtime:{path}"
            for recommendation in runtime_review["recommendations"]
            for path in recommendation.get("repository_evidence", ())
            if path.endswith(".py") and (
                path.startswith("portable/") or path.startswith(".ai-harness/runtime/")
            )
        })
        self.assertIn("runtime:portable/execution_controller.py", reviewed_paths)
        with self.assertRaises(PermissionError):
            controller.submit(
                "plan_write",
                {"root": str(self.root), "path": "output/reuse-review.txt"},
                execution_plan=plan,
            )
        plan["reuse_decision"] = "reuse_existing"
        plan["reuse_reviewed_paths"] = reviewed_paths
        task = controller.submit(
            "plan_write",
            {"root": str(self.root), "path": "output/reuse-review.txt"},
            execution_plan=plan,
        )
        receipt = task.payload["_auren_feasibility_review"]
        recommendations = receipt["reuse_review"]["runtime_repository"]["recommendations"]
        self.assertTrue(recommendations)
        self.assertIn("durable state machine + deadline scheduling", {
            recommendation["pattern"] for recommendation in recommendations
        })

    def test_controller_rejects_a_second_workspace_root(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        with tempfile.TemporaryDirectory() as other_root:
            task = controller.submit(
                "plan_write",
                {"root": other_root, "path": "output/escaped-root.txt"},
                execution_plan=self.plan(),
            )
            with self.assertRaises(PermissionError):
                controller.run_once(task.id)
            self.assertFalse((Path(other_root) / "output/escaped-root.txt").exists())
            self.assertEqual(controller.task(task.id).state, "failed")

    def test_required_ci_checks_need_trusted_provider_and_exact_head(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        plan = self.plan()
        plan["required_checks"] = ["unit"]
        plan["required_capabilities"].append("ci")
        plan["capabilities"].append({
            "name": "ci", "available": True, "evidence": "CI provider configured",
        })
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}):
            with self.assertRaises(PermissionError):
                controller.submit(
                    "plan_write", {"root": str(self.root), "path": "output/result.txt"},
                    execution_plan=plan,
                )

    def test_tool_contract_requires_trusted_registry_schema(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        plan = self.plan()
        plan["tool_contracts"] = [{
            "name": "workspace.write",
            "schema": {
                "type": "object", "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
            "arguments": {"path": "output/result.txt"},
        }]
        with self.assertRaises(PermissionError):
            controller.submit(
                "plan_write", {"root": str(self.root), "path": "output/result.txt"},
                execution_plan=plan,
            )

    def test_infeasible_requirements_are_rejected_before_task_creation(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        cases = (
            (
                ("Build live market quotes.", "Use a free provider with 15-minute delayed quotes.", "Show delayed data as real-time."),
                (),
            ),
            (
                ("Provide durable historical price analytics.",),
                ("Do not store external market data.",),
            ),
            (
                ("Fetch from the internet.",),
                ("The application must work offline with no network access.",),
            ),
            (
                ("Run every action fully autonomously without human approval.",),
                ("Require human approval for every action.",),
            ),
        )
        for index, (requirements, constraints) in enumerate(cases):
            with self.subTest(case=index):
                plan = self.plan()
                plan["requirements"] = list(requirements)
                plan["constraints"] = list(constraints)
                work_key = f"infeasible-plan-{index}"
                with self.assertRaises(PermissionError):
                    controller.submit(
                        "plan_write",
                        {"root": str(self.root), "path": f"output/rejected-{index}.txt"},
                        work_key=work_key,
                        execution_plan=plan,
                    )
                self.assertIsNone(controller.task_by_work_key(work_key))
        self.assertFalse(any(self.root.glob("output/rejected-*.txt")))

    def test_sensitive_data_without_declared_privacy_policy_is_blocked(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        plan = self.plan()
        plan["requirements"] = ["Export personal data to an external analytics service."]
        work_key = "sensitive-data-missing-policy"
        with self.assertRaises(PermissionError) as raised:
            controller.submit(
                "plan_write",
                {"root": str(self.root), "path": "output/personal-data-export.txt"},
                work_key=work_key,
                execution_plan=plan,
            )
        self.assertIn("security/privacy-sensitive", str(raised.exception))
        self.assertIsNone(controller.task_by_work_key(work_key))
        self.assertFalse((self.root / "output/personal-data-export.txt").exists())

    def test_sensitive_data_transfer_requires_trusted_human_approval_gate(self):
        controller = ExecutionController(self.root)
        controller.register_handler("plan_write", _plan_write_handler, execution_class="read_only")
        constraints = (
            "Do not transfer personal or confidential data to external services without explicit human approval.",
            "Obtain explicit human consent before transferring personal data to an external service.",
        )
        for index, constraint in enumerate(constraints):
            with self.subTest(index=index):
                plan = self.plan()
                plan["constraints"] = [constraint]
                work_key = f"privacy-transfer-requires-approval-{index}"
                with self.assertRaises(PermissionError) as raised:
                    controller.submit(
                        "plan_write",
                        {"root": str(self.root), "path": f"output/private-export-{index}.txt"},
                        work_key=work_key,
                        execution_plan=plan,
                    )
                self.assertIn("approval_gated", str(raised.exception))
                self.assertIsNone(controller.task_by_work_key(work_key))
                self.assertFalse((self.root / f"output/private-export-{index}.txt").exists())

        plan = self.plan()
        plan["requirements"] = ["Transfer personal data to an external service."]
        plan["constraints"] = ["Encrypt transferred data and enforce role-based access control."]
        plan["acceptance"] = ["Do not transfer personal data until the user consents."]
        with self.assertRaises(PermissionError) as raised:
            controller.submit(
                "plan_write",
                {"root": str(self.root), "path": "output/consent-export.txt"},
                work_key="privacy-acceptance-consent-gate",
                execution_plan=plan,
            )
        self.assertIn("approval_gated", str(raised.exception))
        self.assertIsNone(controller.task_by_work_key("privacy-acceptance-consent-gate"))
        self.assertFalse((self.root / "output/consent-export.txt").exists())

    def test_unknown_tool_schema_constraint_fails_closed_at_admission(self):
        plan = self.plan()
        plan["tool_contracts"] = [{
            "name": "write_file",
            "schema": {"type": "object", "properties": {"path": {"type": "string", "format": "uri"}}},
            "arguments": {"path": "output/result.txt"},
        }]
        with self.assertRaises(Exception):
            CanonicalExecutionPlan.from_mapping(plan).validate_runtime(
                repository="acme/fileoperations", branch="main", head_sha=self.head,
            )


if __name__ == "__main__":
    unittest.main()
