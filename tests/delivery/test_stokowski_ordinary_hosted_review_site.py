import copy
from dataclasses import asdict, replace
from pathlib import Path
import unittest

from uif.handoff_store import Hold, digest
from uif.provider_pool import ProviderRoute
from uif.openrouter_catalogue import OpenRouterCatalogueReader
from uif.provider_catalogue_refresh import ProviderCatalogueRefresh
from uif.provider_discovery import NormalProviderDiscovery
from uif.stokowski_mixed_routing import MixedRoutingRelease
from uif.stokowski_ordinary_hosted_review_site import prepare_foo_hosted_reviews, render_review_unit, review_bindings
from uif.stokowski_ordinary_route_owner import OrdinaryRouteOwner


class HostedReviewSiteTests(unittest.TestCase):
    def setUp(self):
        self.route = ProviderRoute(
            "review-option", "openrouter", "opencode", "test/fixed-20300101:free",
            "a" * 64, "b" * 64, "c" * 64, "d" * 64, "test-workspace", "test-project",
            "maldous/uif", frozenset({"review"}),
        )
        self.config = {
            "schema": "uif.ordinary-openrouter-review/1",
            "encrypted_credential": "synthetic-recipient.cred",
            "routes": [{**asdict(self.route), "roles": ["review"]}],
        }

    def test_receiver_and_client_use_same_pinned_evidence(self):
        pin = digest(self.config)
        (binding,) = review_bindings(self.config, pin)
        self.assertEqual(binding.route, self.route)
        self.assertEqual(binding.source_sha256, digest({"schema": self.config["schema"],
                                                       "encrypted_credential": "synthetic-recipient.cred",
                                                       "route": self.config["routes"][0]}))
        unit = render_review_unit("/opt/uif-stokowski/example/runtime.zip", "e" * 64,
                                  self.config, pin).decode()
        self.assertIn(" -I -B -S -c ", unit)
        self.assertIn("e" * 64, unit)
        self.assertIn("LoadCredentialEncrypted=openrouter-api-key:/etc/credstore.encrypted/synthetic-recipient.cred", unit)
        self.assertIn("InaccessiblePaths=-/var/lib/uif-stokowski/native-core-workspaces", unit)
        self.assertNotIn("uif1374", unit)

    def test_multiple_exact_models_share_only_the_approved_recipient(self):
        (original,) = review_bindings(self.config, digest(self.config))
        second = {**self.config["routes"][0], "model": "other/fixed-20300202:free",
                  "route_id": "second", "adapter_route_sha256": "e" * 64}
        self.config["routes"].append(second)
        bindings = review_bindings(self.config, digest(self.config))
        self.assertEqual(len(bindings), 2)
        self.assertEqual(bindings[0], original)
        for key in ("credential_epoch_sha256", "account_sha256", "project_id", "workspace_id"):
            with self.subTest(key=key):
                changed = copy.deepcopy(self.config)
                changed["routes"][1][key] = "9" * 64
                with self.assertRaises(Hold):
                    review_bindings(changed, digest(changed))

    def test_current_base_keeps_configured_stages_and_uses_receivers_exact_route(self):
        owner = OrdinaryRouteOwner(Path("/var/lib/uif-stokowski/native-core-workspaces/uif"),
                                   self.route.workspace_id, self.route.project_id, "maldous/uif",
                                   "1" * 40, (), frozenset({"assess", "author", "publish"}))
        discovery = NormalProviderDiscovery((), clock=lambda: 1, interval=30, timeout=5)
        catalogue = OpenRouterCatalogueReader(clock=lambda: 1,
                                              planner=ProviderCatalogueRefresh("openrouter", 90))
        args = dict(config=self.config, config_sha256=digest(self.config), catalogue=catalogue,
                    max_prompt_bytes=60000)
        base = MixedRoutingRelease(discovery, owner)
        release = prepare_foo_hosted_reviews(base, **args)
        self.assertEqual(release.observe_owner.native_roles, owner.native_roles)
        self.assertEqual(release.observe_owner.routes, (self.route,))
        self.assertEqual(release.ordinary_hosted_reviews[0].enrollment,
                         review_bindings(self.config, digest(self.config))[0])
        self.assertEqual(base.observe_owner.routes, ())
        for other in (replace(owner, project_id="other"),
                      replace(owner, native_roles=owner.native_roles | {"review"})):
            with self.assertRaises(Hold):
                prepare_foo_hosted_reviews(replace(base, observe_owner=other), **args)

    def test_unapproved_or_unbounded_inputs_refused(self):
        with self.assertRaises(Hold):
            review_bindings(self.config, "f" * 64)
        for field, value in (("roles", ["author"]), ("model", "openrouter/free"),
                             ("provider", "codex"), ("model", "test/latest:free")):
            with self.subTest(field=field, value=value):
                changed = copy.deepcopy(self.config)
                changed["routes"][0][field] = value
                with self.assertRaises((Hold, ValueError)):
                    review_bindings(changed, digest(changed))
        for name in ("../elsewhere.cred", "key.cred\nExecStart=/bin/false"):
            changed = {**self.config, "encrypted_credential": name}
            with self.assertRaises(Hold):
                render_review_unit("/opt/uif-stokowski/example/runtime.zip", "e" * 64,
                                   changed, digest(changed))
