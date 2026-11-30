from dataclasses import asdict, replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare import ordinary_guarded_evaluator as adapter
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody, verified_review_verdict
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationReceipt, ReviewEvaluationRequest
import test_ordinary_review_evidence as fixtures


class GuardedEvaluatorTest(unittest.TestCase):
    def setUp(self):
        directory=TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root=Path(directory.name).resolve()
        self.case=fixtures.OrdinaryReviewEvidenceTest()
        self.case.setUp()
        self.custody=ReviewCustody(self.root,self.case.reviewer,os.geteuid(),os.geteuid()+1)
        self.prov={'profile':'existing-read-only-runner'}
        self.profile=adapter.GuardedEvaluatorProfile(os.geteuid(),'a'*64,'b'*64,'c'*64,digest(self.prov),
            'e'*64,str(self.root),str(self.root),'approved-model','medium')
        pins=asdict(verified_review_verdict(self.custody,self.case.current,verdict=False))
        del pins['accepted']
        self.req=ReviewEvaluationRequest('1'*64,digest(pins),self.case.signal,self.case.reviewer,
                                          self.profile.fingerprint())
        packet={'review_original':self.req.original_id,'body':'guard-owned exact input'}
        self.prepared=adapter.PreparedGuardedEvaluation(self.req,os.geteuid(),'a'*64,'b'*64,'c'*64,'e'*64,
            str(self.root),str(self.root),packet,digest(packet))
        self.runner=Mock()
        self.runner.provenance.return_value=self.prov
        self.runner.run.return_value={'accepted':True}  # Not evidence.
        self.prepare=Mock(return_value=self.prepared)
        self.observe=Mock(return_value=None)
        self.stop=Mock();self.resources=Mock()
        self.submit,self.read=adapter.bind_guarded_evaluator(custody=self.custody,profile=self.profile,
            host_runner=self.runner,prepare_guarded=self.prepare,observe_guarded=self.observe,
            stop=self.stop,resource_check=self.resources)

    def test_keeps_existing_mode_and_requires_authenticated_receipt(self):
        self.assertIsNone(self.submit(self.req,self.case.current))
        self.runner.run.assert_called_once_with(workspace=self.root,directory=self.root,
            request=self.prepared.runner_request,mode='read-only',stop=self.stop,resource_check=self.resources,
            model=self.profile.model,effort=self.profile.effort)
        exact=ReviewEvaluationReceipt(self.req,'run-1',True)
        self.observe.return_value=exact
        self.assertIs(self.read(self.req),exact)
        self.runner.run.assert_called_once()

    def test_changed_roles_guard_model_payload_or_path_never_launch(self):
        for field,value in [('reviewer_uid',self.custody.native_uid),('guard_sha256','0'*64),
                            ('runtime_sha256','0'*64),('dropper_sha256','0'*64),('role_policy_sha256','0'*64),
                            ('runner_request',{'new':'injected'}),('workspace','/tmp')]:
            with self.subTest(field=field),self.assertRaises(Hold):
                self.prepare.return_value=replace(self.prepared,**{field:value})
                self.submit(self.req,self.case.current)
        self.runner.run.assert_not_called()

    def test_mismatched_current_original_or_unauthenticated_receipt_is_refused(self):
        with self.assertRaises(Hold):
            self.submit(self.req,replace(self.case.current,result_text='altered'))
        self.runner.run.assert_not_called()
        self.observe.return_value=ReviewEvaluationReceipt(replace(self.req,evidence_sha256='0'*64), 'run-2',True)
        with self.assertRaises(Hold):
            self.read(self.req)
        self.runner.run.assert_not_called()


    def test_pinned_profile_read_and_bind_are_effect_free(self):
        record = self.root / 'ordinary-no-write-profile.json'
        record.write_bytes(wire({'schema': 'uif.ordinary-guarded-evaluator/1', **asdict(self.profile)}))
        record.chmod(0o600)
        self.assertEqual(adapter.read_registered_guarded_profile(self.custody, self.profile.fingerprint()),
                         self.profile)
        self.assertTrue(callable(adapter.bind_registered_guarded_review_worker(
            custody=self.custody, profile_sha256=self.profile.fingerprint(), host_runner=self.runner,
            prepare_guarded=self.prepare, observe_guarded=self.observe,
            resolve_current=lambda signal: self.case.current, stop=self.stop,
            resource_check=self.resources)))
        self.runner.run.assert_not_called()
        self.prepare.assert_not_called()
        self.observe.assert_not_called()
        with self.assertRaisesRegex(Hold, 'ordinary_guarded_evaluator_profile_pin'):
            adapter.read_registered_guarded_profile(self.custody, '0' * 64)
        record.chmod(0o644)
        with self.assertRaisesRegex(Hold, 'authority_handoff_receipt_custody'):
            adapter.read_registered_guarded_profile(self.custody, self.profile.fingerprint())


    def test_registered_runner_readback_checks_real_mode_without_evaluating(self):
        record = self.root / 'ordinary-no-write-profile.json'
        record.write_bytes(wire({'schema': 'uif.ordinary-guarded-evaluator/1',
                                **asdict(self.profile)}))
        record.chmod(0o600)
        self.assertEqual(adapter.verify_registered_guarded_runner(
            self.custody, self.profile.fingerprint(), host_runner=self.runner), {
                'profile_sha256': self.profile.fingerprint(),
                'runner_provenance_sha256': digest(self.prov),
                'status': 'runner_verified_not_evaluated',
            })
        self.runner.provenance.assert_called_once_with('read-only')
        self.runner.run.assert_not_called()
        self.prepare.assert_not_called()
        self.observe.assert_not_called()
        self.runner.provenance.return_value = {'profile': 'changed'}
        with self.assertRaisesRegex(Hold, 'ordinary_guarded_evaluator_runner'):
            adapter.verify_registered_guarded_runner(
                self.custody, self.profile.fingerprint(), host_runner=self.runner)
        self.runner.run.assert_not_called()

    def test_registered_runner_readback_refuses_wrong_pin_before_runner_access(self):
        record = self.root / 'ordinary-no-write-profile.json'
        record.write_bytes(wire({'schema': 'uif.ordinary-guarded-evaluator/1',
                                **asdict(self.profile)}))
        record.chmod(0o600)
        with self.assertRaisesRegex(Hold, 'ordinary_guarded_evaluator_profile_pin'):
            adapter.verify_registered_guarded_runner(
                self.custody, '0' * 64, host_runner=self.runner)
        self.runner.provenance.assert_not_called()
        self.runner.run.assert_not_called()

    def test_registration_is_create_only_and_identical_original_is_safe(self):
        expected = self.profile.fingerprint()
        raw = wire({'schema': 'uif.ordinary-guarded-evaluator/1', **asdict(self.profile)})
        leaf = self.root / 'ordinary-no-write-profile.json'
        with self.assertRaisesRegex(Hold, 'ordinary_guarded_evaluator_profile_pin'):
            adapter.register_guarded_profile(self.custody, raw, expected_sha256='0' * 64)
        self.assertFalse(leaf.exists())
        first = adapter.register_guarded_profile(self.custody, raw, expected_sha256=expected)
        self.assertEqual(first, {'profile_sha256': expected, 'status': 'registered_not_evaluated'})
        self.assertEqual(adapter.register_guarded_profile(self.custody, raw, expected_sha256=expected),
                         first)
        other = replace(self.profile, effort='low')
        changed = wire({'schema': 'uif.ordinary-guarded-evaluator/1', **asdict(other)})
        with self.assertRaisesRegex(Hold, 'ordinary_guarded_evaluator_profile_changed'):
            adapter.register_guarded_profile(self.custody, changed,
                                             expected_sha256=other.fingerprint())
        self.assertEqual(leaf.read_bytes(), raw)
        self.assertEqual(leaf.stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.root.iterdir()), [leaf])
        self.runner.run.assert_not_called()
        self.prepare.assert_not_called()
        self.observe.assert_not_called()
