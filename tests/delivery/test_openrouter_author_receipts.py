"""Exercise each upstream submission, including auxiliary requests."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.native_model_adapter import Unavailable, UnconfirmedTurn
from uif.stokowski_openrouter_author_receipts import AuthorGenerationJournal, post_author_request, reconcile_author_requests
from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
from uif.stokowski_trial_author_transport import TrialAuthorOriginal


class AuthorGenerationReceipts(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.key = b"synthetic-key"
        self.epoch = sha256(self.key).hexdigest()
        self.original = TrialAuthorOriginal("fixture-owner", "a" * 64, 2, 1, "b" * 32)
        self.offer = ExactOpenRouterOffer(
            "fixture/writer-20261205:free", "fixture/writer-20261205", "Fixture", "fixture",
            "writer-endpoint", "author", "c" * 64, 100, 175,
        )
        self.journal = self.reopen()

    def reopen(self):
        return AuthorGenerationJournal(self.root, self.original, self.offer,
                                       credential_epoch_sha256=self.epoch, max_requests=3)

    def request(self, text):
        return {"model": self.offer.model, "messages": [{"role": "user", "content": text}]}

    def response(self, identifier, **updates):
        return {"id": identifier, "model": self.offer.model, "provider": self.offer.upstream,
                "usage": {"cost": 0}, **updates}

    def generation(self, identifier, **updates):
        return {"id": identifier, "model": self.offer.canonical, "provider_name": self.offer.upstream,
                "total_cost": 0, **updates}

    def test_verifies_main_and_auxiliary_after_delayed_receipt_without_redispatch(self):
        def submit(wire, credential):
            self.assertEqual(credential, self.key)
            self.assertEqual(wire["provider"], {
                "only": ["fixture"], "allow_fallbacks": False, "require_parameters": True,
                "max_price": {"prompt": 0, "completion": 0, "request": 0},
            })
            self.assertIn('"state":"reserved"', self.journal.journal.read_text())
            self.assertNotIn("private text", self.journal.journal.read_text())
            return self.response("gen-" + str(sender.call_count))

        sender = Mock(side_effect=submit)
        for purpose in ("main", "auxiliary"):
            self.journal.forward(self.request("private text " + purpose), purpose=purpose, key=self.key, send=sender)
        receiver = self.reopen()
        lookup = Mock(side_effect=[self.generation("gen-1"), OSError("receipt not indexed")])
        with self.assertRaises(UnconfirmedTurn):
            receiver.reconcile(self.key, lookup)
        with self.assertRaises(UnconfirmedTurn):
            receiver.forward(self.request("private text auxiliary"), purpose="auxiliary", key=self.key, send=sender)
        completed = receiver.reconcile(self.key, Mock(side_effect=lambda identifier, key: self.generation(identifier)))
        self.assertEqual([row["generation"] for row in completed["requests"]], ["gen-1", "gen-2"])
        self.assertEqual([row["purpose"] for row in completed["requests"]], ["main", "auxiliary"])
        self.assertEqual(completed["binding"]["credential_epoch_sha256"], self.epoch)
        self.assertEqual(sender.call_count, 2)
        self.assertEqual(receiver.verified_receipt(), completed)

    def test_unknown_submission_survives_reopen_and_has_no_resend(self):
        sender = Mock(side_effect=OSError("lost response"))
        with self.assertRaises(UnconfirmedTurn):
            self.journal.forward(self.request("main"), purpose="main", key=self.key, send=sender)
        receiver = self.reopen()
        with self.assertRaises(UnconfirmedTurn):
            receiver.forward(self.request("other"), purpose="main", key=self.key, send=sender)
        with self.assertRaises(UnconfirmedTurn):
            receiver.reconcile(self.key, Mock(side_effect=AssertionError("no captured generation")))
        with self.assertRaises(UnconfirmedTurn):
            receiver.verified_receipt()
        sender.assert_called_once()

    def test_missing_or_forged_per_request_cost_and_identity_hold(self):
        response = self.response("gen-1")
        self.journal.forward(self.request("main"), purpose="main", key=self.key, send=Mock(return_value=response))
        for change in (
            {"model": "fixture/alias:free"}, {"provider_name": "Wrong"},
            {"total_cost": 0.01}, {"total_cost": None}, {"id": "gen-other"},
        ):
            with self.subTest(change=change), self.assertRaises(UnconfirmedTurn):
                self.journal.reconcile(self.key, Mock(return_value=self.generation("gen-1", **change)))

    def test_missing_response_cost_is_retained_but_cannot_authorize_output(self):
        sender = Mock(return_value=self.response("gen-1", usage={}))
        with self.assertRaises(UnconfirmedTurn):
            self.journal.forward(self.request("main"), purpose="main", key=self.key, send=sender)
        with self.assertRaises(UnconfirmedTurn):
            self.journal.reconcile(self.key, Mock(return_value=self.generation("gen-1")))
        sender.assert_called_once()

    def test_no_upstream_post_on_expired_offer_or_alternate_route(self):
        with patch("uif.stokowski_openrouter_author_receipts.ordinary_account", return_value=None), patch(
            "uif.stokowski_openrouter_author_receipts.HTTPSConnection",
        ) as connection:
            with self.assertRaises(Unavailable):
                post_author_request(self.journal, self.request("main"), purpose="main", key=self.key)
            connection.assert_not_called()
        sender = Mock()
        for mutation in ({"model": "openrouter/free"}, {"plugins": [{"id": "web"}]}, {"models": ["other"]}):
            with self.assertRaises(Unavailable):
                self.journal.forward(self.request("main") | mutation, purpose="main", key=self.key, send=sender)
        sender.assert_not_called()

    def test_reconciliation_uses_only_exact_generation_readback(self):
        self.journal.forward(self.request("main"), purpose="main", key=self.key,
                             send=Mock(return_value=self.response("gen-1")))
        with patch("uif.stokowski_openrouter_author_receipts._get", return_value=self.generation("gen-1")) as read:
            reconcile_author_requests(self.journal, self.key)
        read.assert_called_once_with("/api/v1/generation?id=gen-1", self.key)
