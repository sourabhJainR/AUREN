"""Testable impact policy for recovery and security-sensitive source changes.

This policy is intentionally narrow: ordinary documentation changes do not trigger
expensive hardening. New/changed sensitive paths without a classification fail closed.
"""
from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import PurePosixPath


@dataclass(frozen=True)
class Impact:
    required_suites: tuple[str, ...]
    hardening_required: bool


# Order is stable for deterministic evidence. Every sensitive source path has
# a mandatory focused suite; recovery changes also require production hardening.
_RULES: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    ("portable/trusted_plan_dispatch.py", ("tests.test_trusted_plan_dispatch", "tests.test_trusted_plan_profile_binding", "tests.test_engineering_plan_dispatch", "tests.test_durable_approval", "tests.test_execution_controller_cancellation"), True),
    ("tests/test_trusted_plan_dispatch.py", ("tests.test_trusted_plan_dispatch",), True),
    ("tests/test_trusted_plan_profile_binding.py", ("tests.test_trusted_plan_profile_binding",), True),
    ("tests/test_trusted_plan_approval_preflight.py", ("tests.test_trusted_plan_approval_preflight", "tests.test_trusted_plan_dispatch", "tests.test_durable_approval", "tests.test_execution_controller"), True),
    ("portable/adaptive_runtime.py", ("tests.test_trusted_plan_dispatch", "tests.test_adaptive_runtime_recovery_integration", "tests.test_execution_controller_cancellation", "tests.test_remote_mcp_service"), True),
    ("tests/test_adaptive_runtime_recovery_integration.py", ("tests.test_adaptive_runtime_recovery_integration",), True),
    ("portable/context_graph.py", ("tests.test_context_graph",), True),
    ("portable/goal_manager.py", ("tests.test_goal_manager",), True),
    ("portable/hypothesis_engine.py", ("tests.test_hypothesis_engine",), True),
    ("portable/self_model.py", ("tests.test_self_model",), True),
    ("portable/reasoning_ledger.py", ("tests.test_reasoning_ledger",), True),
    ("portable/world_model.py", ("tests.test_world_model",), True),
    ("portable/skill_graph.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/generalization.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/causal_learning.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/regression_corpus.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/adaptive_learning.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/active_information.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/continual_learning.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/transfer_validation.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/autonomous_curriculum.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/capability_acquisition.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/episode_skill_evolution.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/adaptive_tuning.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/cognitive_learning.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/learning_transfer.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/skill_optimization.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/persistent_remediation_backlog.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/engineering_evolution.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/continuous_engineering_runtime.py", ("tests.test_memory_connection_lifecycle",), True),
    ("portable/continuous_engineering_decision_fabric.py", ("tests.test_memory_connection_lifecycle",), True),
    ("tests/test_memory_connection_lifecycle.py", ("tests.test_memory_connection_lifecycle",), True),
    ("tests/test_identity_compat.py", ("tests.test_identity_compat", "tests.test_chat_capability"), True),
    ("portable/adaptive_trigger.py", ("tests.test_adaptive_trigger", "tests.test_remote_mcp_service"), True),
    ("portable/remote_mcp.py", ("tests.test_remote_mcp_service",), True),
    ("portable/local_host.py", ("tests.test_local_mcp_host", "tests.test_remote_mcp_service", "tests.test_control_center_api"), True),
    ("portable/mcp_stdio_proxy.py", ("tests.test_local_mcp_host", "tests.test_remote_mcp_service"), True),
    ("portable/mcp_local_client.py", ("tests.test_mcp_local_client", "tests.test_remote_mcp_service", "tests.test_local_mcp_host"), True),
    ("tests/test_mcp_local_client.py", ("tests.test_mcp_local_client",), True),
    ("scripts/accept_chatgpt_desktop_mcp.py", ("tests.test_chatgpt_desktop_acceptance", "tests.test_mcp_local_client", "tests.test_local_mcp_host"), True),
    ("tests/test_chatgpt_desktop_acceptance.py", ("tests.test_chatgpt_desktop_acceptance",), True),
    ("tests/test_local_mcp_host.py", ("tests.test_local_mcp_host",), True),
    ("tests/test_mcp_host_acceptance_contract.py", ("tests.test_mcp_host_acceptance_contract",), True),
    ("portable/chat_capability.py", ("tests.test_chat_capability", "tests.test_chat_capability_mcp"), True),
    ("tests/test_chat_capability.py", ("tests.test_chat_capability",), True),
    ("portable/remote_mcp_server.py", ("tests.test_remote_mcp_service",), True),
    ("scripts/remote_mcp_acceptance.py", ("tests.test_remote_mcp_acceptance", "tests.test_remote_mcp_service", "tests.test_guarded_network"), True),
    ("tests/test_remote_mcp_acceptance.py", ("tests.test_remote_mcp_acceptance",), True),
    ("portable/remote_model_providers.py", ("tests.test_remote_model_providers", "tests.test_hybrid_model_router", "tests.test_guarded_network"), True),
    ("portable/hybrid_model_router.py", ("tests.test_hybrid_model_router", "tests.test_remote_model_providers", "tests.test_execution_controller_guard_policy"), True),
    ("tests/test_remote_model_providers.py", ("tests.test_remote_model_providers",), True),
    ("tests/test_hybrid_model_router.py", ("tests.test_hybrid_model_router",), True),
    ("tests/test_provider_conformance.py", ("tests.test_provider_conformance",), False),
    ("portable/trigger_runtime.py", ("tests.test_remote_mcp_service",), True),
    ("portable/agent_capabilities.py", ("tests.test_adaptive_trigger", "tests.test_trigger_runtime", "tests.test_adaptive_runtime_recovery_integration"), True),
    ("portable/automation_scheduler.py", ("tests.test_adaptive_trigger", "tests.test_trigger_runtime", "tests.test_durable_routines", "tests.test_adaptive_runtime_recovery_integration"), True),
    ("portable/recovery_decision_journal.py", ("tests.test_recovery_decision_journal", "tests.test_engineering_recovery", "tests.test_adaptive_runtime_recovery_integration"), True),
    ("tests/test_remote_mcp_service.py", ("tests.test_remote_mcp_service",), True),
    ("tests/test_remote_mcp_network_acceptance.py", ("tests.test_remote_mcp_network_acceptance", "tests.test_remote_mcp_service"), True),
    ("tests/test_provider_conformance.py", ("tests.test_provider_conformance",), True),
    ("portable/engineering_design_guard.py", ("tests.test_engineering_design_guard", "tests.test_engineering_conflict_decisions", "tests.test_trusted_conflict_scope_composition"), False),
    ("tests/test_engineering_conflict_decisions.py", ("tests.test_engineering_conflict_decisions",), False),
    ("portable/engineering_plan_dispatch.py", ("tests.test_engineering_plan_dispatch", "tests.test_trusted_plan_dispatch", "tests.test_engineering_plan_recovery"), True),
    ("portable/sdk.py", ("tests.test_auren_sdk", "tests.test_trusted_plan_dispatch", "tests.test_agent_execution_guard", "tests.test_execution_controller_guard_policy"), True),
    ("tests/test_auren_sdk.py", ("tests.test_auren_sdk",), True),
    ("portable/agent_org_runtime.py", ("tests.test_agent_org_runtime", "tests.test_agent_execution_guard", "tests.test_agent_profiles", "tests.test_trusted_plan_profile_binding", "tests.test_execution_controller_guard_policy"), True),
    ("portable/agent_profiles.py", ("tests.test_agent_profiles", "tests.test_agent_org_runtime", "tests.test_agent_execution_guard"), True),
    ("portable/agent_memory.py", ("tests.test_agent_memory", "tests.test_agent_profiles"), True),
    ("tests/test_agent_memory.py", ("tests.test_agent_memory",), True),
    ("tests/test_agent_profiles.py", ("tests.test_agent_profiles",), True),
    ("tests/test_agent_org_runtime.py", ("tests.test_agent_org_runtime",), True),
    ("portable/agent_execution_guard.py", ("tests.test_agent_execution_guard", "tests.test_agent_org_runtime", "tests.test_agent_profiles", "tests.test_trusted_plan_profile_binding", "tests.test_execution_controller_guard_policy"), True),
    ("portable/organization_messaging.py", ("tests.portable.test_organization_messaging",), True),
    ("tests/portable/test_organization_messaging.py", ("tests.portable.test_organization_messaging",), True),
    ("tests/test_agent_execution_guard.py", ("tests.test_agent_execution_guard",), True),
    ("portable/agency_observability_ops.py", ("tests.test_agency_observability_ops", "tests.test_agency_observability"), True),
    ("portable/guarded_filesystem.py", ("tests.test_guarded_filesystem", "tests.test_agent_execution_guard", "tests.test_vibe_coding_host", "tests.test_execution_boundary"), True),
    ("portable/guarded_network.py", ("tests.test_guarded_network", "tests.test_execution_boundary", "tests.test_organization_guard"), True),
    ("portable/docker_isolated_evaluator.py", ("tests.test_docker_isolated_evaluator", "tests.test_execution_boundary"), True),
    ("scripts/verify_docker_isolation.py", ("tests.test_docker_isolated_evaluator", "tests.test_execution_boundary"), True),
    ("portable/auren_runtime.py", ("tests.test_execution_boundary", "tests.test_guarded_network", "tests.test_auren_runtime_progress_cli"), True),
    ("tests/test_guarded_filesystem.py", ("tests.test_guarded_filesystem",), True),
    ("tests/test_guarded_network.py", ("tests.test_guarded_network",), True),
    ("scripts/pr_integration_guard.py", ("tests.test_pr_integration_guard",), False),
    ("scripts/sync_agency_agents.py", ("tests.test_guarded_network",), True),
    ("tests/test_pr_integration_guard.py", ("tests.test_pr_integration_guard",), False),
    ("tests/test_agency_observability_ops.py", ("tests.test_agency_observability_ops",), True),
    ("portable/agency_release_lifecycle.py", ("tests.test_agency_release_lifecycle", "tests.test_agency_observability"), True),
    ("tests/test_agency_release_lifecycle.py", ("tests.test_agency_release_lifecycle",), True),
    ("tests/test_release_rollback_observability.py", ("tests.test_release_rollback_observability", "tests.test_agency_release_lifecycle"), True),
    ("portable/agency_runtime.py", ("tests.test_agency_runtime", "tests.test_agency_runtime_release_integration", "tests.test_agency_release_lifecycle"), True),
    ("tests/test_agency_runtime.py", ("tests.test_agency_runtime",), True),
    ("tests/test_agency_runtime_release_integration.py", ("tests.test_agency_runtime_release_integration", "tests.test_agency_release_lifecycle"), True),
    ("portable/experiment_learning_cycle.py", ("tests.test_experiment_learning_cycle", "tests.test_agency_observability"), True),
    ("tests/test_experiment_learning_cycle.py", ("tests.test_experiment_learning_cycle",), True),
    ("portable/agency_observability.py", ("tests.test_agency_observability",), True),
    ("portable/persistent_experiment_learning.py", ("tests.test_persistent_experiment_learning", "tests.test_persistent_learning_observability"), True),
    ("tests/test_persistent_experiment_learning.py", ("tests.test_persistent_experiment_learning",), True),
    ("tests/test_persistent_learning_observability.py", ("tests.test_persistent_learning_observability", "tests.test_persistent_experiment_learning"), True),
    ("tests/test_agency_observability.py", ("tests.test_agency_observability",), True),
    ("portable/engineering_dashboard.py", ("tests.test_engineering_dashboard",), True),
    ("tests/test_engineering_dashboard.py", ("tests.test_engineering_dashboard",), True),
    ("portable/muxin_session_adapter.py", ("tests.test_dashboard_sessions", "tests.test_control_center_api"), False),
    ("tests/test_dashboard_sessions.py", ("tests.test_dashboard_sessions",), False),
    ("portable/lifecycle_projection.py", ("tests.test_lifecycle_projection", "tests.test_dashboard_sessions", "tests.test_remote_mcp_service"), False),
    ("tests/test_lifecycle_projection.py", ("tests.test_lifecycle_projection",), False),
    ("portable/dashboard_server.py", ("tests.test_control_center_api",), True),
    ("portable/onboarding.py", ("tests.test_local_first_onboarding", "tests.test_local_mcp_host"), True),
    ("portable/local_composition.py", ("tests.test_local_composition", "tests.test_local_vibe_owner_approval", "tests.test_local_mcp_host"), True),
    ("tests/test_local_composition.py", ("tests.test_local_composition",), True),
    ("tests/test_local_first_onboarding.py", ("tests.test_local_first_onboarding",), True),
    ("tests/test_auren_cli_unified_experience.py", ("tests.test_auren_cli_unified_experience",), True),
    ("tests/test_auren_runtime_progress_cli.py", ("tests.test_auren_runtime_progress_cli",), True),
    ("tests/test_control_center_api.py", ("tests.test_control_center_api",), True),
    ("portable/durable_routines.py", ("tests.test_durable_routines", "tests.test_continuous_execution"), True),
    ("tests/test_durable_routines.py", ("tests.test_durable_routines",), True),
    (".ai-harness/runtime/token_optimizer.py", ("tests.test_token_optimizer", "tests.test_context_broker", "tests.test_context_evidence_lifecycle"), True),
    ("tests/test_token_optimizer.py", ("tests.test_token_optimizer",), True),
    (".ai-harness/runtime/*evaluator*.py", ("tests.test_canary_evaluator", "tests.test_production_evaluator_trust"), True),
    ("portable/external_evaluation_campaign.py", ("tests.test_external_evaluation_campaign", "tests.test_external_evaluator_gateway", "tests.test_sealed_arena_boundary"), True),
    ("portable/independent_evaluation_attestation.py", ("tests.test_independent_evaluation_attestation", "tests.test_sealed_arena_boundary", "tests.test_sealed_arena_signature"), True),
    ("portable/attestation_freshness.py", ("tests.test_attestation_freshness", "tests.test_postgres_attestation_replay_registry"), True),
    ("portable/postgres_attestation_replay_registry.py", ("tests.test_postgres_attestation_replay_registry", "tests.test_attestation_freshness"), True),
    ("tests/test_attestation_freshness.py", ("tests.test_attestation_freshness", "tests.test_postgres_attestation_replay_registry"), True),
    ("tests/test_postgres_attestation_replay_registry.py", ("tests.test_postgres_attestation_replay_registry", "tests.test_attestation_freshness"), True),
    ("tests/test_canary_evaluator.py", ("tests.test_canary_evaluator",), True),
    ("tests/test_production_evaluator_trust.py", ("tests.test_production_evaluator_trust",), True),
    ("tests/test_external_evaluation_campaign.py", ("tests.test_external_evaluation_campaign",), True),
    ("tests/test_independent_evaluation_attestation.py", ("tests.test_independent_evaluation_attestation",), True),
    ("portable/*arena*.py", ("tests.test_arena_acceptance", "tests.test_arena_campaign_packet", "tests.test_arena_run_receipt", "tests.test_arena_trust", "tests.test_container_sandboxed_arena", "tests.test_container_sandboxed_arena_integration", "tests.test_external_evaluator_gateway", "tests.test_external_evaluator_gateway_budget", "tests.test_generalization_arena", "tests.test_independent_arena", "tests.test_isolated_arena_runner", "tests.test_sealed_arena_boundary", "tests.test_sealed_arena_custody", "tests.test_sealed_arena_exchange", "tests.test_sealed_arena_policy", "tests.test_sealed_arena_replay_concurrency", "tests.test_sealed_arena_signature", "tests.test_sealed_corpus_provenance", "tests.test_sealed_cross_domain_arena"), True),
    ("portable/*evaluator*.py", ("tests.test_external_evaluator_gateway", "tests.test_external_evaluator_gateway_budget", "tests.test_sealed_arena_boundary", "tests.test_sealed_arena_signature", "tests.test_sealed_arena_custody"), True),
    ("portable/sandboxed_repository.py", ("tests.test_sandboxed_repository", "tests.test_canonical_execution_plan"), True),
    ("tests/test_sandboxed_repository.py", ("tests.test_sandboxed_repository",), True),
    ("portable/*sandbox*.py", ("tests.test_container_sandboxed_arena", "tests.test_container_sandboxed_arena_integration", "tests.test_isolated_arena_runner"), True),
    ("portable/sealed_*.py", ("tests.test_sealed_arena_boundary", "tests.test_sealed_arena_custody", "tests.test_sealed_arena_exchange", "tests.test_sealed_arena_policy", "tests.test_sealed_arena_replay_concurrency", "tests.test_sealed_arena_signature", "tests.test_sealed_corpus_provenance", "tests.test_sealed_cross_domain_arena"), True),
    ("tests/test_*arena*.py", ("tests.test_arena_acceptance", "tests.test_arena_campaign_packet", "tests.test_arena_run_receipt", "tests.test_arena_trust", "tests.test_container_sandboxed_arena", "tests.test_container_sandboxed_arena_integration", "tests.test_external_evaluator_gateway", "tests.test_external_evaluator_gateway_budget", "tests.test_generalization_arena", "tests.test_independent_arena", "tests.test_isolated_arena_runner", "tests.test_sealed_arena_boundary", "tests.test_sealed_arena_custody", "tests.test_sealed_arena_exchange", "tests.test_sealed_arena_policy", "tests.test_sealed_arena_replay_concurrency", "tests.test_sealed_arena_signature", "tests.test_sealed_corpus_provenance", "tests.test_sealed_cross_domain_arena"), True),
    ("tests/test_*evaluator*.py", ("tests.test_external_evaluator_gateway", "tests.test_external_evaluator_gateway_budget", "tests.test_sealed_arena_boundary", "tests.test_sealed_arena_signature", "tests.test_sealed_arena_custody"), True),
    ("tests/test_sealed_corpus*.py", ("tests.test_sealed_corpus_provenance", "tests.test_sealed_arena_boundary", "tests.test_sealed_arena_custody"), True),
    ("portable/side_effect_ledger.py", ("tests.test_side_effect_ledger", "tests.test_provider_operation_lifecycle"), True),
    ("portable/durable_approval.py", ("tests.test_durable_approval", "tests.test_trusted_plan_dispatch", "tests.test_side_effect_ledger", "tests.test_execution_controller", "tests.test_execution_boundary"), True),
    ("portable/provider_operation_lifecycle.py", ("tests.test_provider_operation_lifecycle", "tests.test_side_effect_ledger"), True),
    ("portable/ci_repair_watchdog.py", ("tests.test_ci_repair_watchdog", "tests.test_engineering_recovery"), True),
    ("portable/governed_sandbox_execution.py", ("tests.test_governed_sandbox_execution", "tests.test_execution_boundary", "tests.test_durable_approval", "tests.test_side_effect_ledger"), True),
    ("tests/test_governed_sandbox_execution.py", ("tests.test_governed_sandbox_execution", "tests.test_execution_boundary", "tests.test_side_effect_ledger"), True),
    ("portable/ai_coding_agency_bridge.py", ("tests.test_ai_coding_agency_bridge", "tests.test_execution_boundary", "tests.test_durable_approval"), True),
    ("tests/test_ai_coding_agency_bridge.py", ("tests.test_ai_coding_agency_bridge", "tests.test_execution_boundary"), True),
    ("portable/agency_team_orchestrator.py", ("tests.test_agency_team_orchestrator", "tests.test_execution_boundary", "tests.test_durable_approval"), True),
    ("tests/test_agency_team_orchestrator.py", ("tests.test_agency_team_orchestrator", "tests.test_execution_boundary"), True),
    ("tests/test_execution_boundary.py", ("tests.test_execution_boundary", "tests.test_durable_approval", "tests.test_side_effect_ledger"), True),
    ("portable/action_governance.py", ("tests.test_durable_approval", "tests.test_execution_boundary", "tests.test_github_write_boundary"), True),
    ("portable/github_write_boundary.py", ("tests.test_github_write_boundary", "tests.test_vibe_coding_host", "tests.test_execution_boundary"), True),
    ("portable/repository_execution_preflight.py", ("tests.test_repository_execution_preflight", "tests.test_github_write_boundary"), True),
    ("portable/canonical_execution_plan.py", ("tests.test_canonical_execution_plan", "tests.test_github_write_boundary", "tests.test_execution_controller"), True),
    ("tests/test_github_write_boundary.py", ("tests.test_github_write_boundary",), True),
    ("tests/portable/test_action_governance.py", ("tests.test_durable_approval", "tests.test_execution_boundary"), True),
    ("portable/execution_boundary.py", ("tests.test_execution_boundary", "tests.test_durable_approval"), True),
    ("portable/continuous_execution.py", ("tests.test_continuous_execution", "tests.test_ci_repair_watchdog", "tests.test_engineering_recovery"), True),
    ("tests/test_continuous_execution.py", ("tests.test_continuous_execution",), True),
    ("tests/test_ci_repair_watchdog.py", ("tests.test_ci_repair_watchdog",), True),
    ("portable/organization_guard.py", ("tests.test_organization_guard", "tests.test_execution_controller_guard_policy"), True),
    ("portable/guard_policy_management.py", ("tests.test_guard_policy_management", "tests.test_organization_guard", "tests.test_execution_controller_guard_policy", "tests.test_execution_boundary", "tests.test_provider_operation_lifecycle"), True),
    ("tests/test_guard_policy_management.py", ("tests.test_guard_policy_management",), True),
    ("tests/test_organization_guard.py", ("tests.test_organization_guard",), True),
    ("tests/test_execution_controller_guard_policy.py", ("tests.test_execution_controller_guard_policy", "tests.test_execution_controller"), True),
    ("tests/test_auren_cli_workflow_profile.py", ("tests.test_auren_cli_workflow_profile",), True),
    ("portable/workflow_profile.py", ("tests.test_workflow_profile", "tests.test_workflow_profile_store", "tests.test_workflow_profile_integration"), True),
    ("tests/test_workflow_profile.py", ("tests.test_workflow_profile",), True),
    ("portable/workflow_profile_store.py", ("tests.test_workflow_profile_store", "tests.test_workflow_profile_integration"), True),
    ("tests/test_workflow_profile_integration.py", ("tests.test_workflow_profile_integration",), True),
    ("portable/execution_controller.py", ("tests.test_execution_controller", "tests.test_execution_controller_restart", "tests.test_execution_controller_cancellation", "tests.test_execution_controller_guard_policy", "tests.test_execution_controller_promotion_rollback_contract", "tests.test_provider_operation_lifecycle", "tests.test_durable_approval", "tests.test_trusted_plan_dispatch"), True),
    ("portable/state_graph.py", ("tests.test_runtime_recovery", "tests.test_graph_agent_team", "tests.test_graph_agent_crews"), True),
    (".ai-harness/runtime/graph_agent_team.py", ("tests.test_graph_agent_team", "tests.test_agent_memory"), True),
    (".ai-harness/runtime/__init__.py", ("tests.test_graph_phase_coverage", "tests.test_graph_agent_team_crew_dispatch"), True),
    ("tests/test_graph_phase_coverage.py", ("tests.test_graph_phase_coverage",), True),
    ("tests/test_state_graph_observability_live.py", ("tests.test_state_graph_observability_live",), True),
    ("portable/runtime_recovery.py", ("tests.test_runtime_recovery", "tests.test_adaptive_runtime_recovery_integration"), True),
    (".ai-harness/runtime/task_memory.py", ("tests.test_graph_agent_team",), True),
    (".ai-harness/tests/test_task_memory.py", ("tests.test_task_memory", "tests.test_graph_agent_team"), True),
    ("tests/test_runtime_recovery.py", ("tests.test_runtime_recovery",), True),
    ("tests/test_graph_agent_team.py", ("tests.test_graph_agent_team",), True),
    ("portable/agency_state_graph.py", ("tests.test_agency_state_graph", "tests.test_state_graph_hardening"), True),
    ("portable/graph_workspace_adoption.py", ("tests.test_graph_workspace_adoption", "tests.test_graph_worker_lifecycle"), True),
    ("portable/independent_graph_verification.py", ("tests.test_independent_graph_verification", "tests.test_graph_worker_lifecycle"), True),
    ("portable/graph_worker_lifecycle.py", ("tests.test_graph_worker_lifecycle", "tests.test_graph_workspace_adoption", "tests.test_independent_graph_verification"), True),
    ("tests/test_graph_workspace_adoption.py", ("tests.test_graph_workspace_adoption",), True),
    ("tests/test_independent_graph_verification.py", ("tests.test_independent_graph_verification",), True),
    ("tests/test_graph_worker_lifecycle.py", ("tests.test_graph_worker_lifecycle",), True),
    ("tests/test_agency_state_graph.py", ("tests.test_agency_state_graph",), True),
    ("portable/hybrid_model_router.py", ("tests.test_hybrid_model_router",), True),
    ("tests/test_hybrid_model_router.py", ("tests.test_hybrid_model_router",), True),
    ("portable/engineering_recovery.py", ("tests.test_engineering_recovery", "tests.test_engineering_recovery_fault_matrix"), True),
    ("portable/engineering_plan_recovery.py", ("tests.test_engineering_plan_recovery",), True),
    ("portable/progress_journal.py", ("tests.test_progress_journal", "tests.test_progress_journal_integration", "tests.test_remote_mcp_service"), True),
    ("portable/canonical_evidence_ledger.py", ("tests.test_canonical_evidence_ledger", "tests.test_provider_operation_lifecycle"), True),
    ("portable/agency_evolution_gates.py", ("tests.test_agency_evolution_gates", "tests.test_promotion_evidence_chain", "tests.test_evidence_freshness"), True),
    ("tests/test_agency_evolution_gates.py", ("tests.test_agency_evolution_gates",), True),
    ("portable/agency_evolution_runtime.py", ("tests.test_agency_evolution_runtime", "tests.test_agency_evolution_gates", "tests.test_execution_controller_restart", "tests.test_provider_operation_lifecycle"), True),
    ("tests/test_agency_evolution_runtime.py", ("tests.test_agency_evolution_runtime",), True),
    ("portable/vibe_coding_adapters.py", ("tests.test_vibe_coding_adapters", "tests.test_provider_operation_lifecycle", "tests.test_side_effect_ledger"), True),
    ("portable/vibe_coding_host.py", ("tests.test_vibe_coding_host", "tests.test_vibe_coding_adapters", "tests.test_github_write_boundary"), True),
    ("tests/test_mcp_oversized_response_recovery.py", ("tests.test_mcp_oversized_response_recovery", "tests.test_vibe_coding_host"), True),
    ("tests/test_vibe_coding_host.py", ("tests.test_vibe_coding_host",), True),
    ("tests/test_mcp_tool_schema_preflight.py", ("tests.test_mcp_tool_schema_preflight",), True),
    ("tests/test_vibe_coding_adapters.py", ("tests.test_vibe_coding_adapters",), True),
    ("portable/engineering_evidence_capture.py", ("tests.test_engineering_evidence_capture", "tests.test_execution_controller_evidence_capture", "tests.test_execution_controller_guard_policy"), True),
    ("portable/agency_observability.py", ("tests.test_agency_observability",), True),
    ("tests/test_agency_observability.py", ("tests.test_agency_observability",), True),
    ("portable/engineering_dashboard.py", ("tests.test_engineering_dashboard",), True),
    ("tests/test_engineering_dashboard.py", ("tests.test_engineering_dashboard",), True),
    ("tests/test_engineering_evidence_capture.py", ("tests.test_engineering_evidence_capture",), True),
    ("tests/test_execution_controller_evidence_capture.py", ("tests.test_execution_controller_evidence_capture",), True),
    ("portable/authority/**", ("tests.test_security_gate",), True),
    ("portable/*authority*", ("tests.test_security_gate",), True),
    ("portable/*security*", ("tests.test_security_gate",), True),
    ("state/*authority*", ("tests.test_security_gate",), True),
    ("state/*security*", ("tests.test_security_gate",), True),
    (".ai-harness/authority*", ("tests.test_security_gate",), True),
    ("portable/*rollback*", ("tests.test_state_root_rollback_rehearsal", "tests.test_execution_controller_promotion_rollback_contract", "tests.test_execution_controls"), True),
    ("portable/subprocess_provider.py", ("tests.test_subprocess_provider", "tests.test_bounded_subprocess_fault_injection"), True),
    ("tests/test_subprocess_provider.py", ("tests.test_subprocess_provider",), True),
    ("portable/*provider*", ("tests.test_provider_operation_lifecycle", "tests.test_side_effect_ledger"), True),
    ("tests/test_execution_controller*.py", ("tests.test_execution_controller", "tests.test_execution_controller_restart", "tests.test_execution_controller_cancellation", "tests.test_execution_controller_promotion_rollback_contract"), True),
    ("tests/test_consequential_run_once_recovery.py", ("tests.test_consequential_run_once_recovery", "tests.test_execution_controller"), True),
    ("tests/test_consequential_outer_receipt_crash.py", ("tests.test_consequential_outer_receipt_crash", "tests.test_consequential_run_once_recovery", "tests.test_execution_controller"), True),
    ("tests/test_progress_journal*.py", ("tests.test_progress_journal", "tests.test_progress_journal_integration"), True),
    ("tests/test_side_effect_ledger*.py", ("tests.test_side_effect_ledger", "tests.test_side_effect_ledger_crash_fault_injection"), True),
    ("tests/test_engineering_recovery*.py", ("tests.test_engineering_recovery", "tests.test_engineering_recovery_fault_matrix"), True),
    ("tests/test_engineering_plan_recovery.py", ("tests.test_engineering_plan_recovery",), True),
    ("tests/test_canonical_evidence_ledger.py", ("tests.test_canonical_evidence_ledger",), True),
    ("tests/test_security_gate.py", ("tests.test_security_gate",), True),
    ("tests/test_execution_controls.py", ("tests.test_execution_controls",), True),
    ("tests/test_state_root_rollback_rehearsal.py", ("tests.test_state_root_rollback_rehearsal",), True),
    ("tests/test_provider_operation_lifecycle.py", ("tests.test_provider_operation_lifecycle",), True),
    ("tests/test_side_effect_ledger.py", ("tests.test_side_effect_ledger",), True),
    ("tests/test_durable_approval.py", ("tests.test_durable_approval", "tests.test_side_effect_ledger_crash_fault_injection"), True),
    ("tests/test_local_vibe_owner_approval.py", ("tests.test_local_vibe_owner_approval", "tests.test_durable_approval", "tests.test_vibe_coding_host"), True),
    ("tests/test_continuous_execution_cli.py", ("tests.test_continuous_execution_cli",), True),
    ("scripts/impact_policy.py", ("tests.test_impact_policy",), True),
    ("auren_cli.py", ("tests.test_auren_cli_workflow_profile", "tests.test_continuous_execution_cli", "tests.test_continuous_execution", "tests.test_auren_cli_unified_experience", "tests.test_mcp_local_client", "tests.test_auren_runtime_progress_cli"), True),
    ("tests/test_impact_policy.py", ("tests.test_impact_policy",), True),
    (".ai-harness/security*", ("tests.test_security_gate",), True),
    (".ai-harness/runtime/rollback*", ("tests.test_execution_controls", "tests.test_state_root_rollback_rehearsal"), True),
    ("state/*rollback*", ("tests.test_state_root_rollback_rehearsal", "tests.test_execution_controls"), True),
    (".github/actions/**", ("tests.test_impact_policy",), True),
    (".github/workflows/**", ("tests.test_impact_policy",), True),
    ("portable/evaluation_rubric.py", ("tests.test_evaluation_rubric", "tests.test_agency_quality", "tests.test_arena_run_receipt"), True),
    ("tests/test_evaluation_rubric.py", ("tests.test_evaluation_rubric",), True),
    ("dashboard/assets/control-center-live.js", ("tests.test_control_center_api",), True),
    ("portable/project_export.py", ("tests.test_project_export", "tests.test_auren_cli_export"), True),
    ("tests/test_project_export.py", ("tests.test_project_export",), True),
    ("benchmarks/paired_engineering_benchmark.py", ("tests.test_paired_engineering_benchmark", "tests.test_paired_benchmark_report_cli"), True),
    ("scripts/report_paired_engineering_benchmark.py", ("tests.test_paired_benchmark_report_cli",), True),
    ("tests/test_paired_engineering_benchmark.py", ("tests.test_paired_engineering_benchmark",), True),
)

