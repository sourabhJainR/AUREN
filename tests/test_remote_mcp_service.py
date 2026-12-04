from __future__ import annotations

import asyncio
import json
import os
import sqlite3
from contextlib import closing
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from portable.adaptive_runtime import AdaptiveRuntime
from portable.adaptive_trigger import TriggerReceipt
from portable.orchestration import Graph, Node, NodeKind
from portable.remote_mcp import (
    AurenMCPASGI,
    AurenMCPService,
    MCPPrincipal,
    MCPServiceError,
    OAuthIntrospectionVerifier,
    StaticBearerTokenVerifier,
    service_from_environment,
)
from portable.runtime_recovery import RuntimeExecutionGuard
from portable.agency_observability import LocalExporter, Tracer, bind_trace_context


def _mcp_private_test_handler(_payload):
    return "ok"


class RemoteMCPServiceTests(unittest.TestCase):

    def test_submit_task_exposes_explicit_execution_mode(self):
        tool = next(
            item for item in self.service.list_tools(self.principal)
            if item["name"] == "auren.submit_task"
        )
        mode = tool["inputSchema"]["properties"]["execution_mode"]
        self.assertEqual(mode["enum"], ["auto", "proposal", "coding"])


    def test_submit_passes_top_level_execution_mode_into_host_admission(self):
        captured = {}

        class FakeTrigger:
            def trigger_adaptive_runtime(self, task, project_root, context, **kwargs):
                captured["trigger_context"] = dict(context)
                return type("Receipt", (), {
                    "trigger_id": "execution-mode-test",
                    "status": "pending",
                    "accepted_at": time.time(),
                })()

            def close(self, **kwargs):
                return None

        def admit(_principal, task, context, event_id):
            captured["admission_task"] = task
            captured["admission_context"] = dict(context)
            captured["event_id"] = event_id
            return {}

        self.service.task_admission = admit
        self.service.trigger = FakeTrigger()
        result = self.service.call_tool(
            "auren.submit_task",
            {
                "task": "Implement a guarded feature",
                "execution_mode": "coding",
                "idempotency_key": "execution-mode-test-key-0001",
            },
            self.principal,
        )

        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["execution_mode"], "coding")
        self.assertFalse(result["execution_started"])
        self.assertIn("execution has not started", result["message"])
        self.assertEqual(captured["admission_context"]["execution_mode"], "coding")
        self.assertEqual(captured["trigger_context"]["execution_mode"], "coding")

    def test_environment_factory_uses_the_supplied_canonical_composition(self):
        composition = type("Composition", (), {
            "approval_store": object(),
            "trigger": object(),
            "admit_task": lambda *_args, **_kwargs: {"bound": True},
        })()
        environment = {
            "AUREN_MCP_RESOURCE_URL": "https://mcp.example.test/mcp",
            "AUREN_MCP_AUTHORIZATION_SERVER": "https://identity.example.test/",
            "AUREN_MCP_INTROSPECTION_URL": "https://identity.example.test/introspect",
            "AUREN_MCP_INTROSPECTION_CLIENT_ID": "resource-client",
            "AUREN_MCP_INTROSPECTION_CLIENT_SECRET": "test-secret",
            "AUREN_MCP_ALLOWED_HOSTS": "mcp.example.test",
            "AUREN_MCP_ALLOWED_ORIGINS": "https://chat.example.test",
        }
        with patch.dict(os.environ, environment, clear=False):
            with patch("portable.remote_mcp.AurenMCPService") as service_factory:
                service_from_environment(
                    self.runtime, project_root=self.root, composition=composition,
                )
        kwargs = service_factory.call_args.kwargs
        self.assertIs(kwargs["approval_store"], composition.approval_store)
        self.assertIs(kwargs["trigger"], composition.trigger)
        self.assertIs(kwargs["task_admission"].__self__, composition)
        self.assertEqual(kwargs["task_admission"].__func__, composition.admit_task.__func__)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = AdaptiveRuntime(
            Graph([Node("mcp-noop", NodeKind.DETERMINISTIC, lambda _state: "ok")]),
            state_root=self.root / "runtime",
        )
        self.token = "test-remote-mcp-token-" + ("x" * 40)
        self.principal = MCPPrincipal(
            "operator-1",
            frozenset({
                "auren:tasks:read", "auren:tasks:write", "auren:tasks:cancel",
                "auren:tasks:resume", "auren:evidence:read",
                "auren:approvals:read", "auren:approvals:decide", "auren:admin",
            }),
            roles=("release-approver",),
            projects=(str(self.root),),
        )
        verifier = StaticBearerTokenVerifier([{
            "token": self.token, "subject": self.principal.subject,
            "scopes": sorted(self.principal.scopes), "roles": list(self.principal.roles),
            "projects": list(self.principal.projects),
        }])
        self.service = AurenMCPService(
            self.runtime, project_root=self.root, token_verifier=verifier,
            resource_url="https://mcp.example.test/mcp",
            authorization_server_url="https://identity.example.test/",
            allowed_origins=("https://chat.example.test",),
            allowed_hosts=("mcp.example.test",), require_https=True,
            control_store_path=self.root / "operator-control.sqlite3",
        )

    def tearDown(self):
        self.service.close()
        self.runtime = None
        self.temp.cleanup()

    def _enqueue(self, task, project_root, context, *, priority, event_id, max_attempts, fire_and_forget, max_pending_events=None):
        event = self.runtime.trigger_runtime.emit(
            "adaptive_runtime",
            {
                "task": task, "project_root": str(project_root),
                "context": dict(context), "priority": priority,
            },
            event_id=event_id, max_attempts=max_attempts,
            priority={"high": 0, "normal": 1, "low": 2}[priority],
            max_pending_events=max_pending_events,
        )
        return TriggerReceipt(event.event_id, event.status, event.created_at)

    def test_service_close_is_idempotent_and_releases_runtime_references(self):
        self.service.close()
        self.assertIsNone(self.service.runtime)
        self.assertIsNone(self.service.controller)
        self.assertIsNone(self.service.trigger_runtime)
        self.assertIsNone(self.service.trigger)
        self.service.close()

    def test_operator_tool_catalog_is_scope_filtered(self):
        read_only = MCPPrincipal("reader", frozenset({"auren:tasks:read"}), projects=(str(self.root),))
        names = {tool["name"] for tool in self.service.list_tools(read_only)}
        self.assertIn("auren.list_tasks", names)
        self.assertIn("auren.service_status", names)
        self.assertNotIn("auren.submit_task", names)
        self.assertNotIn("auren.decide_approval", names)
        self.assertNotIn("auren.pause_admissions", names)

    def test_submit_is_bound_to_server_workspace_and_idempotent(self):
        with patch.object(self.service.trigger, "trigger_adaptive_runtime", side_effect=self._enqueue) as enqueue:
            first = self.service.call_tool(
                "auren.submit_task",
                {"task": "Implement a safe feature", "idempotency_key": "request-0001-unique",
                 "context": {"acceptance_criteria": ["tests pass"]}},
                self.principal,
            )
            second = self.service.call_tool(
                "auren.submit_task",
                {"task": "Implement a safe feature", "idempotency_key": "request-0001-unique",
                 "context": {"acceptance_criteria": ["tests pass"]}},
                self.principal,
            )
        self.assertEqual(first["task_id"], second["task_id"])
        self.assertEqual("accepted", first["status"])
        self.assertFalse(first["completion_verified"])
        self.assertEqual(2, enqueue.call_count)
        summary = self.service.call_tool("auren.get_task", {"task_id": first["task_id"]}, self.principal)
        self.assertEqual("ready", summary["lifecycle"]["category"])
        self.assertEqual("pending", summary["lifecycle"]["source_state"])
        self.assertEqual("unknown", summary["runtime_lifecycle"]["category"])
        event = self.runtime.trigger_runtime.get_event(first["task_id"])
        self.assertEqual(self.root.resolve(), Path(event.payload["project_root"]).resolve())
        self.assertEqual(self.service._principal_key(self.principal), event.payload["context"]["_auren_mcp_subject"])
        self.assertNotIn("operator-1", event.payload["context"]["_auren_mcp_subject"])

    def test_submit_rejects_credential_like_task_text_and_context_values(self):
        for arguments in (
            {"task": "Deploy with API_KEY=secret-value", "idempotency_key": "credential-task-0001"},
            {"task": "Deploy service", "idempotency_key": "credential-task-0002",
             "context": {"notes": "Authorization: Bearer abcdefghijklmnop"}},
        ):
            with self.subTest(arguments=arguments):
                with self.assertRaisesRegex(ValueError, "credential"):
                    self.service.call_tool("auren.submit_task", arguments, self.principal)

    def test_idempotency_keys_are_scoped_to_issuer_and_subject(self):
        other = MCPPrincipal(
            "operator-2", self.principal.scopes, roles=self.principal.roles,
            projects=self.principal.projects, issuer=self.principal.issuer,
        )
        with patch.object(self.service.trigger, "trigger_adaptive_runtime", side_effect=self._enqueue):
            first = self.service.call_tool(
                "auren.submit_task",
                {"task": "same task", "idempotency_key": "shared-idempotency-0001"},
                self.principal,
            )
            second = self.service.call_tool(
                "auren.submit_task",
                {"task": "same task", "idempotency_key": "shared-idempotency-0001"},
                other,
            )
        self.assertNotEqual(first["task_id"], second["task_id"])

    def test_mcp_task_admission_has_a_durable_queue_limit(self):
        limited = AurenMCPService(
            self.runtime, project_root=self.root, token_verifier=self.service.token_verifier,
            resource_url="https://mcp.example.test/mcp",
            allowed_hosts=("mcp.example.test",), require_https=True,
            control_store_path=self.root / "limited-control.sqlite3",
            max_pending_tasks=1,
        )
        try:
            with patch.object(limited.trigger, "trigger_adaptive_runtime", side_effect=self._enqueue):
                limited.call_tool(
                    "auren.submit_task",
                    {"task": "first queued task", "idempotency_key": "queue-first-task-0001"},
                    self.principal,
                )
                with self.assertRaisesRegex(MCPServiceError, "at capacity"):
                    limited.call_tool(
                        "auren.submit_task",
                        {"task": "second queued task", "idempotency_key": "queue-second-task-0001"},
                        self.principal,
                    )
        finally:
            limited.close()

    def test_submit_rejects_host_controlled_context_fields(self):
        for context in (
            {"project_root": "/other"},
            {"metadata": {"authorization": "Bearer should-not-be-forwarded"}},
        ):
            with self.subTest(context=context):
                with self.assertRaisesRegex(ValueError, "host-controlled"):
                    self.service.call_tool(
                        "auren.submit_task", {"task": "bad", "idempotency_key": "bad-context-0000001", "context": context},
                        self.principal,
                    )

    def test_pause_and_resume_admissions_are_durable_and_hash_chained(self):
        paused = self.service.call_tool(
            "auren.pause_admissions", {"reason": "maintenance window"}, self.principal,
        )
        self.assertTrue(paused["admissions_paused"])
        self.assertTrue(paused["audit_chain_valid"])
        with self.assertRaisesRegex(Exception, "admissions are paused"):
            self.service.call_tool("auren.submit_task", {"task": "blocked", "idempotency_key": "blocked-task-0000001"}, self.principal)
        resumed = self.service.call_tool(
            "auren.resume_admissions", {"reason": "maintenance completed"}, self.principal,
        )
        self.assertFalse(resumed["admissions_paused"])
        self.assertTrue(self.service.verify_control_audit())

    @unittest.skipUnless(os.name == "nt", "Windows path matching is case-insensitive")
    def test_workspace_authorization_accepts_case_variant_of_same_windows_path(self):
        principal = MCPPrincipal(
            self.principal.subject, self.principal.scopes, self.principal.roles,
            projects=(str(self.root).swapcase(),), issuer=self.principal.issuer,
        )
        profile = self.service.call_tool("auren.get_profile", {}, principal)
        self.assertEqual("AUREN", profile["name"])

    def test_operator_control_audit_tampering_blocks_new_admissions(self):
        with closing(sqlite3.connect(self.service.control_db)) as db, db:
            db.execute("DROP TRIGGER immutable_service_control_event_update")
            db.execute(
                "UPDATE service_control_events SET event_json=? WHERE sequence=0",
                ('{"sequence":0,"type":"tampered"}',),
            )
        self.assertFalse(self.service.verify_control_audit())
        with self.assertRaisesRegex(Exception, "audit is inconsistent"):
            self.service.call_tool("auren.submit_task", {"task": "must not enter", "idempotency_key": "audit-tamper-000001"}, self.principal)

    def test_cancel_pending_trigger_and_live_runtime_guard(self):
        with patch.object(self.service.trigger, "trigger_adaptive_runtime", side_effect=self._enqueue):
            receipt = self.service.call_tool(
                "auren.submit_task", {"task": "pending work", "idempotency_key": "pending-task-000001"}, self.principal,
            )
        cancelled = self.service.call_tool(
            "auren.cancel_task", {"task_id": receipt["task_id"], "reason": "operator stop"},
            self.principal,
        )
        self.assertTrue(cancelled["cancellation_requested"])
        self.assertEqual("cancelled", cancelled["status"])

        with patch.object(self.service.trigger, "trigger_adaptive_runtime", side_effect=self._enqueue):
            active = self.service.call_tool(
                "auren.submit_task", {"task": "active work", "idempotency_key": "active-task-000001"}, self.principal,
            )
        claim = self.runtime.trigger_runtime.claim(active["task_id"])
        self.assertIsNotNone(claim)
        guard = RuntimeExecutionGuard(max_steps=10, max_attempts=3)
        self.runtime._active_runtime_guards["llm-chat:" + active["task_id"]] = guard
        requested = self.service.call_tool(
            "auren.cancel_task", {"task_id": active["task_id"], "reason": "cancel active"},
            self.principal,
        )
        self.assertTrue(requested["cancellation_requested"])
        self.assertEqual("cancellation_requested", requested["status"])
        self.assertTrue(guard.cancellation_event.is_set())
        self.assertTrue(self.runtime.trigger_runtime.is_cancel_requested(active["task_id"]))



    def test_admin_controller_task_summary_includes_authoritative_lifecycle(self):
        self.service.controller.register_handler(
            "mcp.lifecycle-test", _mcp_private_test_handler, execution_class="read_only",
        )
        task = self.service.controller.submit("mcp.lifecycle-test", {"safe": "fixture"})
        summary = self.service.call_tool(
            "auren.get_task", {"task_id": task.id}, self.principal,
        )
        self.assertEqual(task.state, summary["state"])
        self.assertEqual("controller_task", summary["lifecycle"]["domain"])
        self.assertEqual(task.state, summary["lifecycle"]["source_state"])
        self.assertNotEqual("unknown", summary["lifecycle"]["category"])

    def test_non_admin_principal_cannot_read_or_mutate_internal_controller_tasks(self):
        self.service.controller.register_handler(
            "mcp.private-test", _mcp_private_test_handler, execution_class="read_only",
        )
        task = self.service.controller.submit("mcp.private-test", {"safe": "fixture"})
        reader = MCPPrincipal(
            "reader-2",
            frozenset({"auren:tasks:read", "auren:tasks:cancel", "auren:tasks:resume", "auren:evidence:read"}),
            roles=("engineer",), projects=(str(self.root),), issuer=self.principal.issuer,
        )
        inventory = self.service.call_tool("auren.list_tasks", {"limit": 10}, reader)
        self.assertEqual([], inventory["controller_tasks"])
        self.assertEqual("restricted_to_admin_scope", inventory["controller_tasks_status"])
        for name, arguments in (
            ("auren.get_task", {"task_id": task.id}),
            ("auren.get_evidence", {"task_id": task.id}),
            ("auren.cancel_task", {"task_id": task.id, "reason": "not authorized"}),
            ("auren.resume_provider_task", {
                "task_id": task.id, "clarification_id": "clarification-123",
                "reason": "not authorized",
            }),
        ):
            with self.subTest(tool=name):
                with self.assertRaises(PermissionError):
                    self.service.call_tool(name, arguments, reader)

    def test_trigger_task_is_visible_only_to_its_authenticated_owner(self):
        with patch.object(self.service.trigger, "trigger_adaptive_runtime", side_effect=self._enqueue):
            receipt = self.service.call_tool(
                "auren.submit_task",
                {"task": "private task", "idempotency_key": "private-task-owner-0001"},
                self.principal,
            )
        reader = MCPPrincipal(
            "reader-3", frozenset({"auren:tasks:read", "auren:tasks:cancel", "auren:evidence:read"}),
            roles=("engineer",), projects=(str(self.root),), issuer=self.principal.issuer,
        )
        for name, arguments in (
            ("auren.get_task", {"task_id": receipt["task_id"]}),
            ("auren.get_evidence", {"task_id": receipt["task_id"]}),
            ("auren.cancel_task", {"task_id": receipt["task_id"], "reason": "not authorized"}),
        ):
            with self.subTest(tool=name):
                with self.assertRaisesRegex(PermissionError, "not visible"):
                    self.service.call_tool(name, arguments, reader)

    def test_profile_identity_is_stable_across_calls(self):
        first = self.service.call_tool("auren.get_profile", {}, self.principal)
        second = self.service.call_tool("auren.get_profile", {}, self.principal)
        self.assertEqual(first, second)
        self.assertTrue(first["id"].startswith("auren_"))
        self.assertNotIn(self.principal.subject, first["id"])

    def test_principal_identity_uses_the_exact_issuer_identifier(self):
        first = MCPPrincipal("same-subject", frozenset({"auren:tasks:read"}), issuer="https://identity.example.test")
        second = MCPPrincipal("same-subject", frozenset({"auren:tasks:read"}), issuer="https://identity.example.test/")
        self.assertNotEqual(
            AurenMCPService._principal_key(first),
            AurenMCPService._principal_key(second),
        )

    def test_tool_schemas_are_enforced_server_side(self):
        with self.assertRaisesRegex(ValueError, "unsupported field"):
            self.service.call_tool(
                "auren.get_task", {"task_id": "task-1", "include_prompt": True},
                self.principal,
            )

    def test_retryable_unclaimed_trigger_can_be_cancelled_before_replay(self):
        event = self.runtime.trigger_runtime.emit(
            "adaptive_runtime", {"task": "retryable task"}, event_id="retryable-cancel",
        )
        claim = self.runtime.trigger_runtime.claim(event.event_id)
        self.assertIsNotNone(claim)
        self.runtime.trigger_runtime.complete(
            event.event_id, claim.claim_id, "retryable", "temporary provider failure",
        )
        cancelled = self.runtime.trigger_runtime.cancel_pending(
            event.event_id, reason="operator stops retry",
            requester_digest=self.service._principal_key(self.principal),
        )
        self.assertTrue(cancelled)
        self.assertEqual("cancelled", self.runtime.trigger_runtime.get_event(event.event_id).status)

    def test_durable_cancel_request_stops_trigger_before_replay(self):
        event = self.runtime.trigger_runtime.emit(
            "adaptive_runtime",
            {"task": "must be cancelled", "context": {"_auren_mcp_subject": self.service._principal_key(self.principal)}},
            event_id="cancel-before-dispatch", max_attempts=4,
        )
        claim = self.runtime.trigger_runtime.claim(event.event_id)
        self.assertIsNotNone(claim)
        self.assertTrue(self.runtime.trigger_runtime.request_cancel_claimed(
            event.event_id, reason="operator cancellation",
            requester_digest=self.service._principal_key(self.principal),
        ))
        with patch.object(self.runtime.trigger_runtime, "claim", return_value=claim):
            with patch.object(self.service.trigger, "_handle_event") as handler:
                result = self.service.trigger._dispatch_event(event.event_id)
        self.assertIsNone(result)
        handler.assert_not_called()
        final = self.runtime.trigger_runtime.get_event(event.event_id)
        self.assertEqual("cancelled", final.status)
        self.assertTrue(self.runtime.trigger_runtime.is_cancel_requested(event.event_id))

    def test_status_and_evidence_are_read_only(self):
        self.service.start()
        status = self.service.call_tool("auren.service_status", {}, self.principal)
        self.assertIn(status["status"], {"ok", "degraded"})
        self.assertTrue(status["admissions"]["audit_chain_valid"])
        self.assertTrue(status["dispatcher"]["running"])
        self.assertIn("queue", status)
        names = {tool["name"] for tool in self.service.list_tools(self.principal)}
        self.assertIn("auren.get_evidence", names)

    def test_rate_limit_is_shared_by_service_instances_on_the_host(self):
        verifier = StaticBearerTokenVerifier([{
            "token": self.token, "subject": self.principal.subject,
            "scopes": sorted(self.principal.scopes), "roles": list(self.principal.roles),
            "projects": list(self.principal.projects),
        }])
        first = AurenMCPService(
            self.runtime, project_root=self.root, token_verifier=verifier,
            resource_url="https://mcp.example.test/mcp",
            allowed_hosts=("mcp.example.test",), require_https=True,
            control_store_path=self.root / "shared-rate.sqlite3", rate_limit=1,
        )
        second = AurenMCPService(
            self.runtime, project_root=self.root, token_verifier=verifier,
            resource_url="https://mcp.example.test/mcp",
            allowed_hosts=("mcp.example.test",), require_https=True,
            control_store_path=self.root / "shared-rate.sqlite3", rate_limit=1,
        )
        try:
            headers = {"authorization": "Bearer " + self.token}
            # Keep both requests in one fixed bucket. Wall-clock bucket rollover
            # between authentications made this shared-store contract flaky.
            with patch("portable.remote_mcp.time.time", return_value=1_800_000_000):
                self.assertEqual(self.principal.subject, first.authenticate(headers).subject)
                with self.assertRaisesRegex(MCPServiceError, "rate limit exceeded"):
                    second.authenticate(headers)
        finally:
            first.close()
            second.close()

    def test_static_tokens_reject_weak_or_unknown_scopes(self):
        with self.assertRaisesRegex(ValueError, "at least 32"):
            StaticBearerTokenVerifier([{"token": "short", "subject": "x", "scopes": []}])
        with self.assertRaisesRegex(ValueError, "scopes are invalid"):
            StaticBearerTokenVerifier([{
                "token": "x" * 40, "subject": "x", "scopes": ["admin"],
            }])


