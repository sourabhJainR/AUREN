import ast
import re
import unittest
from fnmatch import fnmatchcase
from pathlib import Path

from scripts.impact_policy import classify_changes, classify_path, final_status


class ImpactPolicyTests(unittest.TestCase):

    def test_optimizer_paths_have_explicit_impact_coverage(self):
        expected = {
            ".ai-harness/runtime/token_optimizer.py": {
                "tests.test_token_optimizer", "tests.test_context_broker",
                "tests.test_context_evidence_lifecycle",
            },
            "tests/test_token_optimizer.py": {"tests.test_token_optimizer"},
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(required.issubset(set(impact.required_suites)))
                self.assertTrue(impact.hardening_required)

    def test_runtime_resilience_workflow_requires_matrix_for_remote_provider_changes(self):
        workflow = Path(".github/workflows/runtime-resilience.yml").read_text(encoding="utf-8")
        for path in (
            "portable/remote_model_providers.py",
            "tests/test_remote_model_providers.py",
        ):
            with self.subTest(path=path):
                self.assertIn(f'"{path}"', workflow)
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(impact.hardening_required)

    def test_remote_mcp_acceptance_probe_has_required_impact_suites(self):
        expected = {
            "scripts/remote_mcp_acceptance.py": {
                "tests.test_remote_mcp_acceptance", "tests.test_remote_mcp_service",
                "tests.test_guarded_network",
            },
            "tests/test_remote_mcp_acceptance.py": {"tests.test_remote_mcp_acceptance"},
            "tests/test_remote_mcp_network_acceptance.py": {
                "tests.test_remote_mcp_network_acceptance", "tests.test_remote_mcp_service",
            },
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(required.issubset(set(impact.required_suites)))
                self.assertTrue(impact.hardening_required)

    def test_unified_experience_code_paths_have_explicit_regression_suites(self):
        expected = {
            "auren_cli.py": {
                "tests.test_auren_cli_unified_experience",
                "tests.test_mcp_local_client",
                "tests.test_auren_runtime_progress_cli",
            },
            "portable/onboarding.py": {
                "tests.test_local_first_onboarding",
                "tests.test_local_mcp_host",
            },
            "portable/local_composition.py": {
                "tests.test_local_composition",
                "tests.test_local_vibe_owner_approval",
                "tests.test_local_mcp_host",
            },
            "tests/test_local_composition.py": {"tests.test_local_composition"},
            "portable/auren_runtime.py": {"tests.test_auren_runtime_progress_cli"},
            "portable/dashboard_server.py": {"tests.test_control_center_api"},
            "tests/test_local_first_onboarding.py": {"tests.test_local_first_onboarding"},
            "tests/test_auren_cli_unified_experience.py": {"tests.test_auren_cli_unified_experience"},
            "tests/test_auren_runtime_progress_cli.py": {"tests.test_auren_runtime_progress_cli"},
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(required.issubset(set(impact.required_suites)))
                self.assertTrue(impact.hardening_required)

    def test_local_mcp_cli_client_has_mandatory_protocol_and_service_suites(self):
        expected = {
            "portable/mcp_local_client.py": {
                "tests.test_mcp_local_client", "tests.test_remote_mcp_service",
                "tests.test_local_mcp_host",
            },
            "tests/test_mcp_local_client.py": {"tests.test_mcp_local_client"},
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(required.issubset(set(impact.required_suites)))
                self.assertTrue(impact.hardening_required)

    def test_model_provider_adapter_changes_have_required_impact_suites(self):
        expected = {
            "portable/remote_model_providers.py": {
                "tests.test_remote_model_providers", "tests.test_hybrid_model_router",
                "tests.test_guarded_network",
            },
            "portable/hybrid_model_router.py": {
                "tests.test_hybrid_model_router", "tests.test_remote_model_providers",
                "tests.test_execution_controller_guard_policy",
            },
            "tests/test_remote_model_providers.py": {"tests.test_remote_model_providers"},
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(required.issubset(set(impact.required_suites)))
                self.assertTrue(impact.hardening_required)

    def test_local_vibe_owner_approval_test_has_explicit_impact_classification(self):
        impact = classify_path("tests/test_local_vibe_owner_approval.py")
        self.assertIsNotNone(impact)
        self.assertTrue(impact.hardening_required)
        self.assertTrue({
            "tests.test_local_vibe_owner_approval",
            "tests.test_durable_approval",
            "tests.test_vibe_coding_host",
        }.issubset(set(impact.required_suites)))

    def test_scheduler_and_recovery_journal_changes_have_required_impact_suites(self):
        expected = {
            "portable/agent_capabilities.py": {
                "tests.test_adaptive_trigger", "tests.test_trigger_runtime",
                "tests.test_adaptive_runtime_recovery_integration",
            },
            "portable/automation_scheduler.py": {
                "tests.test_adaptive_trigger", "tests.test_trigger_runtime",
                "tests.test_durable_routines", "tests.test_adaptive_runtime_recovery_integration",
            },
            "portable/recovery_decision_journal.py": {
                "tests.test_recovery_decision_journal", "tests.test_engineering_recovery",
                "tests.test_adaptive_runtime_recovery_integration",
            },
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(required.issubset(set(impact.required_suites)))
                self.assertTrue(impact.hardening_required)

    def test_every_recovery_sensitive_source_has_mandatory_test_suites(self):
        expected = {
            "portable/sdk.py": {"tests.test_auren_sdk", "tests.test_agent_execution_guard", "tests.test_execution_controller_guard_policy"},
            "tests/test_auren_sdk.py": {"tests.test_auren_sdk"},
            "portable/agent_org_runtime.py": {"tests.test_agent_org_runtime", "tests.test_agent_execution_guard", "tests.test_agent_profiles", "tests.test_trusted_plan_profile_binding"},
            "portable/adaptive_runtime.py": {"tests.test_trusted_plan_dispatch", "tests.test_adaptive_runtime_recovery_integration", "tests.test_execution_controller_cancellation", "tests.test_remote_mcp_service"},
            "portable/agent_profiles.py": {"tests.test_agent_profiles", "tests.test_agent_org_runtime", "tests.test_agent_execution_guard"},
            "portable/agent_memory.py": {"tests.test_agent_memory", "tests.test_agent_profiles"},
            "tests/test_agent_memory.py": {"tests.test_agent_memory"},
            ".ai-harness/runtime/graph_agent_team.py": {"tests.test_graph_agent_team", "tests.test_agent_memory"},
            ".ai-harness/runtime/__init__.py": {"tests.test_graph_phase_coverage", "tests.test_graph_agent_team_crew_dispatch"},
            "tests/test_graph_phase_coverage.py": {"tests.test_graph_phase_coverage"},
            "tests/test_agent_profiles.py": {"tests.test_agent_profiles"},
            "tests/test_agent_org_runtime.py": {"tests.test_agent_org_runtime"},
            "portable/agent_execution_guard.py": {"tests.test_agent_execution_guard", "tests.test_agent_org_runtime", "tests.test_agent_profiles", "tests.test_trusted_plan_profile_binding"},
            "portable/organization_messaging.py": {"tests.portable.test_organization_messaging"},
            "tests/portable/test_organization_messaging.py": {"tests.portable.test_organization_messaging"},
            "tests/test_agent_execution_guard.py": {"tests.test_agent_execution_guard"},
            ".ai-harness/runtime/canary_evaluator.py": {"tests.test_canary_evaluator", "tests.test_production_evaluator_trust"},
            "portable/external_evaluation_campaign.py": {"tests.test_external_evaluation_campaign", "tests.test_external_evaluator_gateway"},
            "portable/independent_evaluation_attestation.py": {"tests.test_independent_evaluation_attestation", "tests.test_sealed_arena_boundary"},
            "portable/attestation_freshness.py": {"tests.test_attestation_freshness", "tests.test_postgres_attestation_replay_registry"},
            "portable/postgres_attestation_replay_registry.py": {"tests.test_postgres_attestation_replay_registry", "tests.test_attestation_freshness"},
            "tests/test_attestation_freshness.py": {"tests.test_attestation_freshness", "tests.test_postgres_attestation_replay_registry"},
            "tests/test_postgres_attestation_replay_registry.py": {"tests.test_postgres_attestation_replay_registry", "tests.test_attestation_freshness"},
            "tests/test_canary_evaluator.py": {"tests.test_canary_evaluator"},
            "tests/test_production_evaluator_trust.py": {"tests.test_production_evaluator_trust"},
            "tests/test_external_evaluation_campaign.py": {"tests.test_external_evaluation_campaign"},
            "tests/test_independent_evaluation_attestation.py": {"tests.test_independent_evaluation_attestation"},
            "portable/container_sandboxed_arena.py": {"tests.test_container_sandboxed_arena", "tests.test_container_sandboxed_arena_integration"},
            "portable/isolated_arena_runner.py": {"tests.test_isolated_arena_runner", "tests.test_independent_arena"},
            "portable/external_evaluator_gateway.py": {"tests.test_external_evaluator_gateway", "tests.test_external_evaluator_gateway_budget"},
            "portable/sealed_arena_boundary.py": {"tests.test_sealed_arena_boundary", "tests.test_sealed_arena_custody", "tests.test_sealed_arena_signature"},
            "portable/sealed_arena_exchange.py": {"tests.test_sealed_arena_exchange", "tests.test_external_evaluator_gateway"},
            "portable/sealed_arena_signature.py": {"tests.test_sealed_arena_signature", "tests.test_sealed_arena_custody"},
            "portable/sealed_corpus_provenance.py": {"tests.test_sealed_corpus_provenance", "tests.test_sealed_arena_boundary"},
            "portable/side_effect_ledger.py": {"tests.test_side_effect_ledger", "tests.test_provider_operation_lifecycle"},
            "portable/action_governance.py": {"tests.test_durable_approval"},
            "portable/governed_sandbox_execution.py": {"tests.test_governed_sandbox_execution", "tests.test_execution_boundary", "tests.test_durable_approval", "tests.test_side_effect_ledger"},
            "tests/test_governed_sandbox_execution.py": {"tests.test_governed_sandbox_execution", "tests.test_execution_boundary", "tests.test_side_effect_ledger"},
            "portable/ai_coding_agency_bridge.py": {"tests.test_ai_coding_agency_bridge", "tests.test_execution_boundary", "tests.test_durable_approval"},
            "tests/test_ai_coding_agency_bridge.py": {"tests.test_ai_coding_agency_bridge", "tests.test_execution_boundary"},
            "portable/agency_team_orchestrator.py": {"tests.test_agency_team_orchestrator", "tests.test_execution_boundary", "tests.test_durable_approval"},
            "tests/test_agency_team_orchestrator.py": {"tests.test_agency_team_orchestrator", "tests.test_execution_boundary"},
            "tests/test_execution_boundary.py": {"tests.test_execution_boundary", "tests.test_durable_approval", "tests.test_side_effect_ledger"},
            "portable/durable_approval.py": {"tests.test_durable_approval", "tests.test_side_effect_ledger", "tests.test_execution_controller"},
            "tests/test_trusted_plan_approval_preflight.py": {"tests.test_trusted_plan_approval_preflight", "tests.test_trusted_plan_dispatch", "tests.test_durable_approval", "tests.test_execution_controller"},
            "tests/test_trusted_plan_profile_binding.py": {"tests.test_trusted_plan_profile_binding"},
            "portable/provider_operation_lifecycle.py": {"tests.test_provider_operation_lifecycle", "tests.test_side_effect_ledger"},
            "portable/subprocess_provider.py": {"tests.test_subprocess_provider", "tests.test_bounded_subprocess_fault_injection"},
            "tests/test_subprocess_provider.py": {"tests.test_subprocess_provider"},
            "portable/ci_repair_watchdog.py": {"tests.test_ci_repair_watchdog", "tests.test_engineering_recovery"},
            "portable/continuous_execution.py": {"tests.test_continuous_execution", "tests.test_ci_repair_watchdog", "tests.test_engineering_recovery"},
            "portable/execution_controller.py": {"tests.test_execution_controller", "tests.test_execution_controller_restart", "tests.test_execution_controller_promotion_rollback_contract", "tests.test_provider_operation_lifecycle", "tests.test_durable_approval"},
            "tests/test_consequential_run_once_recovery.py": {"tests.test_consequential_run_once_recovery", "tests.test_execution_controller"},
            "tests/test_consequential_outer_receipt_crash.py": {"tests.test_consequential_outer_receipt_crash", "tests.test_consequential_run_once_recovery", "tests.test_execution_controller"},
            "portable/agency_state_graph.py": {"tests.test_agency_state_graph", "tests.test_state_graph_hardening"},
            "portable/graph_workspace_adoption.py": {"tests.test_graph_workspace_adoption", "tests.test_graph_worker_lifecycle"},
            "portable/independent_graph_verification.py": {"tests.test_independent_graph_verification", "tests.test_graph_worker_lifecycle"},
            "portable/graph_worker_lifecycle.py": {"tests.test_graph_worker_lifecycle", "tests.test_graph_workspace_adoption", "tests.test_independent_graph_verification"},
            "tests/test_graph_workspace_adoption.py": {"tests.test_graph_workspace_adoption"},
            "tests/test_independent_graph_verification.py": {"tests.test_independent_graph_verification"},
            "tests/test_graph_worker_lifecycle.py": {"tests.test_graph_worker_lifecycle"},
            "tests/test_agency_state_graph.py": {"tests.test_agency_state_graph"},
            "portable/engineering_recovery.py": {"tests.test_engineering_recovery", "tests.test_engineering_recovery_fault_matrix"},
            "portable/engineering_plan_recovery.py": {"tests.test_engineering_plan_recovery"},
            "tests/test_engineering_plan_recovery.py": {"tests.test_engineering_plan_recovery"},
            "tests/test_durable_approval.py": {"tests.test_durable_approval", "tests.test_side_effect_ledger_crash_fault_injection"},
            "portable/progress_journal.py": {"tests.test_progress_journal", "tests.test_progress_journal_integration", "tests.test_remote_mcp_service"},
            "portable/adaptive_trigger.py": {"tests.test_adaptive_trigger", "tests.test_remote_mcp_service"},
            "portable/remote_mcp.py": {"tests.test_remote_mcp_service"},
            "portable/local_host.py": {"tests.test_local_mcp_host", "tests.test_remote_mcp_service", "tests.test_control_center_api"},
            "portable/mcp_stdio_proxy.py": {"tests.test_local_mcp_host", "tests.test_remote_mcp_service"},
            "tests/test_local_mcp_host.py": {"tests.test_local_mcp_host"},
            "portable/remote_mcp_server.py": {"tests.test_remote_mcp_service"},
            "portable/trigger_runtime.py": {"tests.test_remote_mcp_service"},
            "tests/test_remote_mcp_service.py": {"tests.test_remote_mcp_service"},
            "tests/test_remote_mcp_network_acceptance.py": {
                "tests.test_remote_mcp_network_acceptance", "tests.test_remote_mcp_service",
            },
            "portable/canonical_evidence_ledger.py": {"tests.test_canonical_evidence_ledger", "tests.test_provider_operation_lifecycle"},
            "portable/agency_evolution_gates.py": {"tests.test_agency_evolution_gates", "tests.test_promotion_evidence_chain", "tests.test_evidence_freshness"},
            "tests/test_agency_evolution_gates.py": {"tests.test_agency_evolution_gates"},
            "portable/vibe_coding_adapters.py": {"tests.test_vibe_coding_adapters", "tests.test_provider_operation_lifecycle", "tests.test_side_effect_ledger"},
            "portable/vibe_coding_host.py": {"tests.test_vibe_coding_host", "tests.test_vibe_coding_adapters"},
            "tests/test_vibe_coding_host.py": {"tests.test_vibe_coding_host"},
            "tests/test_mcp_tool_schema_preflight.py": {"tests.test_mcp_tool_schema_preflight"},
            "tests/test_vibe_coding_adapters.py": {"tests.test_vibe_coding_adapters"},
            "portable/engineering_evidence_capture.py": {"tests.test_engineering_evidence_capture", "tests.test_execution_controller_evidence_capture"},
            "portable/agency_observability.py": {"tests.test_agency_observability"},
            "tests/test_agency_observability.py": {"tests.test_agency_observability"},
            "portable/engineering_dashboard.py": {"tests.test_engineering_dashboard"},
            "tests/test_engineering_dashboard.py": {"tests.test_engineering_dashboard"},
            "portable/dashboard_server.py": {"tests.test_control_center_api"},
            "tests/test_control_center_api.py": {"tests.test_control_center_api"},
            "portable/durable_routines.py": {"tests.test_durable_routines", "tests.test_continuous_execution"},
            "tests/test_durable_routines.py": {"tests.test_durable_routines"},
            "tests/test_engineering_evidence_capture.py": {"tests.test_engineering_evidence_capture"},
            "tests/test_execution_controller_evidence_capture.py": {"tests.test_execution_controller_evidence_capture"},
            "auren_cli.py": {"tests.test_continuous_execution_cli", "tests.test_continuous_execution"},
            "portable/authority/policy.py": {"tests.test_security_gate"},
            "portable/rollback_controller.py": {"tests.test_state_root_rollback_rehearsal", "tests.test_execution_controller_promotion_rollback_contract", "tests.test_execution_controls"},
            ".ai-harness/security_gate.py": {"tests.test_security_gate"},
            ".ai-harness/runtime/rollback_controller.py": {"tests.test_execution_controls", "tests.test_state_root_rollback_rehearsal"},
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(impact.hardening_required)
                self.assertTrue(required.issubset(set(impact.required_suites)))
        hardening_workflow = Path(".github/workflows/production-hardening.yml").read_text(encoding="utf-8")
        for path in expected:
            with self.subTest(hardening_suite_path=path):
                impact = classify_path(path)
                for suite in impact.required_suites:
                    pytest_path = suite.replace(".", "/") + ".py"
                    self.assertTrue(
                        suite in hardening_workflow or pytest_path in hardening_workflow,
                        f"{path} requires {suite}, but hardening does not run it",
                    )

    def test_workspace_dashboard_projection_has_focused_runtime_coverage(self):
        adapter = classify_path("portable/muxin_session_adapter.py")
        tests = classify_path("tests/test_dashboard_sessions.py")
        self.assertIsNotNone(adapter)
        self.assertIsNotNone(tests)
        self.assertFalse(adapter.hardening_required)
        self.assertFalse(tests.hardening_required)
        self.assertIn("tests.test_dashboard_sessions", adapter.required_suites)
        self.assertIn("tests.test_control_center_api", adapter.required_suites)
        self.assertEqual(("tests.test_dashboard_sessions",), tests.required_suites)

    def test_lifecycle_projection_has_focused_runtime_coverage(self):
        expected = {
            "portable/lifecycle_projection.py": {
                "tests.test_lifecycle_projection", "tests.test_dashboard_sessions",
                "tests.test_remote_mcp_service",
            },
            "tests/test_lifecycle_projection.py": {"tests.test_lifecycle_projection"},
        }
        workflow = Path(".github/workflows/runtime-resilience.yml").read_text(encoding="utf-8")
        runner = Path("scripts/run_runtime_resilience_shard.py").read_text(encoding="utf-8")
        self.assertIn("scripts/run_runtime_resilience_shard.py", workflow)
        for path, suites in expected.items():
            impact = classify_path(path)
            self.assertIsNotNone(impact)
            self.assertFalse(impact.hardening_required)
            self.assertTrue(suites.issubset(set(impact.required_suites)))
            for suite in suites:
                runner_token = (
                    "tests/test_lifecycle_projection.py"
                    if suite == "tests.test_lifecycle_projection"
                    else suite
                )
                self.assertIn(runner_token, runner)

    def test_runtime_resilience_filter_covers_recovery_sensitive_paths(self):
        workflow = Path(".github/workflows/runtime-resilience.yml").read_text(encoding="utf-8")
        match = re.search(r"patterns = (\[.*?\])", workflow, re.DOTALL)
        self.assertIsNotNone(match, "runtime resilience workflow must expose its changed-path policy")
        patterns = ast.literal_eval(match.group(1))
        required_paths = (
            ".github/actions/python-test-setup/action.yml",
            "scripts/run_runtime_resilience_shard.py",
            "portable/sdk.py",
            "tests/test_auren_sdk.py",
            "portable/provider_operation_lifecycle.py",
            "tests/test_provider_operation_lifecycle.py",
            "portable/action_governance.py",
            "portable/execution_boundary.py",
            "tests/test_execution_boundary.py",
            "portable/governed_sandbox_execution.py",
            "tests/test_governed_sandbox_execution.py",
            "portable/ai_coding_agency_bridge.py",
            "tests/test_ai_coding_agency_bridge.py",
            "portable/agency_team_orchestrator.py",
            "tests/test_agency_team_orchestrator.py",
            "scripts/impact_policy.py",
            "tests/test_impact_policy.py",
            "portable/subprocess_provider.py",
            "tests/test_subprocess_provider.py",
            "portable/side_effect_ledger.py",
            "tests/test_side_effect_ledger.py",
            "portable/ci_repair_watchdog.py",
            "tests/test_ci_repair_watchdog.py",
            "portable/engineering_recovery.py",
            "tests/test_engineering_recovery.py",
            "tests/test_engineering_recovery_fault_matrix.py",
            "portable/agent_org_runtime.py",
            "tests/test_agent_org_runtime.py",
            "portable/organization_messaging.py",
            "tests/portable/test_organization_messaging.py",
            "portable/agent_execution_guard.py",
            "tests/test_agent_execution_guard.py",
            "portable/sdk.py",
            "tests/test_auren_sdk.py",
            "portable/guarded_filesystem.py",
            "tests/test_guarded_filesystem.py",
            "portable/execution_controller.py",
            "tests/test_execution_controller_restart.py",
            "tests/test_consequential_outer_receipt_crash.py",
            "portable/durable_approval.py",
            "tests/test_durable_approval.py",
            "portable/vibe_coding_adapters.py",
            "tests/test_vibe_coding_adapters.py",
            "portable/vibe_coding_host.py",
            "tests/test_vibe_coding_host.py",
            "portable/canonical_evidence_ledger.py",
            "tests/test_canonical_evidence_ledger.py",
            "portable/agency_evolution_gates.py",
            "tests/test_agency_evolution_gates.py",
            "portable/dashboard_server.py",
            "tests/test_control_center_api.py",
            "portable/muxin_session_adapter.py",
            "tests/test_dashboard_sessions.py",
            "portable/lifecycle_projection.py",
            "tests/test_lifecycle_projection.py",
            "portable/adaptive_trigger.py",
            "portable/remote_mcp.py",
            "portable/remote_mcp_server.py",
            "auren_cli.py",
            "tests/test_auren_cli_unified_experience.py",
            "tests/test_auren_runtime_progress_cli.py",
            "portable/auren_runtime.py",
            "portable/onboarding.py",
            "tests/test_local_first_onboarding.py",
            "portable/mcp_local_client.py",
            "tests/test_mcp_local_client.py",
            "portable/local_host.py",
            "portable/mcp_stdio_proxy.py",
            "tests/test_local_mcp_host.py",
            "portable/trigger_runtime.py",
            "tests/test_remote_mcp_service.py",
            "tests/test_remote_mcp_network_acceptance.py",
            "portable/durable_routines.py",
            "tests/test_durable_routines.py",
        )
        for path in required_paths:
            with self.subTest(path=path):
                self.assertTrue(
                    any(fnmatchcase(path, pattern) for pattern in patterns),
                    f"{path} must trigger Runtime Resilience Matrix",
                )


    def test_guarded_filesystem_and_network_boundaries_require_focused_gates(self):
        filesystem = classify_path("portable/guarded_filesystem.py")
        self.assertTrue(filesystem.hardening_required)
        self.assertIn("tests.test_guarded_filesystem", filesystem.required_suites)
        self.assertIn("tests.test_agent_execution_guard", filesystem.required_suites)
        network = classify_path("portable/guarded_network.py")
        self.assertTrue(network.hardening_required)
        self.assertIn("tests.test_guarded_network", network.required_suites)
        docker_isolation = classify_path("portable/docker_isolated_evaluator.py")
        self.assertTrue(docker_isolation.hardening_required)
        self.assertIn("tests.test_docker_isolated_evaluator", docker_isolation.required_suites)
        isolation_probe = classify_path("scripts/verify_docker_isolation.py")
        self.assertTrue(isolation_probe.hardening_required)
        self.assertIn("tests.test_docker_isolated_evaluator", isolation_probe.required_suites)
        agency_sync = classify_path("scripts/sync_agency_agents.py")
        self.assertTrue(agency_sync.hardening_required)
        self.assertIn("tests.test_guarded_network", agency_sync.required_suites)
        updater = classify_path("portable/auren_runtime.py")
        self.assertTrue(updater.hardening_required)
        self.assertIn("tests.test_guarded_network", updater.required_suites)
        for path in ("tests/test_guarded_filesystem.py", "tests/test_guarded_network.py"):
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertTrue(impact.hardening_required)

    def test_github_actions_require_explicit_impact_classification(self):
        impact = classify_path(".github/actions/python-test-setup/action.yml")
        self.assertIsNotNone(impact)
        self.assertTrue(impact.hardening_required)
        self.assertEqual(("tests.test_impact_policy",), impact.required_suites)
        hardening_workflow = Path(".github/workflows/production-hardening.yml").read_text(encoding="utf-8")
        self.assertIn("tests.test_impact_policy", hardening_workflow)

    def test_unclassified_sensitive_path_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "no impact classification"):
            classify_path("portable/new_recovery_queue.py")
        with self.assertRaisesRegex(ValueError, "no impact classification"):
            classify_path("state/new_recovery_gate.json")
        for path in (
            "portable/new_sealed_oracle.py",
            "portable/new_attestation_registry.py",
            "portable/new_independent_evaluation.py",
            "tests/test_new_sealed_corpus.py",
            "portable/new_execution_boundary.py",
            "tests/test_new_ai_coding_agency_bridge.py",
            "portable/new_agency_team_orchestrator.py",
        ):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "no impact classification"):
                classify_path(path)

    def test_requirement_conflict_guard_has_a_focused_classification(self):
        impact = classify_path("portable/engineering_design_guard.py")
        self.assertIsNotNone(impact)
        self.assertIn("tests.test_engineering_conflict_decisions", impact.required_suites)
        self.assertIn("tests.test_engineering_design_guard", impact.required_suites)
        self.assertFalse(impact.hardening_required)
        self.assertIn(
            "tests.test_engineering_conflict_decisions",
            classify_path("tests/test_engineering_conflict_decisions.py").required_suites,
        )

    def test_pr_integration_guard_requires_its_focused_suite_without_runtime_hardening(self):
        for path in ("scripts/pr_integration_guard.py", "tests/test_pr_integration_guard.py"):
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertIn("tests.test_pr_integration_guard", impact.required_suites)
                self.assertFalse(impact.hardening_required)

    def test_documentation_only_change_does_not_trigger_expensive_hardening(self):
        result = classify_changes(["docs/PROVIDER_OPERATION_LIFECYCLE.md", "README.md"])
        self.assertFalse(result["hardening_required"])
        self.assertEqual([], result["required_suites"])
        self.assertIsNone(classify_path("docs/PROVIDER_OPERATION_LIFECYCLE.md"))
        cli = classify_path("auren_cli.py")
        self.assertIsNotNone(cli)
        self.assertTrue(cli.hardening_required)
        self.assertIn("tests.test_continuous_execution_cli", cli.required_suites)

    def test_sensitive_change_requires_hardening_and_named_suites(self):
        result = classify_changes(["portable/provider_operation_lifecycle.py"])
        self.assertTrue(result["hardening_required"])
        self.assertIn("tests.test_provider_operation_lifecycle", result["required_suites"])
        self.assertIn("tests.test_side_effect_ledger", result["required_suites"])

    def test_sandboxed_repository_command_boundary_has_focused_impact_coverage(self):
        expected = {
            "portable/sandboxed_repository.py": {
                "tests.test_sandboxed_repository", "tests.test_canonical_execution_plan",
            },
            "tests/test_sandboxed_repository.py": {"tests.test_sandboxed_repository"},
        }
        for path, required in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(impact.hardening_required)
                self.assertTrue(required.issubset(set(impact.required_suites)))

    def test_final_status_distinguishes_all_four_outcomes(self):
        result = final_status(
            required=["core", "hardening"],
            passed=["core"], failed=["hardening"], skipped=["optional", "extra"],
            not_required=["optional"],
        )
        self.assertEqual("passed", result["core"])
        self.assertEqual("failed", result["hardening"])
        self.assertEqual("skipped-not-required", result["optional"])
        self.assertEqual("skipped-not-required", result["extra"])
        self.assertEqual("skipped-but-required", final_status(
            required=["hardening"], passed=[], failed=[], skipped=["hardening"]
        )["hardening"])

    def test_required_suite_without_result_fails_closed(self):
        self.assertEqual("failed", final_status(
            required=["hardening"], passed=[], failed=[], skipped=[]
        )["hardening"])


    def test_rubric_operator_benchmark_and_export_paths_have_focused_coverage(self):
        expected = {
            "portable/evaluation_rubric.py": "tests.test_evaluation_rubric",
            "dashboard/assets/control-center-live.js": "tests.test_control_center_api",
            "portable/project_export.py": "tests.test_project_export",
            "benchmarks/paired_engineering_benchmark.py": "tests.test_paired_engineering_benchmark",
            "scripts/report_paired_engineering_benchmark.py": "tests.test_paired_benchmark_report_cli",
        }
        for path, suite in expected.items():
            with self.subTest(path=path):
                impact = classify_path(path)
                self.assertIsNotNone(impact)
                self.assertTrue(impact.hardening_required)
                self.assertIn(suite, impact.required_suites)

if __name__ == "__main__":
    unittest.main()
