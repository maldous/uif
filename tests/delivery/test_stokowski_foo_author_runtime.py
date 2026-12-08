from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.provider_discovery import NormalProviderDiscovery
from uif.stokowski_foo_author_runtime import FooAuthorRuntimePorts, FooAuthorStartup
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

    def test_failed_mixed_install_keeps_scoped_admission_unavailable(self):
        with patch("uif.stokowski_foo_author_runtime.bind_mixed_routing", side_effect=ValueError):
            with self.assertRaises(ValueError):
                self.runtime.install_roster(self.base, object(), object())
        self.assertIsNone(self.runtime.launcher_ports()["author_admission"]("UIF", "issue", "scope"))
        self.admission.assert_not_called()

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

    def test_no_mount_for_only_diagnostics_or_incomplete_ports(self):
        self.prepare.return_value = self.base
        with self.assertRaises(ValueError):
            self.runtime.prepare_roster(self.base, object())
        with self.assertRaises(ValueError):
            FooAuthorRuntimePorts(self.admission, self.bind, Mock(), self.prepare, self.lifecycle)
