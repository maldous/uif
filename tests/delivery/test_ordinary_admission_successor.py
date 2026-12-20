from dataclasses import replace
import unittest
from uuid import uuid4

from uif.effect_authority import (AuthorityIdentity, ClaimFence, Completion,
                                  Lease, LeaseReceipt, ReleaseReceipt,
                                  ReleaseRequest, Scope, SourcePin,
                                  lease_request_sha256, transition_request_sha256)
from uif.handoff_store import Hold
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.ordinary_admission_successor import (
    RETAINED_DECLINED_RELEASE_ORIGINAL, CurrentOrdinaryCommission,
    DeclinedOrdinaryPredecessorInput, SuccessorOrdinaryGrant,
    SuccessorOrdinaryPlan, successor_ordinary_preview,
    validate_successor_ordinary_plan,
)
from uif.stokowski_cloudflare.remote_authority import NativeAssignment


class OrdinaryAdmissionSuccessorTest(unittest.TestCase):
    def setUp(self):
        key = LinearKey(str(uuid4()), str(uuid4()), str(uuid4()))
        self.scope = Scope("repo-uif", key)
        self.source = SourcePin("maldous/uif", "develop", "1" * 40, "2" * 40, "3" * 40)
        self.identity = AuthorityIdentity("authority", "b" * 64, "c" * 64, "prior")
        self.fence = ClaimFence(self.scope, self.source, "prior", 7, 2, "lease-prior",
                                "authority", "b" * 64, "c" * 64)
        self.lease = Lease(self.fence, 1)
        self.claim = NativeAssignment(self.scope, self.source, "f" * 64, "4" * 64, 7,
                                      ("prior-attempt",)).claim(self.identity)
        self.claim_receipt = LeaseReceipt(self.claim.kind, self.claim.request_id,
                                          lease_request_sha256(self.claim), self.lease)
        self.completion = Completion(self.fence, False, "d" * 64)
        self.release = ReleaseRequest(self.identity, self.completion, "release")
        self.release_receipt = ReleaseReceipt(self.release.kind, self.release.request_id,
                                              transition_request_sha256(self.release), self.completion)
        self.predecessor = DeclinedOrdinaryPredecessorInput(
            self.claim, self.claim_receipt, self.release, self.release_receipt,
            RETAINED_DECLINED_RELEASE_ORIGINAL, "prior-attempt", "e" * 64, "f" * 64,
            "1" * 64, "2" * 64)
        self.current_source = replace(self.source, head="4" * 40, tree="5" * 40)
        self.assignment = NativeAssignment(self.scope, self.current_source, "3" * 64, "4" * 64,
                                           7, ("fresh-attempt",), self.lease, "d" * 64)
        self.current_identity = replace(self.identity, deployment_sha256="9" * 64, session_id="native")
        self.commission = CurrentOrdinaryCommission("UIF", self.scope, "maldous/uif", "develop",
                                                     "6" * 64, "6" * 64, 7, self.current_identity)
        self.grant = SuccessorOrdinaryGrant("grant", self.scope, self.current_source, "native",
                                            "fresh-attempt", "3" * 64, 1, "8" * 64, "e" * 64)
        self.plan = SuccessorOrdinaryPlan("UIF-1355", self.assignment, self.predecessor,
                                          self.commission, self.grant)

    def test_renders_pure_reclaim_and_grant_cas_with_source_advance(self):
        preview = successor_ordinary_preview(self.plan, self.current_identity)
        self.assertEqual(preview.reclaim_request, self.assignment.claim(self.current_identity))
        self.assertEqual(preview.reclaim_observe_body["attempt_id"], "fresh-attempt")
        self.assertEqual(preview.grant_body["previous_sha256"], "e" * 64)
        self.assertEqual(preview.grant_body["grant"]["source"]["head"], "4" * 40)
        self.assertEqual(preview.plan_sha256,
                         successor_ordinary_preview(self.plan, self.current_identity).plan_sha256)

    def test_rejects_bad_typed_retained_originals_or_terminal(self):
        with self.assertRaises(Hold):
            replace(self.predecessor, terminal_original_id="other")
        with self.assertRaises(Hold):
            replace(self.predecessor, claim_receipt=replace(self.claim_receipt, request_id="wrong"))
        with self.assertRaises(Hold):
            replace(self.predecessor, release_receipt=replace(self.release_receipt,
                                                               completion=replace(self.completion, accepted=True)))
        with self.assertRaises(Hold):
            replace(self.predecessor, release=replace(self.release,
                                                       authority=replace(self.identity, session_id="other")))
        with self.assertRaises(Hold):
            replace(self.predecessor, claim=replace(self.claim, source=self.current_source))

    def test_rejects_same_attempt_reconstruction_scope_or_epoch(self):
        bad = (
            replace(self.assignment, attempts=("prior-attempt",)),
            replace(self.assignment, reconstruction_sha256="f" * 64),
            replace(self.assignment, scope=Scope("other-repo", self.scope.key)),
            replace(self.assignment, expected_coordinator_epoch=8),
        )
        for assignment in bad:
            with self.subTest(assignment=assignment):
                with self.assertRaises(Hold):
                    validate_successor_ordinary_plan(replace(self.plan, attempt=assignment))
        stale = replace(self.commission, coordinator_epoch=6)
        with self.assertRaises(Hold):
            validate_successor_ordinary_plan(replace(
                self.plan, commission=stale,
                attempt=replace(self.assignment, expected_coordinator_epoch=6)))

    def test_rejects_foreign_repository_branch_and_grant_cas_drift(self):
        for assignment in (replace(self.assignment, source=replace(self.current_source,
                                                                     repository="other/uif")),
                           replace(self.assignment, source=replace(self.current_source, branch="other"))):
            with self.subTest(assignment=assignment):
                with self.assertRaises(Hold):
                    validate_successor_ordinary_plan(replace(self.plan, attempt=assignment))
        for grant in (replace(self.grant, previous_grant_sha256="0" * 64),
                      replace(self.grant, attempt_id="other-attempt"),
                      replace(self.grant, source=self.source)):
            with self.subTest(grant=grant):
                with self.assertRaises(Hold):
                    validate_successor_ordinary_plan(replace(self.plan, grant=grant))

    def test_rejects_existing_marker_or_any_effect_path(self):
        for changes in ({"read_paths": ("/read",)}, {"write_paths": ("/write",)}):
            with self.subTest(changes=changes):
                with self.assertRaises(Hold):
                    replace(self.plan, **changes)
        with self.assertRaises(Hold):
            replace(self.assignment, expected_grant_sha256="0" * 64)
        with self.assertRaises(Hold):
            replace(self.commission, commission_sha256="0" * 64)
        with self.assertRaises(Hold):
            successor_ordinary_preview(replace(self.plan, grant=replace(self.grant, worker_session="other")),
                                       self.current_identity)
        with self.assertRaises(Hold):
            successor_ordinary_preview(self.plan, replace(self.current_identity, session_id="other"))

