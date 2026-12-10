from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from uif.native_model_adapter import OpenCodeProcess
from uif.stokowski_trial_author_owner import TrialAuthorSource, bind_trial_author_owner
from uif.stokowski_trial_author_systemd import TrialAuthorSystemd
from uif.stokowski_trial_author_transport import TrialAuthorEndpoint, TrialAuthorOriginal
from uif.stokowski_trial_core_binding import CoreAuthorWorkspace
from uif.stokowski_trial_foo_site import FooTrialSite, bind_foo_trial_site


class FooTrialSiteTests(unittest.TestCase):
    def test_reopened_site_retains_no_start_and_does_not_launch_again(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            endpoint = TrialAuthorEndpoint(root / "author.sock", 0, 1000, "issue", "a" * 64)
            workspace = CoreAuthorWorkspace(root / "checkout", "issue", "FIX-1", "a" * 64,
                                            "free", "b" * 40, (("file.md", None),))
            original = TrialAuthorOriginal("issue", "a" * 64, 1, 0, "c" * 32)
            systemd = TrialAuthorSystemd(root / "worker", "1" * 64, root / "secret", 30,
                                       ((root / "config", "2" * 64), (root / "zip", "3" * 64)))
            site = FooTrialSite(endpoint, workspace, systemd, root / "receipts")
            site.receipt_directory.mkdir(mode=0o700)
            refusal = OpenCodeProcess(False, None, "", "fixture refusal")
            launch = Mock(return_value=refusal)
            publication = object()

            def bind_receiver(_endpoint, _workspace, _publication, owner, *, read_account=None, verify_before_adopt=None):
                resolve = bind_trial_author_owner(owner)
                return lambda packet: resolve(*packet)

            prefix = "uif.stokowski_trial_foo_site"
            with (
                patch(prefix + ".os.geteuid", return_value=0),
                patch(prefix + "._protected_directory"),
                patch(prefix + ".bind_trial_author_systemd", return_value=launch),
                patch(prefix + ".bind_core_trial_receiver", side_effect=bind_receiver),
                patch(prefix + ".read_core_author_reservation",
                      return_value=TrialAuthorSource(workspace.source_commit, workspace.preimages)),
                patch(prefix + ".os.fstat", return_value=SimpleNamespace(
                    st_uid=0, st_mode=0o100600, st_nlink=1)),
            ):
                receiver = bind_foo_trial_site(site, publication)
                self.assertEqual(receiver(("run", original, "fixture prompt")), refusal)
                self.assertEqual(receiver(("run", original, "fixture prompt")), refusal)
                restarted = bind_foo_trial_site(site, publication)
                self.assertEqual(restarted(("status", original, None)), refusal)
                with self.assertRaises(ValueError):
                    bind_foo_trial_site(replace(site, systemd=replace(systemd, release_artifacts=())),
                                        publication)
            launch.assert_called_once()

    def test_ordinary_receiver_uses_only_its_pinned_isolated_owner(self):
        from dataclasses import asdict
        from uif.native_model_adapter import UnconfirmedTurn
        from uif.provider_pool import ProviderRoute
        from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
        from uif.stokowski_trial_author_transport import OrdinaryAuthorEndpoint
        from uif.stokowski_trial_core_binding import OrdinaryCoreAuthorScope
        from uif.stokowski_trial_foo_site import OrdinaryAuthorOwner
        from uif.stokowski_trial_openrouter_readback import KEY_SHA256

        issue = "00000000-0000-4000-8000-000000000004"
        scope_digest = "a" * 64
        route = ProviderRoute(
            "free", "openrouter", "opencode", "vendor/model-20261201:free",
            "1" * 64, "2" * 64, KEY_SHA256, "3" * 64,
            "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002",
            "maldous/uif", frozenset({"author"}),
        )
        scope = OrdinaryCoreAuthorScope(
            Path("/var/lib/uif-stokowski/native-core-workspaces/uif/UIF-1359"),
            issue, "UIF-1359", scope_digest, "free", ("src/owned.py",), 1000, route,
        )
        endpoint = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author") / issue / "owner.sock",
                                          0, 1000, issue, scope_digest)
        terminal = object()
        callbacks = OrdinaryAuthorOwner(scope, Mock(return_value=terminal), Mock())
        site = FooTrialSite(endpoint, scope, None, Path("/var/lib/uif-ordinary-author") / issue / "receipts",
                            ordinary_owner=callbacks)
        original = TrialAuthorOriginal(issue, scope_digest, 1, 0, "c" * 32)
        source = TrialAuthorSource("b" * 40, (("src/owned.py", None),))
        offer = ExactOpenRouterOffer(route.model, route.model.removesuffix(":free"), "Vendor", "vendor",
                                     "endpoint", "author", "e" * 64, 10., 25.)
        pinned = {"invocation": original.invocation, "route_id": route.route_id, "role": "author",
                  "openrouter_offer": asdict(offer)}
        prefix = "uif.stokowski_trial_foo_site"
        with (
            patch(prefix + ".os.geteuid", return_value=0),
            patch(prefix + "._protected_directory"),
            patch(prefix + ".bind_trial_author_systemd") as legacy,
            patch(prefix + ".bind_trial_account_systemd") as legacy_account,
            patch(prefix + ".bind_core_trial_receiver") as receiver,
            patch(prefix + ".read_settlement", return_value={"provider_intent": pinned}),
        ):
            bind_foo_trial_site(site, object())
            owner = receiver.call_args.args[3]
            self.assertIs(receiver.call_args.kwargs["read_account"], callbacks.read_account)
            self.assertTrue(callable(receiver.call_args.kwargs["verify_before_adopt"]))
            self.assertIs(owner.launch(original, source, "current prompt"), terminal)
            callbacks.launch.assert_called_once_with(original, source, "current prompt", offer=asdict(offer))
            pinned["route_id"] = "wrong"
            with self.assertRaises(UnconfirmedTurn):
                owner.launch(original, source, "current prompt")
            callbacks.launch.assert_called_once()
            with self.assertRaises(ValueError):
                bind_foo_trial_site(replace(site, ordinary_owner=None), object())
            with self.assertRaises(ValueError):
                bind_foo_trial_site(replace(site, endpoint=replace(endpoint, scope_sha256="f" * 64)), object())
            legacy.assert_not_called()
            legacy_account.assert_not_called()

    def test_dormant_units_and_argument_free_receiver_pin_exact_inputs(self):
        from uif.stokowski_trial_foo_site import render_foo_trial_receiver, render_foo_trial_units

        units = render_foo_trial_units(
            socket_path=Path("/run/uif1374-protected-author/author.sock"),
            receiver=Path("/opt/uif-stokowski/receiver.py"), group="user",
        )
        socket = units["uif1374-protected-author.socket"]
        service = units["uif1374-protected-author@.service"]
        self.assertIn("Accept=yes\n", socket)
        self.assertIn("SocketGroup=user\nSocketMode=0660", socket)
        self.assertNotIn("[Install]", socket + service)
        self.assertIn("ExecStart=/usr/bin/python3 -I -B /opt/uif-stokowski/receiver.py", service)
        raw = render_foo_trial_receiver(
            configuration=Path("/opt/config.py"), configuration_sha256="a" * 64,
            package=Path("/opt/receiver.zip"), package_sha256="b" * 64,
            publication_source=Path("/opt/core/publication.py"), publication_sha256="c" * 64,
        )
        compile(raw, "receiver.py", "exec")
        self.assertIn(b"len(sys.argv) != 1", raw)
        self.assertIn(b"receive_foo_trial_socket(namespace", raw)
