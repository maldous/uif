from dataclasses import asdict, replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.native_model_adapter import UnconfirmedTurn
from uif.provider_pool import ProviderRoute
from uif.stokowski_foo_openrouter_owner import EnrolledOpenRouterOwner, assemble_openrouter_owner
from uif.stokowski_foo_openrouter_relay import serve_isolated_author_relay
from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
from uif.stokowski_trial_author_transport import OrdinaryAuthorEndpoint
from uif.stokowski_trial_core_binding import OrdinaryCoreAuthorScope
from uif.stokowski_trial_foo_site import select_ordinary_foo_site
from uif.stokowski_trial_openrouter_readback import KEY_SHA256
from uif.stokowski_trial_original import ORDINARY_FIELD


class FooOpenRouterOwnerTests(TestCase):
    def setUp(self):
        issue = "00000000-0000-4000-8000-000000000004"
        identifier = "UIF-1386"
        workspace = Path("/var/lib/uif-stokowski/native-core-workspaces/uif") / identifier
        pin = "a" * 64
        target = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author") / issue / "owner.sock",
                                        0, 1000, issue, pin)
        self.route = ProviderRoute(
            "route", "openrouter", "opencode", "vendor/model-20261201:free",
            "1" * 64, "2" * 64, KEY_SHA256, "3" * 64,
            "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002",
            "maldous/uif", frozenset({"author"}),
        )
        self.scope = OrdinaryCoreAuthorScope(workspace, issue, identifier, pin, self.route.route_id,
                                            ("src/file.py",), 1000, self.route)
        self.offer = ExactOpenRouterOffer(self.route.model, "vendor/model-20261201", "Vendor", "vendor",
                                          "endpoint", "author", "b" * 64, 20.0, 30.0)
        self.publication = object()
        self.launch = Mock()
        self.bind = Mock(return_value=self.launch)
        self.account = Mock()
        self.valid = EnrolledOpenRouterOwner(self.scope, self.bind, self.account)
        self.resolve = Mock(return_value=self.valid)
        self.factory = assemble_openrouter_owner(endpoint=target, workspace=workspace,
                                               publication=self.publication,
                                               resolve_enrolled_owner=self.resolve)

    def test_protected_receiver_composes_only_after_retained_route_selection(self):
        self.resolve.assert_not_called()
        self.bind.assert_not_called()
        retained = {ORDINARY_FIELD: dict(
            issue_id=self.scope.issue_id, identifier=self.scope.identifier, workspace=str(self.scope.workspace),
            scope=self.scope.scope_sha256, disposition="unresolved", intent=dict(
                role="author", route_id=self.route.route_id, client=self.route.client, model=self.route.model,
                selected_route={**asdict(self.route), "roles": ["author"]}, openrouter_offer=asdict(self.offer),
            ),
        )}
        prefix = "uif.stokowski_trial_foo_site"
        with (patch(prefix + ".os.geteuid", return_value=0),
              patch(prefix + "._protected_directory"),
              patch(prefix + ".read_settlement", return_value=retained)):
            owner = select_ordinary_foo_site(self.factory, self.publication).ordinary_owner
            self.assertIs(owner.launch, self.launch)
            self.assertIs(owner.read_account, self.account)
            self.resolve.assert_called_once_with(self.route, self.offer)
            self.bind.assert_called_once_with(scope=self.scope, publication=self.publication,
                                              serve_relay=serve_isolated_author_relay)
            retained[ORDINARY_FIELD]["scope"] = "c" * 64
            with self.assertRaises(UnconfirmedTurn):
                select_ordinary_foo_site(self.factory, self.publication)
            self.assertEqual(self.resolve.call_count, 1)
        self.launch.assert_not_called()
        self.account.assert_not_called()

    def test_missing_wrong_scope_or_unbound_owner_stays_unavailable(self):
        for invalid in (None, replace(self.valid, scope=replace(self.scope, scope_sha256="9" * 64)),
                        replace(self.valid, bind_supervisor=None), replace(self.valid, read_account=None)):
            with self.subTest(invalid=invalid):
                self.resolve.return_value = invalid
                self.assertIsNone(self.factory.resolve_owner(self.route, self.offer))
        self.bind.assert_not_called()
        self.resolve.return_value = self.valid
        self.bind.return_value = None
        self.assertIsNone(self.factory.resolve_owner(self.route, self.offer))
        self.launch.assert_not_called()
