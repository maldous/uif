from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_author_startup import bind_foo_normal_author_startup
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_ordinary_stock_policy import OrdinaryStockHost


class NormalAuthorStartup(TestCase):
    def test_one_enrolled_author_supplies_dispatch_checkpoint_and_review_readers(self):
        self.exercise()

    def test_extra_owner_readers_reach_candidate_review_and_publication(self):
        self.exercise((object(),))

    def exercise(self, additional=()):
        root = Path("/test-normal")
        config = FooNormalOwnerConfiguration("a"*64, "b"*64, *(root/name for name in (
            "workspace", "heads", "plans", "stages", "admissions", "journal")),
            OwnerEndpoint(root/"publisher.sock", 0), OwnerEndpoint(root/"control.sock", 983),
            OwnerEndpoint(root/"native.sock", 1000), "control.service")
        host = OrdinaryStockHost("writer", 1000, 1000, "c"*64, "d"*64, config.workspace_root,
                                  root/"policy", root/"profile", root/"writer", root/"writer.sock")
        read = {name: Mock() for name in ("read_control_decision", "read_retained_control_decision",
                                         "observe_workspace", "observe_retained_workspace")}
        stock = NS(sender_ports=NS(enrollment=object()), prepare_candidate=Mock(),
                   read_author=Mock(), read_author_original=Mock())
        expected_prepare = Mock() if additional else stock.prepare_candidate
        expected_history = Mock() if additional else stock.read_author_original
        expected_review = Mock() if additional else stock.read_author
        expected_verify = Mock()
        expected_senders = (stock.sender_ports, *additional)
        owner_composition = Mock(return_value=(expected_senders, expected_review,
            expected_history, expected_prepare, expected_verify))
        owner_patch = (patch('uif.stokowski_foo_normal_author_owners.compose_normal_author_owners',
                             owner_composition) if additional else nullcontext())
        source, historical = Mock(), Mock()
        runtime = NS(continue_dispatch=Mock(), normal_delivery_ready=Mock(), restore=Mock())
        publication = NS(scope=Mock())
        manifest, manifest_pin = b"protected", "e"*64
        ports, candidate = object(), object()
        composition, orchestration = NS(install_normal_delivery_retained_workspace=Mock()), object()
        prefix = "uif.stokowski_foo_normal_author_startup."
        with (owner_patch, patch(prefix+"bind_foo_author_attempt_readers", return_value=read) as readers,
              patch(prefix+"bind_foo_normal_stock_owner", return_value=stock) as writer,
              patch(prefix+"bind_normal_delivery_runtime", return_value=runtime) as continuation,
              patch(prefix+"bind_pinned_foo_author_site", return_value=Mock(return_value=ports)) as author,
              patch(prefix+"compose_foo_author_sender_ports", return_value=(None, Mock())),
              patch(prefix+"bind_foo_normal_candidate_observer", return_value=candidate) as observer,
              patch(prefix+"install_stock_author_original_retention") as retention,
              patch(prefix+"install_normal_checkpoint_reuse") as reuse):
            selected = bind_foo_normal_author_startup(config=config, host=host,
                composition=composition, orchestration=orchestration, publication=publication,
                manifest=manifest, manifest_sha256=manifest_pin, metadata_path=root/"account.json",
                class_policy_path=root/"class.json", class_policy_sha256="f"*64, journal_root=root/"workspace-journal",
                observe_source=source, observe_retained_source=historical,
                control_identity=object.__new__(AuthorityIdentity), review_owner_ready=Mock(),
                publisher_owner_ready=Mock(), additional_author_owners=additional)
        self.assertEqual(readers.call_args.kwargs["issue_policies"].policies, config.plan_records)
        self.assertIs(writer.call_args.kwargs["read_control_decision"], read["read_control_decision"])
        self.assertIs(continuation.call_args.kwargs["prepare_author_candidate"], expected_prepare)
        self.assertIs(continuation.call_args.kwargs["read_retained_admission"], read["read_retained_control_decision"])
        self.assertIs(author.call_args.kwargs["manifest"], manifest)
        self.assertEqual(author.call_args.kwargs["senders"], expected_senders)
        self.assertIs(observer.call_args.kwargs["read_retained_admission"], read["read_retained_control_decision"])
        self.assertIs(retention.call_args.kwargs["sender_ports"], stock.sender_ports)
        reuse.assert_called_once_with(publication, composition)
        self.assertIs(selected.author_ports, ports)
        self.assertIs(selected.read_author_original, expected_history)
        self.assertIs(selected.read_author, expected_review)
        if additional:
            self.assertEqual(owner_composition.call_args.kwargs['additional'], additional)
            self.assertIs(observer.call_args.kwargs['verify_provider'], expected_verify)
        self.assertIs(selected.observe_delivery_candidate, candidate)
        observe_placement = composition.install_normal_delivery_retained_workspace.call_args.args[0]
        original = NS(assignment=object())
        retained = read["read_retained_control_decision"]
        retained.return_value = original
        self.assertEqual(observe_placement("UIF", "immutable-id", "scope", original.assignment),
                         (original, read["observe_retained_workspace"].return_value))
        self.assertEqual(retained.call_count, 2)
        retained.side_effect = (original, None)
        with self.assertRaisesRegex(Hold, "retained_assignment_changed"):
            observe_placement("UIF", "immutable-id", "scope", original.assignment)
        read["read_control_decision"].assert_not_called()
        source.assert_not_called()
        historical.assert_not_called()
