"""Offline join: approved writable original -> normal intake -> hosted selection.

Only enrolled storage, claim/context and Core scheduling are fixture ports.
Policy parsing, admission-leaf validation, sender/enrollment composition,
qualified discovery, work-shape restriction and mixed selection are real.
No owner socket is connected and no provider or publication effect is entered.
"""
from contextlib import contextmanager, nullcontext
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_writable_policy as policy_fixture
import test_stokowski_scoped_author_launcher as native_fixture
from uif.handoff_store import digest, wire
from uif.provider_discovery import NormalProviderDiscovery
from uif.provider_pool import ProviderRoute, RouteAvailability
from uif.stokowski_author_work_shape import ApprovedAuthorWorkShape, BOUNDED_TEXT_EDIT
from uif.stokowski_cloudflare.account_admission import FreeRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from uif.stokowski_foo_author_enrollment import bind_pinned_foo_author_site, render_foo_author_enrollment
from uif.stokowski_foo_author_owner_site import build_foo_author_attempt_inputs
from uif.stokowski_foo_author_roster_site import compose_foo_author_sender_ports
from uif.stokowski_foo_hosted_author_site import FooHostedAuthorOwner, hosted_author_release_ports
from uif.stokowski_mixed_routing import MixedRoutingRelease, bind_mixed_routing
from uif.stokowski_native_provider_runner import NativeStage, provider_pool_reserver
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_workers_ai_author import WorkersAIWritableSender, bind_workers_ai_text_editor


