from dataclasses import asdict, replace
from hashlib import sha256
import unittest

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_standing_intake import StandingIntakeRule, standing_record
from uif.stokowski_cloudflare.ordinary_standing_withdrawal import (
    SCHEMA, parse_standing_withdrawals,
)
from tests.delivery.test_ordinary_admission_evidence import OrdinaryAdmissionEvidenceTest


class StandingWithdrawalTest(unittest.TestCase):
    def setUp(self):
        fixture = OrdinaryAdmissionEvidenceTest(); fixture.setUp()
        self.admission = fixture.approved
        plan, grant = self.admission.plan, self.admission.grant
        self.hint = OrdinaryAdmissionCandidate(plan.project, plan.attempt.scope.key.issue_id,
                                               plan.attempt.scope_sha256)
        self.rule = StandingIntakeRule(plan.project, self.admission.workspace_root,
                                      self.admission.installation_sha256, grant.valid_until,
                                      "8" * 64)
        self.raw = standing_record(admission=self.admission, rule=self.rule)
        self.value = {
            "schema": SCHEMA, "project": self.hint.project, "issue_id": self.hint.issue_id,
            "scope_sha256": self.hint.scope_sha256,
            "installation_sha256": self.admission.installation_sha256,
            "standing_sha256": sha256(self.raw).hexdigest(), "standing_release_sha256": "8" * 64,
            "source_head": plan.attempt.source.head, "grant_request_id": grant.request_id,
            "grant_body_sha256": digest(grant.body()), "absence_operation_id": "absence-original",
            "absence_receipt_sha256": "7" * 64,
        }

    def parse(self, values=None):
        return parse_standing_withdrawals([self.value] if values is None else values,
                                          projects=(self.hint.project,),
                                          installation_sha256=self.admission.installation_sha256)

    def test_parses_binds_exact_prior_and_derives_distinct_successor_key(self):
        withdrawal = self.parse()[(self.hint.project, self.hint.issue_id)]
        self.assertIs(withdrawal.validate_prior(hint=self.hint, raw=self.raw,
                                                admission=self.admission), self.admission)
        base = "6" * 64
        self.assertEqual(withdrawal.successor_key(base), withdrawal.successor_key(base))
        self.assertNotEqual(withdrawal.successor_key(base), base)

    def test_rejects_bad_scope_duplicate_or_installation(self):
        for value in (self.value | {"project": "Other"},
                      self.value | {"installation_sha256": "0" * 64}):
            with self.subTest(value=value):
                with self.assertRaises(Hold):
                    self.parse([value])
        changed = self.parse([self.value | {"scope_sha256": "0" * 64}])[(self.hint.project, self.hint.issue_id)]
        with self.assertRaises(Hold):
            changed.validate_prior(hint=self.hint, raw=self.raw, admission=self.admission)
        with self.assertRaises(Hold):
            self.parse([self.value, self.value])

    def test_rejects_changed_prior_record_admission_or_hint(self):
        withdrawal = self.parse()[(self.hint.project, self.hint.issue_id)]
        with self.assertRaises(Hold):
            withdrawal.validate_prior(hint=self.hint, raw=self.raw + b" ", admission=self.admission)
        with self.assertRaises(Hold):
            withdrawal.validate_prior(hint=self.hint, raw=self.raw,
                                      admission=replace(self.admission,
                                                        installation_sha256="0" * 64))
        changed_hint = replace(self.hint, scope_sha256="0" * 64)
        with self.assertRaises(Hold):
            withdrawal.validate_prior(hint=changed_hint, raw=self.raw, admission=self.admission)

    def test_rejects_mismatched_prior_source_grant_or_roster(self):
        for field, value in (("source_head", "0" * 40), ("grant_request_id", "other"),
                             ("grant_body_sha256", "0" * 64),
                             ("standing_release_sha256", "0" * 64)):
            with self.subTest(field=field):
                withdrawal = self.parse([self.value | {field: value}])[(self.hint.project, self.hint.issue_id)]
                with self.assertRaises(Hold):
                    withdrawal.validate_prior(hint=self.hint, raw=self.raw, admission=self.admission)

