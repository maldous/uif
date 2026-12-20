import asyncio
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
import sys
from unittest.mock import AsyncMock, Mock, patch

from uif.provider_discovery import NormalProviderDiscovery
from uif.stokowski_dynamic_roster import EnrolledModelSource, ProviderEnrollment, QualifiedModelRoster
from uif.stokowski_foo_author_runtime import (
    FooAuthorRuntimePorts, FooAuthorStartup, FooPreparedAuthorReservation,
)
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class FooAuthorRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.owner = OrdinaryRouteOwner(Path("/var/lib/uif-stokowski/native-core-workspaces/uif"),
                                        "workspace", "project", "maldous/uif", "a" * 40, ())
        self.base = MixedRoutingRelease(
            NormalProviderDiscovery((), clock=lambda: 0, interval=30, timeout=5), self.owner,
        )
        self.resolver = AsyncMock()
        self.bound = replace(self.base, ordinary_author_resolver=self.resolver)
        self.admission = Mock()
        self.bind = Mock()
        self.settle = AsyncMock()
        self.prepare = Mock(return_value=self.bound)
        self.lifecycle = Mock(side_effect=lambda owner: nullcontext())
        self.runtime = FooAuthorStartup(FooAuthorRuntimePorts(
            self.admission, self.bind, self.settle, self.prepare, self.lifecycle,
        ))

    def test_mount_joins_same_release_and_native_callback_only_after_install(self):
        ports = self.runtime.launcher_ports()
        self.assertIsNone(ports["author_admission"]("UIF", "issue", "scope"))
        self.admission.assert_not_called()
        self.assertIs(ports["bind_author_dispatch"], self.bind)
        self.assertIs(ports["settle_author_dispatch"], self.settle)
        orchestrator, publication = object(), object()
        with patch("uif.stokowski_foo_author_runtime.bind_mixed_routing") as binder:
            self.assertIs(self.runtime.install_roster(self.base, orchestrator, publication), self.bound)
            binder.assert_called_once_with(self.bound)
            binder.return_value.assert_called_once_with(orchestrator, publication)
            with self.assertRaises(ValueError):
                self.runtime.install_roster(self.base, orchestrator, publication)
        self.prepare.assert_called_once_with(self.base, publication)
        self.assertIsNone(ports["author_admission"]("UIF", "issue", "scope"))
        owner = SimpleNamespace(project_name="UIF")
        with self.runtime.owner_running(owner):
            self.assertIs(ports["author_admission"]("UIF", "issue", "scope"), self.admission.return_value)
        self.assertIsNone(ports["author_admission"]("UIF", "issue", "scope"))
        self.lifecycle.assert_called_once_with(owner)
        self.admission.assert_called_once_with("UIF", "issue", "scope")
        self.settle.assert_not_awaited()

    def test_scoped_permission_installer_runs_after_normal_roster_and_before_admission_is_armed(self):
        events = []
        def permission(orchestration, publication, prepared):
            self.assertFalse(self.runtime._roster_mounted)
            self.assertIs(prepared, self.bound)
            events.append('permission')
        self.runtime = FooAuthorStartup(replace(self.runtime._ports, install_permission=permission))
        with patch('uif.stokowski_foo_author_runtime.bind_mixed_routing') as binder:
            binder.return_value.side_effect = lambda *args: events.append('normal-roster')
            self.runtime.install_roster(self.base, object(), object())
        self.assertEqual(events, ['normal-roster', 'permission'])
        self.assertTrue(self.runtime._roster_mounted)

    def test_failed_mixed_install_keeps_scoped_admission_unavailable(self):
        permission = Mock()
        self.runtime = FooAuthorStartup(replace(self.runtime._ports, install_permission=permission))
        with patch("uif.stokowski_foo_author_runtime.bind_mixed_routing", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.runtime.install_roster(self.base, object(), object())
        self.assertIsNone(self.runtime.launcher_ports()["author_admission"]("UIF", "issue", "scope"))
        self.admission.assert_not_called()
        permission.assert_not_called()

    def test_invalid_author_preparation_preserves_existing_assess_without_new_admission(self):
        self.prepare.return_value = self.base
        orchestrator, publication = object(), object()
        with patch("uif.stokowski_foo_author_runtime.bind_mixed_routing") as binder:
            self.assertIs(self.runtime.install_roster(
                self.base, orchestrator, publication, preserve_assess=True,
            ), self.base)
            binder.assert_called_once_with(self.base)
            binder.return_value.assert_called_once_with(orchestrator, publication)
        self.assertIsNone(self.runtime.launcher_ports()["author_admission"]("UIF", "issue", "scope"))
        self.admission.assert_not_called()

    def test_refuses_change_to_review_or_replacement_of_owning_workspace(self):
        self.prepare.return_value = replace(self.bound, guarded_review=object())
        with self.assertRaises(ValueError):
            self.runtime.prepare_roster(self.base, object())
        self.prepare.return_value = replace(self.bound, observe_owner=replace(self.owner, project_id="foreign"))
        with self.assertRaises(ValueError):
            self.runtime.prepare_roster(self.base, object())

    def test_dynamic_author_source_is_a_protected_sender_without_static_route(self):
        roster = QualifiedModelRoster(clock=lambda: 0)
        base = replace(self.base, model_roster=roster)
        provision = ProviderEnrollment("cloudflare", "hosted", "a"*64, "b"*64, "c"*64,
                                       "workspace", "project", "maldous/uif", frozenset({"author"}))
        source = EnrolledModelSource(provision, Mock(), None, AsyncMock())

        def enroll(current, publication):
            roster.bind_source(source)
            return current

        self.prepare.side_effect = enroll
        self.assertIs(self.runtime.prepare_roster(base, object()), base)
        self.assertEqual(roster.enrolled_sources(), (source,))
        self.assertEqual(roster._current(), {})
        source.reserve.assert_not_awaited()

    def test_dynamic_source_from_another_project_or_assess_cannot_arm_author(self):
        for key, value in (("project_id", "foreign"), ("roles", frozenset({"assess"}))):
            roster = QualifiedModelRoster(clock=lambda: 0)
            base = replace(self.base, model_roster=roster)
            provision = ProviderEnrollment("cloudflare", "hosted", "a"*64, "b"*64, "c"*64,
                                           "workspace", "project", "maldous/uif", frozenset({"author"}))
            source = EnrolledModelSource(replace(provision, **{key: value}), Mock(), None, AsyncMock())

            def enroll(current, publication):
                roster.bind_source(source)
                return current

            self.prepare.side_effect = enroll
            with self.assertRaisesRegex(ValueError, "protected roster enrollment"):
                self.runtime.prepare_roster(base, object())
            self.assertEqual(roster.enrolled_sources(), ())
            source.reserve.assert_not_awaited()

    def test_prepared_responses_uses_only_the_running_scoped_owner(self):
        roster = QualifiedModelRoster(clock=lambda: 0)
        base = replace(self.base, model_roster=roster)
        enrollment = ProviderEnrollment(
            "openai-responses", "responses", "a"*64, "b"*64, "c"*64,
            "workspace", "project", "maldous/uif", frozenset({"author"}),
        )
        quote = AsyncMock(return_value=NotImplemented)
        expected = FooPreparedAuthorReservation(enrollment, quote)
        runtime = FooAuthorStartup(replace(self.runtime._ports, prepared_author=expected))
        terminal = EnrolledModelSource(enrollment, Mock(), None, AsyncMock())

        def enroll(current, publication):
            roster.bind_source(terminal)
            return current

        self.prepare.side_effect = enroll
        with patch("uif.stokowski_foo_author_runtime.bind_mixed_routing"):
            self.assertIs(runtime.install_roster(base, object(), object()), base)
        stage = SimpleNamespace(workspace=self.owner.workspace_root / "approved-workspace")
        outside = SimpleNamespace(workspace=Path("/var/lib/another-project/item"))
        self.assertIsNone(asyncio.run(roster._prepared_author(stage, "ask", None, None)))
        with runtime.owner_running(SimpleNamespace(project_name="UIF")):
            self.assertIs(asyncio.run(roster._prepared_author(outside, "ask", None, None)), NotImplemented)
            quote.assert_not_awaited()
            self.assertIs(asyncio.run(roster._prepared_author(stage, "ask", None, None)), NotImplemented)
        quote.assert_awaited_once_with(stage, "ask", None, None)

    def test_quote_reserver_without_new_matching_enrollment_preserves_assess(self):
        roster = QualifiedModelRoster(clock=lambda: 0)
        base = replace(self.base, model_roster=roster)
        enrollment = ProviderEnrollment(
            "openai-responses", "responses", "a"*64, "b"*64, "c"*64,
            "workspace", "project", "maldous/uif", frozenset({"author"}),
        )
        quote = AsyncMock()
        runtime = FooAuthorStartup(replace(
            self.runtime._ports, prepared_author=FooPreparedAuthorReservation(enrollment, quote),
        ))
        self.prepare.return_value = replace(base, ordinary_author_resolver=self.resolver)
        with patch("uif.stokowski_foo_author_runtime.bind_mixed_routing") as binder:
            self.assertIs(runtime.install_roster(base, object(), object(), preserve_assess=True), base)
            binder.assert_called_once_with(base)
        self.assertIsNone(roster._prepared_author)
        quote.assert_not_awaited()

    def test_no_mount_for_only_diagnostics_or_incomplete_ports(self):
        self.prepare.return_value = self.base
        with self.assertRaises(ValueError):
            self.runtime.prepare_roster(self.base, object())
        with self.assertRaises(ValueError):
            FooAuthorRuntimePorts(self.admission, self.bind, Mock(), self.prepare, self.lifecycle)


class EnrolledFooAuthorFactoryTests(unittest.TestCase):
    def setup_composition(self):
        from uif.stokowski_cloudflare.native_composition import NativeComposition
        from uif.stokowski_cloudflare.remote_authority import RemoteAuthority, UnixAuthorityTransport

        remote = object.__new__(RemoteAuthority)
        remote.identity = object()
        remote.transport = UnixAuthorityTransport(
            "/run/uif-local-authority-candidate/native.sock", peer_uid=0, directory_uid=0,
        )
        return NativeComposition(remote, Path("/opt/uif-stokowski/enrolled-foo/native.json"))

    def test_real_factory_uses_one_release_pin_and_exact_readers_without_starting(self):
        from uif.stokowski_foo_author_runtime import build_enrolled_foo_author_ports
        from uif.stokowski_writable_author_runtime import WritableAuthorRuntime

        composition = self.setup_composition()
        decision, workspace, terminal, prepare = (Mock() for _ in range(4))
        retained_workspace = Mock()
        release, installation = "a" * 64, "b" * 64
        mount_name = "uif.stokowski_cloudflare.author_terminal_lifecycle.mount_foo_native_author_observers"
        reader_name = "uif.stokowski_cloudflare.author_terminal_lifecycle.bind_foo_native_author_completion_reader"
        runtime_name = "uif.stokowski_writable_author_runtime.bind_writable_author_runtime"
        admission_name = "uif.stokowski_writable_native_admission.bind_native_author_admission"
        with (
            patch(mount_name) as mount,
            patch(reader_name) as reader,
            patch(runtime_name, return_value=WritableAuthorRuntime(
                Mock(), AsyncMock(), Mock(), Mock(), Mock(),
            )) as runtime,
            patch(admission_name) as preclaim,
        ):
            ports = build_enrolled_foo_author_ports(
                composition=composition, installation_sha256=installation,
                release_sha256=release, read_control_decision=decision,
                observe_workspace=workspace, resolve_terminal_route=terminal, prepare_release=prepare,
                observe_retained_workspace=retained_workspace,
            )
            self.assertIsInstance(ports, FooAuthorRuntimePorts)
            preclaim.assert_called_once_with(
                workspace_root=Path("/var/lib/uif-stokowski/native-core-workspaces/uif"),
                native_uid=1000, native_identity=composition.remote.identity,
                installation_sha256=installation, read_control_decision=decision,
                observe_grant=composition.remote.observe_native_assignment, observe_workspace=workspace,
            )
            reader.assert_called_once_with(release_sha256=release)
            runtime.assert_called_once_with(
                composition=composition, native_uid=1000, read_admission=preclaim.return_value,
                observe_workspace=retained_workspace, resolve_terminal_route=terminal,
                read_control_completion=reader.return_value, read_retained_decision=decision,
                read_reclaimed_admission=None,
            )
            self.assertIs(ports.prepare_release, prepare)
            self.assertIs(ports.bind_dispatch, runtime.return_value.bind_author_dispatch)
            self.assertIs(ports.settle_dispatch, runtime.return_value.settle_author_dispatch)
            self.assertIs(composition._writable_author_runtime, runtime.return_value)
            self.assertIs(ports.read_admission, runtime.return_value.read_dispatch_admission)
            permission = Mock(return_value=True)
            prepared = SimpleNamespace(native_stage_policies={'investigate': object()},
                                       native_managed_projects=frozenset({'UIF'}))
            with patch.dict(sys.modules, {'uif.stokowski_scoped_author_permission':
                    SimpleNamespace(install_scoped_author_permission=permission)}), patch(
                        'uif.stokowski_normal_candidate_checkpoint.install_stock_author_original_retention') as retain:
                ports.install_permission('actual-orchestration', 'actual-publication', prepared)
                retain.assert_called_once_with('actual-orchestration', 'actual-publication', composition)
            permission.assert_called_once_with('actual-orchestration', 'actual-publication',
                composition=composition, stage_policies=prepared.native_stage_policies,
                managed_projects=prepared.native_managed_projects)
            mount.assert_not_called()
            for callback in (decision, workspace, terminal, prepare):
                callback.assert_not_called()
            owner = object()
            self.assertIs(ports.owner_lifecycle(owner), mount.return_value)
            mount.assert_called_once_with(
                composition=composition, owner=owner, author_runtime=runtime.return_value,
                resolve_terminal_route=terminal, release_sha256=release,
            )

    def test_refuses_foreign_transport_or_missing_protected_reader(self):
        from uif.stokowski_foo_author_runtime import build_enrolled_foo_author_ports

        args = dict(composition=self.setup_composition(), installation_sha256="b" * 64,
                    release_sha256="a" * 64, read_control_decision=Mock(),
                    observe_workspace=Mock(), resolve_terminal_route=Mock(), prepare_release=Mock())
        with self.assertRaisesRegex(ValueError, "exact site readers"):
            build_enrolled_foo_author_ports(**{**args, "observe_workspace": None})
        args["composition"].remote.transport._unix_path = Path("/run/different/native.sock")
        with self.assertRaisesRegex(ValueError, "Native authority socket"):
            build_enrolled_foo_author_ports(**args)