class OAuthIntrospectionVerifierTests(unittest.TestCase):
    class Response:
        status = 200

        def __init__(self, payload):
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, _limit):
            return json.dumps(self.payload).encode("utf-8")

    def setUp(self):
        self.verifier = OAuthIntrospectionVerifier(
            endpoint="https://identity.example.test/oauth/introspect",
            client_id="auren-resource", client_secret="client-secret",
            audience="https://mcp.example.test/mcp",
            issuer="https://identity.example.test/",
        )

    def test_valid_introspection_binds_issuer_audience_expiry_and_scopes(self):
        payload = {
            "active": True, "iss": "https://identity.example.test/",
            "sub": "user-123", "aud": "https://mcp.example.test/mcp",
            "exp": time.time() + 300, "nbf": time.time() - 1,
            "scope": "openid auren:tasks:read auren:tasks:write",
            "roles": ["engineer"], "projects": ["/workspace/main"],
        }
        with patch.object(self.verifier._opener, "open", return_value=self.Response(payload)):
            principal = self.verifier.verify("valid-access-token")
        self.assertIsNotNone(principal)
        self.assertEqual("user-123", principal.subject)
        self.assertEqual("https://identity.example.test/", principal.issuer)
        self.assertEqual(
            frozenset({"auren:tasks:read", "auren:tasks:write"}), principal.scopes,
        )
        self.assertEqual(("engineer",), principal.roles)

    def test_positive_cache_never_outlives_access_token_expiry(self):
        payload = {
            "active": True, "iss": "https://identity.example.test/",
            "sub": "user-123", "aud": "https://mcp.example.test/mcp",
            "exp": time.time() + 0.1, "scope": "auren:tasks:read",
        }
        calls = []

        def introspect(*_args, **_kwargs):
            calls.append(True)
            response_payload = payload if len(calls) == 1 else {"active": False}
            return self.Response(response_payload)

        with patch.object(self.verifier._opener, "open", side_effect=introspect):
            self.assertIsNotNone(self.verifier.verify("short-lived-access-token"))
            time.sleep(0.15)
            self.assertIsNone(self.verifier.verify("short-lived-access-token"))

        self.assertEqual(2, len(calls))

    def test_wrong_issuer_audience_or_expiry_is_rejected(self):
        cases = [
            {"iss": "https://attacker.example", "aud": "https://mcp.example.test/mcp", "exp": time.time() + 300},
            {"iss": "https://identity.example.test", "aud": "https://mcp.example.test/mcp", "exp": time.time() + 300},
            {"iss": "https://identity.example.test/", "aud": "https://other.example/mcp", "exp": time.time() + 300},
            {"iss": "https://identity.example.test/", "aud": "https://mcp.example.test/mcp", "exp": time.time() - 1},
            {"iss": "https://identity.example.test/", "aud": "https://mcp.example.test/mcp", "exp": time.time() + 300, "cnf": {"x5t#S256": "thumbprint"}},
            {"iss": "https://identity.example.test/", "aud": "https://mcp.example.test/mcp", "exp": float("inf")},
            {"iss": "https://identity.example.test/", "aud": "https://mcp.example.test/mcp", "exp": float("nan")},
        ]
        for index, claims in enumerate(cases):
            with self.subTest(claims=claims):
                payload = {
                    "active": True, "sub": "user-123", "scope": "auren:tasks:read",
                    **claims,
                }
                with patch.object(self.verifier._opener, "open", return_value=self.Response(payload)):
                    self.assertIsNone(self.verifier.verify(f"invalid-access-token-{index}"))


class RemoteMCPASGITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = AdaptiveRuntime(
            Graph([Node("mcp-noop", NodeKind.DETERMINISTIC, lambda _state: "ok")]),
            state_root=self.root / "runtime",
        )
        self.token = "asgi-remote-mcp-token-" + ("y" * 40)
        verifier = StaticBearerTokenVerifier([{
            "token": self.token, "subject": "operator",
            "scopes": ["auren:tasks:read"], "projects": [str(self.root)],
        }])
        service = AurenMCPService(
            self.runtime, project_root=self.root, token_verifier=verifier,
            resource_url="https://mcp.example.test/mcp",
            authorization_server_url="https://identity.example.test/",
            allowed_origins=("https://chat.example.test",),
            allowed_hosts=("mcp.example.test",), require_https=True,
            control_store_path=self.root / "operator-control.sqlite3",
        )
        self.app = AurenMCPASGI(service)
        self.service = service

    def tearDown(self):
        self.service.close()
        self.runtime = None
        self.temp.cleanup()

    def request(self, method="POST", path="/mcp", body=None, extra_headers=None, scheme="https"):
        headers = {
            "host": "mcp.example.test",
            "authorization": "Bearer " + self.token,
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
        }
        headers.update(extra_headers or {})
        raw = json.dumps(body).encode("utf-8") if body is not None else b""
        sent = []
        consumed = False

        async def receive():
            nonlocal consumed
            if not consumed:
                consumed = True
                return {"type": "http.request", "body": raw, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)

        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
            "method": method, "path": path, "scheme": scheme,
            "headers": [(k.lower().encode("latin1"), v.encode("latin1")) for k, v in headers.items()],
            "client": ("127.0.0.1", 12345), "server": ("mcp.example.test", 443),
        }
        asyncio.run(self.app(scope, receive, send))
        start = next(item for item in sent if item["type"] == "http.response.start")
        response_body = b"".join(item.get("body", b"") for item in sent if item["type"] == "http.response.body")
        return start["status"], dict(start["headers"]), response_body

    def test_initialize_and_tool_discovery_follow_streamable_http(self):
        status, headers, body = self.request(body={
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
        })
        self.assertEqual(200, status)
        response = json.loads(body)
        self.assertEqual("2025-11-25", response["result"]["protocolVersion"])
        self.assertEqual(b"2025-11-25", headers[b"mcp-protocol-version"])

        status, _, body = self.request(body={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                                       extra_headers={"mcp-protocol-version": "2025-11-25"})
        self.assertEqual(200, status)
        discovered = {tool["name"]: tool for tool in json.loads(body)["result"]["tools"]}
        self.assertIn("auren.list_tasks", discovered)
        self.assertIn("auren.get_profile", discovered)
        self.assertEqual(
            [{"type": "oauth2", "scopes": ["auren:tasks:read"]}],
            discovered["auren.list_tasks"]["_meta"]["securitySchemes"],
        )

    def test_modern_discovery_and_tool_list_are_stateless_and_cache_safe(self):
        modern_meta = {
            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "modern-test", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {},
        }
        status, headers, body = self.request(
            body={"jsonrpc": "2.0", "id": "discover", "method": "server/discover",
                  "params": {"_meta": modern_meta}},
            extra_headers={
                "mcp-protocol-version": "2026-07-28",
                "mcp-method": "server/discover",
            },
        )
        self.assertEqual(200, status)
        self.assertEqual(b"2026-07-28", headers[b"mcp-protocol-version"])
        discovery = json.loads(body)["result"]
        self.assertEqual("complete", discovery["resultType"])
        self.assertIn("2026-07-28", discovery["supportedVersions"])
        self.assertIn("2025-11-25", discovery["supportedVersions"])
        self.assertEqual(0, discovery["ttlMs"])
        self.assertEqual("private", discovery["cacheScope"])
        self.assertEqual(
            "auren-operator-mcp",
            discovery["_meta"]["io.modelcontextprotocol/serverInfo"]["name"],
        )

        status, _, body = self.request(
            body={"jsonrpc": "2.0", "id": "list", "method": "tools/list",
                  "params": {"_meta": modern_meta}},
            extra_headers={
                "mcp-protocol-version": "2026-07-28",
                "mcp-method": "tools/list",
            },
        )
        self.assertEqual(200, status)
        result = json.loads(body)["result"]
        self.assertEqual("complete", result["resultType"])
        self.assertEqual(0, result["ttlMs"])
        self.assertEqual("private", result["cacheScope"])
        self.assertIn("auren.service_status", {tool["name"] for tool in result["tools"]})

    def test_modern_tool_call_requires_matching_name_and_method_headers(self):
        meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28"}
        body = {
            "jsonrpc": "2.0", "id": "call", "method": "tools/call",
            "params": {"name": "auren.service_status", "arguments": {}, "_meta": meta},
        }
        status, _, response = self.request(
            body=body,
            extra_headers={
                "mcp-protocol-version": "2026-07-28",
                "mcp-method": "tools/call",
                "mcp-name": "auren.service_status",
            },
        )
        self.assertEqual(200, status)
        result = json.loads(response)["result"]
        self.assertEqual("complete", result["resultType"])
        self.assertIn("workspace_id", result["structuredContent"])
        self.assertIn("2026-07-28", result["structuredContent"]["mcp_protocol_versions"])

        status, _, response = self.request(
            body=body,
            extra_headers={
                "mcp-protocol-version": "2026-07-28",
                "mcp-method": "tools/list",
                "mcp-name": "auren.service_status",
            },
        )
        self.assertEqual(400, status)
        self.assertEqual(-32020, json.loads(response)["error"]["code"])

        status, _, response = self.request(
            body=body,
            extra_headers={
                "mcp-protocol-version": "2026-07-28",
                "mcp-method": "tools/call",
                "mcp-name": "auren.list_tasks",
            },
        )
        self.assertEqual(400, status)
        self.assertEqual(-32020, json.loads(response)["error"]["code"])

    def test_legacy_discovery_probe_is_a_method_not_found(self):
        status, _, response = self.request(
            body={"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {}},
            extra_headers={"mcp-protocol-version": "2025-11-25"},
        )
        self.assertEqual(404, status)
        self.assertEqual(-32601, json.loads(response)["error"]["code"])

    def test_modern_request_requires_matching_protocol_envelope(self):
        status, _, response = self.request(
            body={"jsonrpc": "2.0", "id": 1, "method": "tools/list",
                  "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": "2025-11-25"}}},
            extra_headers={
                "mcp-protocol-version": "2026-07-28",
                "mcp-method": "tools/list",
            },
        )
        self.assertEqual(400, status)
        self.assertEqual(-32020, json.loads(response)["error"]["code"])

    def test_invalid_origin_and_host_are_rejected(self):
        status, _, _ = self.request(
            body={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
            extra_headers={"origin": "https://attacker.example"},
        )
        self.assertEqual(403, status)
        status, _, _ = self.request(
            body={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
            extra_headers={"host": "evil.example"},
        )
        self.assertEqual(400, status)

    def test_profile_tool_returns_openai_compatible_structured_content(self):
        status, _, body = self.request(
            body={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "auren.get_profile", "arguments": {}},
            },
        )
        self.assertEqual(200, status)
        result = json.loads(body)["result"]
        self.assertFalse(result.get("isError", False))
        profile = result["structuredContent"]
        self.assertTrue(profile["id"].startswith("auren_"))
        self.assertEqual(profile, json.loads(result["content"][0]["text"]))

    def test_chatgpt_tool_level_oauth_challenge_is_returned_without_a_token(self):
        status, headers, body = self.request(
            body={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "auren.service_status", "arguments": {}},
            },
            extra_headers={"authorization": ""},
        )
        self.assertEqual(200, status)
        response = json.loads(body)
        result = response["result"]
        self.assertTrue(result["isError"])
        challenge = result["_meta"]["mcp/www_authenticate"][0]
        self.assertIn("resource_metadata=", challenge)
        self.assertIn("/.well-known/oauth-protected-resource/mcp", challenge)
        self.assertIn("error=", challenge)
        self.assertIn(b"www-authenticate", headers)

    def test_insufficient_scope_returns_oauth_tool_challenge(self):
        status, _, body = self.request(
            body={
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "auren.submit_task", "arguments": {"task": "not authorized", "idempotency_key": "unauthorized-task-001"}},
            },
        )
        self.assertEqual(200, status)
        result = json.loads(body)["result"]
        self.assertTrue(result["isError"])
        challenge = result["_meta"]["mcp/www_authenticate"][0]
        self.assertIn('error="insufficient_scope"', challenge)

    def test_protected_resources_require_authentication(self):
        status, headers, _ = self.request(
            body={"jsonrpc": "2.0", "id": 1, "method": "resources/list", "params": {}},
            extra_headers={"authorization": ""},
        )
        self.assertEqual(401, status)
        self.assertIn(b"resource_metadata=", headers[b"www-authenticate"])

    def test_unauthenticated_discovery_advertises_per_tool_oauth_scopes(self):
        status, _, body = self.request(
            body={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            extra_headers={"authorization": ""},
        )
        self.assertEqual(200, status)
        tools = {tool["name"]: tool for tool in json.loads(body)["result"]["tools"]}
        self.assertIn("auren.submit_task", tools)
        expected_scheme = [{"type": "oauth2", "scopes": ["auren:tasks:write"]}]
        self.assertEqual(expected_scheme, tools["auren.submit_task"]["_meta"]["securitySchemes"])
        self.assertNotIn("securitySchemes", tools["auren.submit_task"])
        self.assertTrue(tools["auren.get_profile"]["_meta"]["openai/profile"])
        self.assertEqual(
            [{"type": "oauth2", "scopes": ["auren:tasks:read"]}],
            tools["auren.get_profile"]["securitySchemes"],
        )
        self.assertEqual(r"\S", tools["auren.get_profile"]["outputSchema"]["properties"]["id"]["pattern"])

    def test_transport_methods_and_https_are_enforced(self):
        status, headers, _ = self.request(method="GET")
        self.assertEqual(405, status)
        self.assertEqual(b"POST", headers[b"allow"])
        status, _, _ = self.request(
            body={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
            scheme="http",
        )
        self.assertEqual(400, status)

    def test_mcp_tool_call_emits_parented_privacy_safe_span(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mcp-traces.jsonl"
            tracer = Tracer(LocalExporter(path, enabled=True))
            trace = tracer.start("mcp-observability", task_id="mcp-observability-task")
            parent = trace.span("supervisor", phase="supervisor")
            arguments = {"limit": 5}
            principal = MCPPrincipal("operator", frozenset({"auren:tasks:read"}), projects=(str(self.root),))
            with bind_trace_context(trace, parent.span_id):
                result = self.service.call_tool("auren.list_tasks", arguments, principal)
            parent.finish({"tool_returned": True})
            tracer.end(trace)
            self.assertIsInstance(result, dict)
            tool_spans = [item for item in trace.spans if item.kind == "tool"]
            self.assertEqual(1, len(tool_spans))
            self.assertEqual(parent.span_id, tool_spans[0].parent_id)
            self.assertEqual("tool", tool_spans[0].phase)
            self.assertEqual("ok", tool_spans[0].status)
            exported = path.read_text(encoding="utf-8")
            self.assertNotIn("do-not-export", exported)
            self.assertNotIn(principal.subject, exported)
            self.assertIn("argument_digest", exported)
            self.assertIn("result_digest", exported)

    def test_mcp_tool_failure_emits_error_span_without_exception_text(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mcp-error-traces.jsonl"
            tracer = Tracer(LocalExporter(path, enabled=True))
            trace = tracer.start("mcp-observability-error")
            parent = trace.span("supervisor", phase="supervisor")
            with bind_trace_context(trace, parent.span_id):
                with self.assertRaises(PermissionError):
                    self.service.call_tool(
                        "auren.get_task", {"task_id": "private-task-value"},
                        MCPPrincipal("operator", frozenset({"auren:tasks:read"}), projects=(str(self.root),)),
                    )
            parent.finish({"tool_rejected": True})
            tracer.end(trace, status="error")
            tool_spans = [item for item in trace.spans if item.kind == "tool"]
            self.assertEqual(1, len(tool_spans))
            self.assertEqual("error", tool_spans[0].status)
            self.assertEqual("PermissionError", tool_spans[0].terminal_reason)
            exported = path.read_text(encoding="utf-8")
            self.assertNotIn("private-task-value", exported)

    def test_resource_uri_rejects_noncanonical_trailing_slash(self):
        with self.assertRaisesRegex(ValueError, "exact configured endpoint path"):
            AurenMCPService(
                self.runtime,
                project_root=self.root,
                token_verifier=StaticBearerTokenVerifier([{
                    "token": self.token, "subject": "operator",
                    "scopes": ["auren:tasks:read"], "projects": [str(self.root)],
                }]),
                resource_url="https://mcp.example.test/mcp/",
                authorization_server_url="https://identity.example.test/",
                allowed_hosts=("mcp.example.test",),
                require_https=True,
                control_store_path=self.root / "noncanonical-resource.sqlite3",
            )

    def test_path_specific_rfc9728_metadata_is_available(self):
        status, _, body = self.request(
            method="GET", path="/.well-known/oauth-protected-resource/mcp", body=None,
        )
        self.assertEqual(200, status)
        metadata = json.loads(body)
        self.assertEqual("https://mcp.example.test/mcp", metadata["resource"])
        self.assertEqual(["https://identity.example.test/"], metadata["authorization_servers"])
        self.assertEqual(
            "https://github.com/sourabhJainR/AUREN/blob/main/docs/REMOTE_MCP_PRIVACY.md",
            metadata["resource_policy_uri"],
        )

    def test_side_effecting_tool_cannot_be_invoked_as_notification(self):
        status, _, body = self.request(
            body={
                "jsonrpc": "2.0", "method": "tools/call",
                "params": {"name": "auren.submit_task", "arguments": {"task": "must not run"}},
            },
        )
        self.assertEqual(400, status)
        self.assertIn(b"requires a JSON-RPC request id", body)

    def test_notification_returns_202_without_json_body(self):
        status, _, body = self.request(
            body={"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}},
            extra_headers={"mcp-protocol-version": "2025-11-25"},
        )
        self.assertEqual(202, status)
        self.assertEqual(b"", body)

    def test_readiness_requires_the_durable_dispatcher(self):
        status, _, body = self.request(method="GET", path="/readyz", body=None)
        self.assertEqual(503, status)
        self.service.start()
        status, _, body = self.request(method="GET", path="/readyz", body=None)
        self.assertEqual(200, status)
        self.assertEqual({"status": "ok"}, json.loads(body))

    def test_start_runs_durable_recovery_polling_without_requests(self):
        observed = threading.Event()

        def poll(**kwargs):
            observed.set()
            return []

        with patch.object(self.service.controller, "resume_pending", side_effect=poll):
            self.service.start()
            self.assertTrue(observed.wait(timeout=2))
            self.assertTrue(self.service._execution_worker.is_alive())
            self.service.close()

    def test_host_allowlist_rejects_unapproved_port(self):
        status, _, _ = self.request(
            method="GET", path="/healthz", body=None,
            extra_headers={"host": "mcp.example.test:8443"},
        )
        self.assertEqual(400, status)

    def test_response_size_limit_is_enforced(self):
        self.service.max_response_bytes = 1024
        with patch.object(
            self.service, "_rpc",
            return_value={"jsonrpc": "2.0", "id": 1, "result": {"large": "x" * 2048}},
        ):
            status, _, body = self.request(
                body={"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {}},
            )
        self.assertEqual(413, status)
        self.assertIn(b"response exceeds configured size limit", body)

    def test_protected_resource_metadata_is_public_but_origin_checked(self):
        status, _, body = self.request(
            method="GET", path="/.well-known/oauth-protected-resource", body=None,
        )
        self.assertEqual(200, status)
        metadata = json.loads(body)
        self.assertEqual("https://mcp.example.test/mcp", metadata["resource"])
        self.assertEqual(["https://identity.example.test/"], metadata["authorization_servers"])


if __name__ == "__main__":
    unittest.main()