_SENSITIVE_PREFIXES = (
    ".github/workflows/", ".github/actions/",
    ".ai-harness/security", ".ai-harness/runtime/rollback",
)
_SENSITIVE_NAMES = ("authority", "security", "guard", "approval", "rollback", "recovery", "side_effect", "execution_controller",
                    "progress_journal", "canonical_evidence", "engineering_evidence", "provider_operation", "action_governance", "execution_boundary", "ai_coding_agency_bridge", "agency_team_orchestrator", "arena", "sealed", "evaluator", "sandbox", "corpus", "external_evaluation", "independent_evaluation", "attestation", "evolution_gates", "improvement_journal", "mcp", "trigger_runtime", "adaptive_trigger", "oauth", "token", "operator")


def is_sensitive_path(path: str) -> bool:
    normalized = PurePosixPath(path).as_posix()
    name = normalized.rsplit("/", 1)[-1].lower()
    # Name-based fail-closed matching applies to executable/configuration/test
    # surfaces, not documentation titles such as PROVIDER_OPERATION_LIFECYCLE.md.
    # Workflow and harness control paths are sensitive regardless of basename.
    if normalized.startswith(_SENSITIVE_PREFIXES):
        return True
    source_or_control = normalized.startswith((
        "portable/", "state/", "scripts/", "tests/",
        ".ai-harness/", ".github/workflows/", ".github/actions/",
    ))
    return source_or_control and any(token in name for token in _SENSITIVE_NAMES)


