"""Read-only retained ordinary-claim hold observation."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from uif.stokowski_cloudflare.native_composition import NativeComposition
from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable, HistoricalClaimRequired
from uif.stokowski_cloudflare import ordinary_provisioning


PROJECT = 'UIF'
ISSUE = '11111111-1111-4111-8111-111111111111'
SCOPE = 'a' * 64


class RetainedOrdinaryClaimObservationTest(unittest.TestCase):
    def setUp(self):
        self.composition = NativeComposition.__new__(NativeComposition)
        self.composition.remote = Mock()

    def test_prefilter_rejects_missing_or_non_uuid_leaf_without_authority_traffic(self):
        with TemporaryDirectory() as scratch, patch.object(ordinary_provisioning, 'PROVISIONING_ROOT', Path(scratch)):
            self.assertIsNone(self.composition.retained_ordinary_claim_hold_probe(PROJECT, ISSUE, SCOPE))
            self.assertIsNone(self.composition.retained_ordinary_claim_hold_probe(PROJECT, 'not-an-issue', SCOPE))
        self.composition.remote.read_claim.assert_not_called()

    def test_direct_observer_rejects_non_uuid_before_authority_traffic(self):
        self.assertFalse(self.composition.observe_retained_ordinary_claim_hold(PROJECT, 'not-an-issue', SCOPE))
        self.composition.remote.read_claim.assert_not_called()

    def test_prefilter_returns_callback_without_authority_traffic(self):
        with TemporaryDirectory() as scratch, patch.object(ordinary_provisioning, 'PROVISIONING_ROOT', Path(scratch)):
            (Path(scratch) / (ISSUE + '.json')).write_bytes(b'present')
            with patch.object(self.composition, 'observe_retained_ordinary_claim_hold', return_value=True) as observe:
                callback = self.composition.retained_ordinary_claim_hold_probe(PROJECT, ISSUE, SCOPE)
                self.assertTrue(callable(callback))
                self.composition.remote.read_claim.assert_not_called()
                self.assertTrue(callback())
        observe.assert_called_once_with(PROJECT, ISSUE, SCOPE)

    def test_only_exact_historical_negative_and_unchanged_local_evidence_hold(self):
        evidence = (b'canonical-record', b'canonical-marker')
        with patch.object(self.composition, '_retained_ordinary_claim_hold_inputs',
                          side_effect=(evidence, evidence)) as inputs:
            self.composition.remote.read_claim.side_effect = HistoricalClaimRequired('historical')
            self.assertTrue(self.composition.observe_retained_ordinary_claim_hold(PROJECT, ISSUE, SCOPE))
        self.composition.remote.read_claim.assert_called_once_with(PROJECT, ISSUE, False)
        self.assertEqual(inputs.call_args_list[0].args, (PROJECT, ISSUE, SCOPE))
        self.assertEqual(inputs.call_args_list[1].args, (PROJECT, ISSUE, SCOPE))

    def test_scope_or_marker_change_after_negative_reply_fails_closed(self):
        with patch.object(self.composition, '_retained_ordinary_claim_hold_inputs',
                          side_effect=((b'canonical-record', b'old-marker'),
                                       (b'changed-record', b'new-marker'))):
            self.composition.remote.read_claim.side_effect = HistoricalClaimRequired('historical')
            self.assertFalse(self.composition.observe_retained_ordinary_claim_hold(PROJECT, ISSUE, SCOPE))
        self.composition.remote.read_claim.assert_called_once_with(PROJECT, ISSUE, False)

    def test_positive_or_absent_claim_never_qualifies(self):
        with patch.object(self.composition, '_retained_ordinary_claim_hold_inputs', return_value=(b'a', b'b')):
            self.composition.remote.read_claim.return_value = None
            self.assertFalse(self.composition.observe_retained_ordinary_claim_hold(PROJECT, ISSUE, SCOPE))
            self.composition.remote.read_claim.return_value = object()
            self.assertFalse(self.composition.observe_retained_ordinary_claim_hold(PROJECT, ISSUE, SCOPE))

    def test_authority_outage_is_inconclusive_without_breaking_the_scan(self):
        with patch.object(self.composition, '_retained_ordinary_claim_hold_inputs', return_value=(b'a', b'b')):
            self.composition.remote.read_claim.side_effect = AuthorityUnavailable('authority_advisory_unavailable')
            self.assertFalse(self.composition.observe_retained_ordinary_claim_hold(PROJECT, ISSUE, SCOPE))
        self.composition.remote.read_claim.assert_called_once_with(PROJECT, ISSUE, False)

