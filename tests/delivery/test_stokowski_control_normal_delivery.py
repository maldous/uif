from dataclasses import asdict, replace
from datetime import datetime, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
import test_stokowski_foo_writable_policy as fixture
from uif.effect_authority import AuthorityIdentity, ClaimFence, Lease
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_control_normal_delivery import (ApprovedNormalDeliveryPlan,
    NativeNormalDeliveryCandidate, NormalDeliveryGrant, bind_control_normal_delivery,
    verify_normal_delivery_continuation)
from uif.stokowski_native_git_publisher import GitPublicationBinding

class NormalDeliveryControlTest(TestCase):
    def setUp(self):
        p = fixture.FooWritablePolicyTest()
        p.setUp()
        self.p = p
        self.addCleanup(p.doCleanups)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.control = AuthorityIdentity("authority", "1"*64, "2"*64, "control")
        self.native = replace(self.control, session_id=p.approved.grant.worker_session)
        self.grant = NormalDeliveryGrant(p.approved.grant, "full-delivery-original",
            (("investigate", p.assignment.attempts[0]), ("independent-review", "review-original"),
             ("publish", "publish-original")), True, False)
        self.plan = ApprovedNormalDeliveryPlan(p.admission, self.grant)
        self.candidate = NativeNormalDeliveryCandidate(GitPublicationBinding(
            "UIF-42", p.hint.issue_id, "independent-review", 1, p.hint.scope_sha256,
            "d"*40, "stokowski/uif42-run1", "maldous/uif", "develop", "git", "a"*32,
            p.assignment.source.base, "b"*64), "e"*40, p.assignment.attempts[0], "f"*64, (1,2))
        fence = ClaimFence(p.assignment.scope, p.assignment.source, self.native.session_id,
            p.assignment.expected_coordinator_epoch, 1, "original-lease", self.native.authority_id,
            self.native.deployment_sha256, self.native.policy_sha256)
        self.claim = NativeClaim("UIF", p.assignment.attempts[0], Lease(fence, 1100))
        self.calls, self.known, self.lost_ack = [], None, False
        self.transport = AccessTransport("https://fixture.example", "/never-read")
        self.transport.request = self.request
        self.action = bind_control_normal_delivery(control_uid=os.geteuid(), control_identity=self.control,
            native_identity=self.native, installation_sha256=p.installation, transport=self.transport,
            original_directory=self.directory, read_approved_plan=lambda _: self.plan,
            pin_approved_plan=lambda _: digest(self.plan.proof()), observe_candidate=lambda _: self.candidate,
            observe_source=p.source, read_native_claim=lambda *_: self.claim,
            verify_native_claim=lambda *_: True, clock=lambda: 1000)

    def request(self, path, body=None, **kwargs):
        self.calls.append(path)
        p = self.p
        if path == "/v1/status":
            return {**asdict(self.control), "role":"control", "installation_sha256":p.installation,
                "commissioned_sha256":p.installation, "coordinator_epoch":4, "stopped":False}
        if path == "/v1/project/read":
            key = p.assignment.scope.key
            return {"binding":{"project":"UIF", "workspace_id":key.workspace_id,
                "project_id":key.project_id, "repository_id":"1447590493", "repository":"maldous/uif"},
                "evidence_sha256":"a"*64}
        if path == "/v1/ordinary/delivery/original":
            self.assertEqual(body["control_request_id"],self.grant.request_id)
            return self.known
        if path == "/v1/ordinary/delivery/read":
            self.assertEqual(body["control_request_id"],self.grant.request_id)
            return self.known
        if path == "/v1/transition/original":
            self.assertEqual(body["request_id"], self.grant.request_id)
            return self.known
        self.assertEqual(path, "/v1/ordinary/delivery/continue")
        self.assertEqual(body["previous_sha256"], p.admission.assignment.expected_grant_sha256)
        self.assertEqual(body["grant"]["attempt_ids"], [row[1] for row in self.grant.stage_attempts])
        self.assertTrue((self.directory/"ordinary-grant.original").is_file())
        self.known = {"grant_sha256":digest(body["grant"])}
        if self.lost_ack:
            raise AuthorityUnavailable("fixture_lost_ack")
        return self.known

    def verify(self, proof, **extra):
        remote = SimpleNamespace(transport=self.transport, identity=self.native,
            read_claim=lambda *_:self.claim, verify_claim=lambda *_:True,
            clock=lambda:datetime.fromtimestamp(1000, timezone.utc))
        return verify_normal_delivery_continuation(proof, admission=self.p.admission,
            remote=remote, control_identity=self.control, installation_sha256=self.p.installation, **extra)

    def test_exact_grant_receipt_keeps_claim_and_never_reissues(self):
        proof = self.action(self.p.hint)
        self.assertEqual(proof.assignment.attempts, tuple(row[1] for row in self.grant.stage_attempts))
        self.assertIs(proof.claim, self.claim)
        self.assertIs(self.verify(proof), proof)
        self.assertEqual(self.action(self.p.hint), proof)
        self.assertEqual(self.calls.count("/v1/ordinary/delivery/continue"), 1)

    def test_lost_reply_and_changed_candidate_cannot_duplicate_grant(self):
        self.lost_ack = True
        proof = self.action(self.p.hint)
        self.assertIs(self.verify(proof), proof)
        self.candidate = replace(self.candidate, candidate_tree="a"*40)
        with self.assertRaises(Hold):
            self.action(self.p.hint)
        self.assertEqual(self.calls.count("/v1/ordinary/delivery/continue"),1)

    def test_candidate_forgery_and_unapproved_stage_remain_held(self):
        proof = self.action(self.p.hint)
        forged = replace(proof.candidate, candidate_tree="a"*40)
        with self.assertRaises(Hold):
            self.verify(replace(proof,candidate=forged,candidate_sha256=digest(asdict(forged))))
        self.claim = replace(self.claim,attempt_id="review-original")
        with self.assertRaises(Hold):
            self.verify(proof)
        self.assertIs(self.verify(proof,allow_stage_progression=True),proof)
        self.claim = replace(self.claim,attempt_id="unapproved-stage")
        with self.assertRaises(Hold):
            self.verify(proof,allow_stage_progression=True)

    def test_expired_author_cannot_expand_permissions(self):
        self.claim = replace(self.claim, lease=replace(self.claim.lease,expires_at=999))
        with self.assertRaises(Hold):
            self.action(self.p.hint)
        self.assertNotIn("/v1/ordinary/delivery/continue",self.calls)
