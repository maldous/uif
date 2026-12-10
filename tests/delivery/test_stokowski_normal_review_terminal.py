"""Strict terminal capture identity; authenticated producer covered by joined test."""
from copy import deepcopy
from dataclasses import asdict,replace
import unittest
import test_stokowski_control_normal_delivery as fixture
import test_stokowski_ordinary_stock_reviewer as review_fixture
from uif.handoff_store import Hold,digest
from uif.stokowski_normal_review_terminal import (SCHEMA,continuation_fingerprint,
    validate_normal_review_terminal,normal_review_terminal_sha256,_original_comments)
from uif.stokowski_native_provider_runner import _canonical_json
from hashlib import sha256

class ReviewTerminalIdentityTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.ReclaimedNormalDeliveryControlTest();self.f.addCleanup=self.addCleanup;self.f.setUp()
        self.proof=self.f.action(self.f.p.hint)
        r=review_fixture.OrdinaryStockReviewerTest();r.setUp();self.addCleanup(r.doCleanups)
        key=self.proof.assignment.scope.key
        a=replace(r.author,workspace_id=key.workspace_id,project_id=key.project_id)
        b=replace(r.route,workspace_id=key.workspace_id,project_id=key.project_id)
        binding=asdict(self.proof.candidate.binding)
        report={'verdict':'approve','claims':[{'claim':'full scope','evidence':'actual candidate','source':'proof.md'}],'routing':{**binding,'scope':'full-original-issue',
            'scope_complete':True,'unresolved_findings':[],'remaining_human_decision':False}}
        self.capture={'schema':SCHEMA,'current':{'project':'UIF','attempt_id':dict(self.proof.stage_attempts)['independent-review'],
            'fence':asdict(self.proof.claim.lease.fence)},'stage_attempts':[list(p) for p in self.proof.stage_attempts],
            'continuation_sha256':continuation_fingerprint(self.proof),'candidate_sha256':self.proof.candidate_sha256,
            'binding':binding,'accepted_review':report,'run':binding['run'],'settlement_sha256':'1'*64,
            'review_original_sha256':'2'*64,'review_result_sha256':'3'*64,'author_receipt_sha256':'4'*64,
            'author_route':{**asdict(a),'roles':sorted(a.roles)},'reviewer_route':{**asdict(b),'roles':sorted(b.roles)}}
    def test_exact_capture_is_stable_through_renewal_and_stage_read(self):
        validate_normal_review_terminal(self.capture,self.proof)
        later=replace(self.proof,claim=replace(self.proof.claim,attempt_id='review-original',
            lease=replace(self.proof.claim.lease,expires_at=self.proof.claim.lease.expires_at+20)))
        self.assertEqual(continuation_fingerprint(self.proof),continuation_fingerprint(later))
        validate_normal_review_terminal(self.capture,later)
        self.assertEqual(normal_review_terminal_sha256(self.capture),digest(self.capture))
    def test_changed_original_or_attempt_is_rejected(self):
        for field,value in [('candidate_sha256','0'*64),('continuation_sha256','0'*64),('run',True)]:
            c=deepcopy(self.capture);c[field]=value
            with self.subTest(field=field),self.assertRaises(Hold):validate_normal_review_terminal(c,self.proof)
        c=deepcopy(self.capture);c['current']['attempt_id']='publish-original'
        with self.assertRaises(Hold):validate_normal_review_terminal(c,self.proof)
    def test_model_account_or_scope_cannot_supply_independence(self):
        for field,value in [('account_sha256',self.capture['author_route']['account_sha256']),
                            ('model',self.capture['author_route']['model']),('repository','other/repo')]:
            c=deepcopy(self.capture);c['reviewer_route'][field]=value
            with self.subTest(field=field),self.assertRaises(Hold):validate_normal_review_terminal(c,self.proof)
    def test_thin_or_nonaccepting_report_never_authorizes(self):
        for change in [{'verdict':'blocked'},{'routing':{}}, {'routing':{**self.capture['accepted_review']['routing'],
                'scope_complete':False}}]:
            c=deepcopy(self.capture);c['accepted_review'].update(change)
            with self.assertRaises(Hold):validate_normal_review_terminal(c,self.proof)
    def test_original_comment_window_must_match_exact_hash(self):
        original=[{'id':'old','body':'original'}];pin=sha256(_canonical_json(original,'comments')).hexdigest()
        self.assertEqual(_original_comments([{'id':'new'},*original],pin),original)
        self.assertEqual(_original_comments([*original,{'id':'new'}],pin),original)
        with self.assertRaises(Hold):_original_comments([{'id':'old','body':'changed'}],pin)

class FooHostedRegistrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_selected_recipient_uses_registered_path_and_preserves_route(self):
        from unittest.mock import AsyncMock,patch
        from uif.provider_discovery import Adapter
        from uif.provider_pool import PoolSelection
        from uif.stokowski_foo_delivery_site import FooIndependentReviewer,bind_foo_independent_reviewer
        f=review_fixture.OrdinaryStockReviewerTest();f.setUp();self.addCleanup(f.doCleanups)
        generic=AsyncMock(side_effect=AssertionError('unregistered route'))
        port=FooIndependentReviewer(Adapter(f.route,AsyncMock(),lambda *_:None),generic,
            AsyncMock(return_value=f.author_port),read_hosted_reviewer=lambda *_:f.reviewer)
        with patch('uif.stokowski_trial_hosted_transport.bind_hosted_trial_sender',return_value=AsyncMock()) as bound:
            reserved=await bind_foo_independent_reviewer(object(),port)(f.stage,
                PoolSelection(f.route,f.observed,None),f.reservation)
        self.assertEqual(reserved.selected_route,f.route)
        self.assertIsNotNone(reserved.invoke.before_send)
        self.assertIs(bound.call_args.kwargs['enrollment'],f.enrollment)
        generic.assert_not_awaited()
    async def test_missing_recipient_cannot_fall_back_to_unregistered_sender(self):
        from unittest.mock import AsyncMock
        from uif.provider_discovery import Adapter
        from uif.provider_pool import PoolSelection
        from uif.stokowski_foo_delivery_site import FooIndependentReviewer,bind_foo_independent_reviewer
        f=review_fixture.OrdinaryStockReviewerTest();f.setUp();self.addCleanup(f.doCleanups)
        generic=AsyncMock();author=AsyncMock()
        port=FooIndependentReviewer(Adapter(f.route,AsyncMock(),lambda *_:None),generic,author,
            read_hosted_reviewer=lambda *_:None)
        self.assertIsNone(await bind_foo_independent_reviewer(object(),port)(f.stage,
            PoolSelection(f.route,f.observed,None),f.reservation))
        generic.assert_not_awaited();author.assert_not_awaited()
