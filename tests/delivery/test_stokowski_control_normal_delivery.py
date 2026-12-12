from dataclasses import asdict, replace
from datetime import datetime, timezone
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import test_stokowski_foo_writable_policy as fixture
from uif.effect_authority import AuthorityIdentity, ClaimFence, Lease
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.remote_authority import AccessTransport, AuthorityUnavailable
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_control_normal_delivery import (ApprovedNormalDeliveryPlan,
    NativeNormalDeliveryCandidate, NormalDeliveryGrant, bind_control_normal_delivery,
    bind_enrolled_foo_normal_delivery_control, bind_per_issue_normal_delivery_plan_reader,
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

    def test_normal_native_restores_without_a_legacy_provisioned_record(self):
        from uif.stokowski_normal_delivery_native import install

        p = self.p
        workspace = self.directory / p.admission.issue_identifier
        workspace.mkdir(mode=0o700)
        info = workspace.stat()
        placement = {'path': str(workspace), 'device': info.st_dev, 'inode': info.st_ino,
                     'git_config_sha256': 'a'*64, 'prepared_tree_sha256': 'b'*64}
        receipt = {'workspace': placement, 'workspace_receipt_sha256': digest(placement)}
        admission = replace(p.admission, workspace=workspace,
                            workspace_directory=(info.st_dev, info.st_ino),
                            placement_sha256=receipt['workspace_receipt_sha256'])
        self.plan = replace(self.plan, admission=admission)
        self.candidate = replace(self.candidate, workspace_directory=admission.workspace_directory)
        proof = self.action(p.hint)
        issue = SimpleNamespace(id=p.hint.issue_id, identifier=admission.issue_identifier)
        owner = SimpleNamespace(project_name='UIF',
            cfg=SimpleNamespace(workspace=SimpleNamespace(resolved_root=lambda: self.directory)))
        remote = SimpleNamespace(transport=self.transport, identity=self.native,
            status=lambda: {**self.request('/v1/status'), 'role': 'native'},
            read_claim=lambda *_: self.claim, verify_claim=lambda *_: True,
            clock=lambda: datetime.fromtimestamp(1000, timezone.utc))
        read_original = Mock(return_value=(admission, receipt))
        composition = SimpleNamespace(remote=remote, _provisioned_record=Mock(return_value=None),
            _normal_delivery_retained_workspace=read_original,
            _normal_deliveries={}, _seen_fences={}, _private_postimages={}, _normal_delivery_lock=Lock())
        prefix = 'uif.stokowski_cloudflare.native_composition.'
        with (patch(prefix+'_verify_source_checkout') as checkout,
              patch(prefix+'_verify_fresh_tree'),
              patch(prefix+'workspace_recovery_digest', return_value='c'*64)):
            self.assertEqual(install(composition, owner, issue, None, proof), self.claim)
            read_original.assert_called_once_with('UIF', issue.id, p.hint.scope_sha256, admission.assignment)
            self.assertEqual(checkout.call_args.args[:3], (workspace, admission.assignment.source, 'a'*64))
            self.assertEqual(composition._normal_deliveries[issue.id][2], admission)
            read_original.return_value = (admission, {**receipt, 'workspace_receipt_sha256': 'x'*64})
            with self.assertRaisesRegex(Hold, 'writable_author_placement_receipt'):
                install(composition, owner, issue, None, proof)
            self.assertEqual(composition._normal_deliveries[issue.id][0], proof)
        self.assertEqual(self.calls.count('/v1/ordinary/delivery/continue'), 1)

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

    def test_per_issue_stage_permissions_require_exact_pinned_selection(self):
        row = {"issue_id": self.p.hint.issue_id, "scope_sha256": self.p.hint.scope_sha256,
               "author_grant_sha256": self.p.admission.assignment.expected_grant_sha256,
               "request_id": self.grant.request_id, "stage_attempts": list(self.grant.stage_attempts),
               "allow_comments": self.grant.allow_comments, "allow_uploads": self.grant.allow_uploads}
        doc = {"schema": "uif.normal-delivery-policy/1", "installation_sha256": self.p.installation,
               "entries": [row]}
        select = Mock(return_value=digest(doc))
        approval, admission = Mock(return_value=self.p.approved), Mock(return_value=self.p.admission)
        read, pin = bind_per_issue_normal_delivery_plan_reader(
            policy_root=Path("/etc/uif/control/stages"), resolve_policy_pin=select,
            installation_sha256=self.p.installation, read_writable_plan=approval, read_admission=admission)
        with patch("uif.stokowski_cloudflare.remote_authority.protected_record", return_value=doc) as protected:
            self.assertEqual(read(self.p.hint), self.plan)
            self.assertEqual(pin(self.p.hint), digest(self.plan.proof()))
            protected.assert_called_with(Path("/etc/uif/control/stages") / ("policy-" + digest(doc) + ".json"))
            select.side_effect = [digest(doc), "9" * 64]
            with self.assertRaisesRegex(Hold, "selection_changed"):
                read(self.p.hint)
            select.side_effect = None
            select.return_value = None
            protected.reset_mock()
            self.assertIsNone(read(self.p.hint))
            protected.assert_not_called()

    def test_enrolled_resume_never_needs_fresh_plan_for_existing_original(self):
        from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial

        proof = self.action(self.p.hint)
        journal = self.directory / ("normal-delivery-" + self.p.hint.issue_id)
        journal.mkdir(mode=0o700)
        (self.directory / "ordinary-grant.original").rename(journal / "ordinary-grant.original")
        material = object.__new__(FooControlMaterial)
        for key, value in {"control_uid": os.geteuid(), "control_identity": self.control,
                           "identity": self.native, "installation_sha256": self.p.installation,
                           "decision_root": self.directory}.items():
            object.__setattr__(material, key, value)
        fresh = Mock(side_effect=Hold("fresh_head_replaced"))
        retained = Mock(return_value=self.plan)
        retained_pin = Mock(return_value=digest(self.plan.proof()))
        with patch("uif.stokowski_cloudflare.ordinary_foo_control_site._transport",
                   return_value=self.transport):
            port = bind_enrolled_foo_normal_delivery_control(
                material=material, read_approved_plan=fresh, pin_approved_plan=fresh,
                observe_candidate=lambda _: self.candidate, observe_source=fresh,
                read_native_claim=lambda *_: self.claim, verify_native_claim=lambda *_: True,
                read_retained_plan=retained, pin_retained_plan=retained_pin,
                observe_retained_source=self.p.source, clock=lambda: 1000,
            )
        self.assertEqual(port.read_original(self.p.hint), proof)
        self.assertEqual(port(self.p.hint), proof)
        fresh.assert_not_called()
        self.assertEqual(self.calls.count("/v1/ordinary/delivery/continue"), 1)

    def test_reserved_plan_can_reload_without_fresh_or_legacy_plan_lookup(self):
        from uif.stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial

        proof = self.action(self.p.hint)
        journal = self.directory / ("normal-delivery-" + self.p.hint.issue_id)
        journal.mkdir(mode=0o700)
        for name in ("ordinary-grant.original", "normal-delivery-plan.original"):
            (self.directory / name).rename(journal / name)
        material = object.__new__(FooControlMaterial)
        for key, value in {"control_uid": os.geteuid(), "control_identity": self.control,
                           "identity": self.native, "installation_sha256": self.p.installation,
                           "decision_root": self.directory}.items():
            object.__setattr__(material, key, value)
        forbidden = Mock(side_effect=Hold("mutable_or_legacy_reader_used"))
        candidate = Mock(return_value=self.candidate)
        with patch("uif.stokowski_cloudflare.ordinary_foo_control_site._transport",
                   return_value=self.transport):
            port = bind_enrolled_foo_normal_delivery_control(
                material=material, read_approved_plan=forbidden, pin_approved_plan=forbidden,
                observe_candidate=candidate, observe_source=forbidden,
                read_native_claim=lambda *_: self.claim, verify_native_claim=lambda *_: True,
                read_retained_plan=forbidden, pin_retained_plan=forbidden,
                observe_retained_source=self.p.source, clock=lambda: 1000)
        self.assertEqual(port.read_original(self.p.hint), proof)
        self.assertEqual(port(self.p.hint), proof)
        forbidden.assert_not_called()
        self.assertEqual(self.calls.count("/v1/ordinary/delivery/continue"), 1)
        from uif.handoff_store import decode, wire
        path = journal / "normal-delivery-plan.original"
        changed = decode(path.read_bytes())
        changed["grant"]["request_id"] = "different-approved-request"
        path.write_bytes(wire(changed))
        candidate.reset_mock()
        with self.assertRaisesRegex(Hold, "original_reservation"):
            port.read_original(self.p.hint)
        candidate.assert_not_called()

    def test_reclaimed_plan_round_trips_only_via_retained_original(self):
        from uif.effect_authority import Completion, ReleaseReceipt, ReleaseRequest, transition_request_sha256
        from uif.handoff_store import decode, wire
        from uif.stokowski_control_normal_delivery import (
            ReclaimedOrdinaryGrant, _parse_first_grant, _read_plan_original, _retain_plan_original)
        from uif.stokowski_foo_admission_publication_transport import _parse

        old = self.claim.lease
        before = {"schema": "uif.claimed-author-stopped-completion/1",
                  "disposition": "stopped-before-author", "fence": asdict(old.fence),
                  "attempt_id": "previous-attempt", "claim_request_id": "previous-request",
                  "grant_sha256": "a"*64, "admission_original_sha256": "b"*64,
                  "before_author_evidence_sha256": "c"*64, "workspace_quiescence_sha256": "d"*64}
        completion = Completion(old.fence, False, digest(before))
        request = ReleaseRequest(self.native, completion, digest({"release": asdict(completion)}))
        released = ReleaseReceipt(request.kind, request.request_id,
                                  transition_request_sha256(request), completion)
        first = ReclaimedOrdinaryGrant(**vars(self.grant.first), previous=old,
            previous_release=released, previous_grant_sha256="a"*64, stopped_predecessor=before)
        document = decode(wire(asdict(first)))
        self.assertEqual(_parse_first_grant(document), first)
        with self.assertRaisesRegex(Hold, "first_grant_kind"):
            _parse_first_grant(document | {"unexpected": True})
        assignment = replace(self.p.admission.assignment, previous=old,
            previous_completion_sha256=completion.receipt_sha256, expected_grant_sha256=None)
        admission = replace(self.p.admission, assignment=assignment)
        plan = ApprovedNormalDeliveryPlan(admission, replace(self.grant, first=first))
        _retain_plan_original(self.directory, plan, self.control, self.p.installation)
        self.assertEqual(_read_plan_original(self.directory, self.p.hint, self.control,
                                             self.p.installation), plan)
        admission_doc = decode(wire(asdict(admission) | {"workspace": str(admission.workspace)}))
        with self.assertRaisesRegex(Hold, "publication_predecessor"):
            _parse(admission_doc, self.p.hint)