def classify_path(path: str) -> Impact | None:
    normalized = PurePosixPath(path).as_posix()
    matches = [(suites, hardening) for pattern, suites, hardening in _RULES
               if fnmatchcase(normalized, pattern)]
    if not matches:
        if is_sensitive_path(normalized):
            raise ValueError(f"security-sensitive path has no impact classification: {normalized}")
        return None
    suites = tuple(dict.fromkeys(suite for group, _ in matches for suite in group))
    return Impact(suites, any(hardening for _, hardening in matches))


def classify_changes(paths: list[str]) -> dict[str, object]:
    suites: list[str] = []
    hardening = False
    classified: dict[str, list[str]] = {}
    for path in sorted(set(paths)):
        impact = classify_path(path)
        if impact is None:
            continue
        classified[path] = list(impact.required_suites)
        suites.extend(impact.required_suites)
        hardening = hardening or impact.hardening_required
    return {
        "required_suites": list(dict.fromkeys(suites)),
        "hardening_required": hardening,
        "path_suites": classified,
    }


def final_status(required: list[str], passed: list[str], failed: list[str],
                 skipped: list[str], not_required: list[str] | None = None) -> dict[str, str]:
    """Classify every known suite without treating a required skip as success."""
    required_set, passed_set = set(required), set(passed)
    failed_set, skipped_set = set(failed), set(skipped)
    not_required_set = set(not_required or [])
    result: dict[str, str] = {}
    for suite in sorted(required_set | passed_set | failed_set | skipped_set | not_required_set):
        if suite in failed_set:
            result[suite] = "failed"
        elif suite in skipped_set and suite in required_set:
            result[suite] = "skipped-but-required"
        elif suite in skipped_set or suite in not_required_set or suite not in required_set:
            result[suite] = "skipped-not-required"
        elif suite in passed_set:
            result[suite] = "passed"
        else:
            result[suite] = "failed"
    return result