class JoinedAuthorTest(IsolatedAsyncioTestCase):
    async def test_reviewed_uif42_normal_start_selects_enrolled_author_without_stock(self):
        p = policy_fixture.FooWritablePolicyTest()
        p.setUp()
        native = native_fixture.ScopedAuthorLauncherTests()
        native.setUp()
        self.addCleanup(native.doCleanups)
        self.addCleanup(p.doCleanups)
        native.root, native.author = p.root, p.admission
        native.issue.id, native.issue.identifier, native.issue.state = p.hint.issue_id, "UIF-42", "Todo"
        native.publication.scope = lambda _: p.hint.scope_sha256
        native.lifecycle.managed_codex = None
        native.owner._slot_held = {p.hint.issue_id}
        stage = NativeStage(p.hint.issue_id, "UIF-42", "investigate", "author", 1, 0,
                            p.hint.scope_sha256, "workspace-write", p.admission.workspace)
        now = 100.0
        direct = FreeRoute("b" * 32, "@cf/openai/gpt-oss-20b", None, "e" * 64)
        key = p.assignment.scope.key
        route = ProviderRoute("uif42-author", "cloudflare", "workers-ai", direct.model,
            "c" * 64, digest({"account_id": direct.account_id}), "e" * 64,
            digest(asdict(direct)), key.workspace_id, key.project_id, "maldous/uif", frozenset({"author"}))
        enrollment = ProviderEnrollment(*(getattr(route, name) for name in (
            "provider", "client", "client_build_sha256", "account_sha256", "credential_epoch_sha256",
            "workspace_id", "project_id", "repository", "roles")))
        provider_effect = Mock(side_effect=AssertionError("No external provider effect in joined fixture"))
        sender = WorkersAIWritableSender(direct, route,
            datetime.fromtimestamp(now, timezone.utc) + timedelta(seconds=9), None, provider_effect,
            bind_workers_ai_text_editor(route, direct), AsyncMock(return_value=True), 1024)
        owner = FooHostedAuthorOwner(enrollment,
            AsyncMock(return_value=(QualifiedModel(route, route, 120),)),
            lambda evidence, request: RouteAvailability(evidence, request, "available", now, 120,
                "d" * 64, True, True, True), AsyncMock(return_value=sender),
            AsyncMock(return_value=True), lambda *_: route)
        senders = (hosted_author_release_ports(owner),)
        raw_leaf = wire({"schema": "uif.foo-writable-native-admission/1",
            "installation_sha256": p.installation, "decision_sha256": digest(p.approved.proof()),
            "admission": asdict(p.admission) | {"workspace": str(p.admission.workspace)}})
        with patch("uif.stokowski_foo_writable_policy.protected_record", return_value=p.envelope), \
             patch("uif.stokowski_foo_writable_policy._protected_directory", return_value=nullcontext(10)), \
             patch("uif.stokowski_foo_writable_policy._read_record_at", return_value=raw_leaf):
            inputs = build_foo_author_attempt_inputs(policy_path=Path("/etc/fixture-author.json"),
                policy_sha256=digest(p.envelope), installation_sha256=p.installation,
                admission_root=p.leaf_root, workspace_root=p.root, journal_root=Path("/fixture/journal"),
                native_uid=1000, observe_source=p.source, senders=senders)
            self.assertEqual(inputs["read_control_decision"]("UIF", p.hint.issue_id,
                p.hint.scope_sha256), p.admission)
            manifest = render_foo_author_enrollment(installation_sha256=p.installation,
                release_sha256="f" * 64, senders=inputs["senders"])
            # Exercise producer and consumer agreement before using the sender.
            bind_pinned_foo_author_site(manifest=manifest, manifest_sha256=sha256(manifest).hexdigest(),
                installation_sha256=p.installation, release_sha256="f" * 64, **inputs)
            roster = QualifiedModelRoster(clock=lambda: now)
            approval = ApprovedAuthorWorkShape(stage, p.assignment.source.head, BOUNDED_TEXT_EDIT,
                                               p.admission.approved_paths, "src/owned.py")
            route_owner = OrdinaryRouteOwner(p.root, key.workspace_id, key.project_id,
                "maldous/uif", p.assignment.source.head, (), read_author_work_shape=lambda *_: approval)
            base = MixedRoutingRelease(NormalProviderDiscovery((), clock=lambda: now, interval=10, timeout=5),
                route_owner, model_roster=roster,
                authorize_dynamic_routes=AsyncMock(side_effect=lambda _, stage, routes: routes))
            prepare, _ = compose_foo_author_sender_ports(inputs["senders"])
            release = prepare(base, native.publication)
            self.assertEqual(await release.discovery.diagnostics[-1].read(), {"qualified_models": 1})
            publication = SimpleNamespace(
                _open_scoped_directory=Mock(return_value=10),
                _read_regular_bytes=Mock(side_effect=FileNotFoundError),
                _read_working_source=Mock(return_value={"phase": "prepared", "issue_id": stage.issue_id,
                    "scope_sha256": stage.scope_sha256, "run": 1, "selection": {
                        "repo": "maldous/uif", "ref": "refs/heads/develop", "commit": p.assignment.source.head}}))
            native.orchestration.Orchestrator._prepare_working_source = AsyncMock()
            native.orchestration.run_turn = AsyncMock()
            with patch("uif.stokowski_dynamic_roster.install_provider_roster") as install:
                bind_mixed_routing(release)(native.orchestration, publication)
            _, _, _, observe, reserve, configured = install.call_args.args
            pick = provider_pool_reserver(observe, reserve, configured)
            selected = []

            async def worker(owner, issue, attempt):
                with patch("uif.stokowski_ordinary_route_owner.os.close"):
                    selected.append(await pick(stage))

            native.orchestration.Orchestrator._run_worker = worker
            native.admit = inputs["read_control_decision"]

            @contextmanager
            def claim_context(owner, issue, admission):
                self.assertEqual(admission, p.admission)
                self.assertEqual(issue.id, p.hint.issue_id)
                native.events.append("enrolled-binding")
                native.lifecycle.current.return_value = object()
                yield

            native.bind = claim_context
            original_states = native.owner._states_for

            def states(issue):
                value = original_states(issue)
                value["investigate"].runner = "configured"
                value["investigate"].permission_mode = "workspace-write"
                return value

            native.owner._states_for = states
            native.authorize = native.mount(assess_only=False)
            self.assertTrue(native.owner._is_eligible(native.issue))
            self.assertEqual(native.owner._dispatch(native.issue), "registered")
            await native.owner._tasks[native.issue.id]
            self.assertEqual(len(selected), 1)
            self.assertEqual(selected[0].selected_route, route)
            self.assertEqual(selected[0].stage, stage)
            self.assertEqual(native.events, ["enrolled-binding", "native-dispatch"])
            provider_effect.assert_not_called()
            native.lifecycle.assess_only_admission.assert_not_called()
            native.defaults[1].assert_not_called()
