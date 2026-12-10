from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.provider_pool import ProviderRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment
from uif.stokowski_foo_author_roster_site import (
    FooAuthorSenderPorts, build_enrolled_foo_author_roster_ports, compose_foo_author_sender_ports,
)
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission


class FooAuthorRosterSiteTest(TestCase):
    @staticmethod
    def enrolled(provider, client, key="a"):
        enrollment = ProviderEnrollment(provider, client, "b" * 64, key * 64, "c" * 64,
                                        "ws", "project", "maldous/uif", frozenset({"author"}))
        route = ProviderRoute(provider + "-route", provider, client, "model", "b" * 64,
                              key * 64, "c" * 64, "d" * 64, "ws", "project", "maldous/uif",
                              frozenset({"author"}))
        return FooAuthorSenderPorts(enrollment, Mock(side_effect=lambda base, _: base),
                                    Mock(return_value=route)), route

    def setUp(self):
        key = SimpleNamespace(workspace_id="ws", project_id="project")
        assignment = SimpleNamespace(scope=SimpleNamespace(key=key),
                                     source=SimpleNamespace(repository="maldous/uif"))
        workspace = Path("/native/UIF-42")
        self.admission = WritableNativeAuthorAdmission("UIF", "UIF-42", assignment, workspace,
                                                        (1, 2), ("source.py",), "a" * 64)
        self.owner = OrdinaryRouteOwner(workspace.parent, "ws", "project", "maldous/uif", "a" * 40, ())
        self.base = MixedRoutingRelease(Mock(), self.owner)
        self.workers, self.workers_route = self.enrolled("cloudflare", "hosted")
        self.responses, self.responses_route = self.enrolled("openai-responses", "responses")
        self.receipt = {"route_id": self.workers_route.route_id, "client": "hosted",
                        "model": self.workers_route.model, "role": "author"}

    def test_preserves_one_release_and_uses_exact_provider_terminal(self):
        prepare, resolve = compose_foo_author_sender_ports((self.workers, self.responses))
        publication = object()
        self.assertIs(prepare(self.base, publication), self.base)
        self.workers.prepare_release.assert_called_once_with(self.base, publication)
        self.responses.prepare_release.assert_called_once_with(self.base, publication)
        self.workers.read_terminal_route.assert_not_called()
        self.responses.read_terminal_route.assert_not_called()
        self.assertIs(resolve(self.admission, self.receipt), self.workers_route)
        self.responses.read_terminal_route.assert_not_called()
        response = self.receipt | {"route_id": self.responses_route.route_id, "client": "responses"}
        self.assertIs(resolve(self.admission, response), self.responses_route)

    def test_wrong_account_model_role_and_scope_do_not_resolve(self):
        _, resolve = compose_foo_author_sender_ports((self.workers,))
        for forged in ({"account_sha256": "f" * 64}, {"credential_epoch_sha256": "e" * 64},
                       {"model": "other"}, {"roles": frozenset({"assess"})}, {"project_id": "other"}):
            self.workers.read_terminal_route.return_value = replace(self.workers_route, **forged)
            self.assertIsNone(resolve(self.admission, self.receipt))
        self.workers.read_terminal_route.reset_mock()
        self.assertIsNone(resolve(self.admission, self.receipt | {"role": "review"}))
        self.workers.read_terminal_route.assert_not_called()

    def test_same_client_requires_single_exact_retained_answer(self):
        second, route = self.enrolled("openai-responses", "hosted", "e")
        _, resolve = compose_foo_author_sender_ports((self.workers, second))
        second.read_terminal_route.return_value = None
        self.assertIs(resolve(self.admission, self.receipt), self.workers_route)
        second.read_terminal_route.return_value = replace(route, route_id=self.receipt["route_id"])
        self.assertIsNone(resolve(self.admission, self.receipt))
        self.workers.read_terminal_route.return_value = None
        self.assertIs(resolve(self.admission, self.receipt), second.read_terminal_route.return_value)

    def test_invalid_owner_scope_refuses_before_changing_any_release(self):
        other = replace(self.responses, enrollment=replace(self.responses.enrollment, project_id="other"))
        prepare, _ = compose_foo_author_sender_ports((self.workers, other))
        with self.assertRaises(ValueError):
            prepare(self.base, object())
        self.workers.prepare_release.assert_not_called()
        self.responses.prepare_release.assert_not_called()
        with self.assertRaises(ValueError):
            compose_foo_author_sender_ports((self.workers, self.workers))

    @patch("uif.stokowski_foo_author_roster_site.build_enrolled_foo_author_ports")
    def test_single_native_composition_carries_existing_protected_callbacks(self, build):
        shared = dict(composition=object(), installation_sha256="e"*64, release_sha256="f"*64,
                      read_control_decision=Mock(), observe_workspace=Mock())
        outcome = build_enrolled_foo_author_roster_ports(senders=(self.workers, self.responses), **shared)
        self.assertIs(outcome, build.return_value)
        kwargs = build.call_args.kwargs
        self.assertTrue(all(kwargs[key] is value for key, value in shared.items()))
        self.assertIs(kwargs["resolve_terminal_route"](self.admission, self.receipt), self.workers_route)
