"""Typed checkpoint readback keeps native prompt bytes stable without a rewrite."""
import asyncio
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, AsyncMock

import test_native_remote_authority as fixture
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_cloudflare.review_checkpoint import install_checkpoint_reuse, reuse_checkpoint


class NativeReviewCheckpointTest(IsolatedAsyncioTestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)
        (self.path/'.stokowski').mkdir(mode=0o700)
        self.issue=SimpleNamespace(id=fixture.ISSUE,identifier='OFF-1')
        self.author='cf-intake-fixture-investigate';self.reviewer=self.author+'-auto-review'
        self.grant=replace(fixture.GRANT,attempts=('cf-intake-fixture-assess',self.author,self.reviewer))
        self.claim=replace(fixture.RECORD,attempt_id=self.reviewer)
        self.record={'attempt':self.reviewer,'review_of':self.author,'reviewer_project':'UIF',
                     'scope_sha256':self.grant.scope_sha256}
        self.attempt=SimpleNamespace(state_name='independent-review',workers_ai_review=self.record)
        self.owner=SimpleNamespace(project_name='OffMenu',running={self.issue.id:self.attempt},
            _tasks={self.issue.id:'fixture-task'},claimed={self.issue.id},completed=set(),_pending_gates={},
            _issue_state_runs={self.issue.id:1},_issue_current_state={self.issue.id:'independent-review'},
            pool=SimpleNamespace(is_paused=lambda project:False))
        self.item={'review_of':{self.reviewer:self.author},
                   'fresh_assessment':{'attempt_id':'cf-intake-fixture-assess'}}
        self.binding={'issue':self.issue.identifier,'issue_id':self.issue.id,'state':'independent-review',
            'run':1,'scope_sha256':self.grant.scope_sha256,'kind':'source-free','candidate':self.issue.id,
            'invocation':'a'*32,'human_context_sha256':'b'*64}
        self.file=self.path/'.stokowski/review-binding.json'
        self.file.write_bytes(wire(self.binding))
        self.file.chmod(0o600)
        self.candidate={'kind':'uif.native-review-candidate/1','issue_id':self.issue.id,
            'scope_sha256':self.grant.scope_sha256,'source':asdict(self.grant.source),
            'candidate_tree':None,'author_attempt_id':self.author,'review_attempt_id':self.reviewer,
            'review_prompt_sha256':'e'*64}
        self.proof={'checkpoint_kind':'source-free-binding/1','fence':asdict(self.claim.lease.fence),
            'candidate':self.candidate,'candidate_sha256':digest(self.candidate),
            'checkpoint_receipt_sha256':sha256(self.file.read_bytes()).hexdigest()}
        self.publication=SimpleNamespace(BINDING=Path('.stokowski/review-binding.json'),
            scope=lambda issue:self.grant.scope_sha256,source_free_clean=lambda path:True,
            human_context=lambda comments:'b'*64,save=Mock(),source_free_checkpoint=Mock(return_value='legacy fresh', _uif_checkpoint_reuse=False))
        self.composition=SimpleNamespace(_running=ContextVar('pair',default=(self.grant,self.claim)),
            _review_checkpoint_context=ContextVar('owner',default=(self.owner,self.issue,self.record)),
            installation=lambda:{'assignments':{self.issue.id:self.item}},
            verify_workspace=lambda *args:self.path,current=lambda issue:self.claim,
            remote=SimpleNamespace(clock=lambda:fixture.NOW,transport=SimpleNamespace(request=Mock(side_effect=lambda *args:self.proof))))
        self.composition._seen_fences={self.issue.id:self.claim.lease.fence}
        from uif.stokowski_cloudflare.native_composition import workspace_recovery_digest
        self.composition._private_postimages={self.issue.id:workspace_recovery_digest(self.path)}
        self.context=(self.owner,self.issue,self.record)

    def reuse(self):
        if self.owner._tasks.get(self.issue.id) == 'fixture-task':
            self.owner._tasks[self.issue.id]=asyncio.current_task()
        return reuse_checkpoint(self.publication,self.composition,self.context,(self.grant,self.claim),
            self.item,self.path,self.issue,1,[])

    async def test_exact_authenticated_checkpoint_returns_original_without_rewrite(self):
        before=(self.file.read_bytes(),self.file.stat().st_ino,self.file.stat().st_mtime_ns)
        first=self.reuse();second=self.reuse()
        self.assertEqual(first,self.binding);self.assertEqual(second,first)
        self.assertEqual((self.file.read_bytes(),self.file.stat().st_ino,self.file.stat().st_mtime_ns),before)
        self.publication.save.assert_not_called()
        self.publication.source_free_checkpoint.assert_not_called()

    async def test_untyped_or_mismatched_proof_refuses_without_rewrite(self):
        original=deepcopy(self.proof);before=self.file.read_bytes()
        for change in ('untyped','sha','author','tree','source-overlay','scope'):
            self.proof=deepcopy(original)
            if change=='untyped':self.proof.pop('checkpoint_kind')
            if change=='sha':self.proof['checkpoint_receipt_sha256']='0'*64
            if change=='author':self.proof['candidate']['author_attempt_id']='other'
            if change=='tree':self.proof['candidate']['candidate_tree']='1'*40
            if change=='source-overlay':self.proof['candidate']['source_candidate_sha256']='a'*64
            if change=='scope':self.proof['candidate']['scope_sha256']='a'*64
            self.proof['candidate_sha256']=digest(self.proof['candidate'])
            with self.subTest(change=change),self.assertRaises(Hold):self.reuse()
        self.assertEqual(self.file.read_bytes(),before)

    async def test_changed_human_context_invocation_and_custody_refuse(self):
        before=self.file.read_bytes()
        self.publication.human_context=lambda comments:'c'*64
        with self.assertRaisesRegex(Hold,'binding_changed'):self.reuse()
        self.publication.human_context=lambda comments:'b'*64
        self.file.write_bytes(wire(dict(self.binding,invocation='f'*32)))
        with self.assertRaises(Hold):self.reuse()
        self.file.write_bytes(before)
        self.file.chmod(0o666)
        with self.assertRaises(Hold):self.reuse()

    async def test_paused_stale_or_unregistered_owner_refuses(self):
        self.owner.pool.is_paused=lambda project:True
        with self.assertRaises(Hold):self.reuse()
        self.owner.pool.is_paused=lambda project:False
        self.claim=replace(self.claim,attempt_id=self.author)
        with self.assertRaises(Hold):self.reuse()
        self.claim=replace(fixture.RECORD,attempt_id=self.reviewer)
        self.owner._tasks.clear()
        with self.assertRaises(Hold):self.reuse()

    async def test_unprotected_calls_keep_legacy_fresh_behavior(self):
        original=self.publication.source_free_checkpoint
        self.composition._running.set(None)
        install_checkpoint_reuse(self.publication,self.composition)
        self.assertEqual(self.publication.source_free_checkpoint(self.path,self.issue,1,[]),'legacy fresh')
        original.assert_called_once_with(self.path,self.issue,1,[])

    async def test_protected_call_rejects_unknown_native_source(self):
        install_checkpoint_reuse(self.publication,self.composition)
        with self.assertRaisesRegex(Hold,'native_source'):
            self.publication.source_free_checkpoint(self.path,self.issue,1,[])

    async def test_binding_changed_during_final_owner_recheck_is_refused(self):
        reads=0
        def current(issue):
            nonlocal reads
            reads+=1
            if reads==2:
                self.file.write_bytes(wire(dict(self.binding,invocation='f'*32)))
            return self.claim
        self.composition.current=current
        with self.assertRaisesRegex(Hold,'bytes_changed'):self.reuse()
        self.publication.save.assert_not_called()

    async def test_preparation_callback_uses_existing_reconcile_after_original_reads(self):
        from uif.stokowski_cloudflare.native_composition import NativeComposition
        calls=[]
        async def pending(owner):calls.append('pending')
        def late(owner):calls.append('late')
        async def prepare(owner):calls.append('prepare')
        owner=object()
        composed=SimpleNamespace(receive_pending=pending,receive_late_completions=late,
                                 _prepare_marked_reviews=prepare)
        await NativeComposition.reconcile_originals(composed,owner,Mock())
        self.assertEqual(calls,['pending','late','prepare'])
        composed._prepare_marked_reviews=AsyncMock(side_effect=Hold('held exact original'))
        await NativeComposition.reconcile_originals(composed,owner,Mock())
        composed._prepare_marked_reviews.assert_awaited_once_with(owner)

    async def test_prepared_checkpoint_is_exact_idempotent_and_rejects_other_original(self):
        import json
        from uif.stokowski_cloudflare.review_checkpoint import retain_prepared_checkpoint
        self.file.unlink()
        exact=(json.dumps(self.binding,sort_keys=True,indent=2)+'\n').encode()
        verify=Mock()
        first=retain_prepared_checkpoint(self.path,exact,verify)
        before=(self.file.stat().st_ino,self.file.stat().st_mtime_ns,self.file.read_bytes())
        self.assertEqual(retain_prepared_checkpoint(self.path,exact,verify),first)
        self.assertEqual((self.file.stat().st_ino,self.file.stat().st_mtime_ns,self.file.read_bytes()),before)
        different=(json.dumps(dict(self.binding,invocation='f'*32),sort_keys=True,indent=2)+'\n').encode()
        with self.assertRaisesRegex(Hold,'original_changed'):
            retain_prepared_checkpoint(self.path,different,verify)
        self.assertEqual(self.file.read_bytes(),exact)
        self.assertEqual(first.producer_sha256,sha256(exact).hexdigest())

    async def test_prepared_checkpoint_refuses_bad_custody_and_failed_owner_check(self):
        import json
        from uif.stokowski_cloudflare.review_checkpoint import retain_prepared_checkpoint
        self.file.unlink()
        exact=(json.dumps(self.binding,sort_keys=True,indent=2)+'\n').encode()
        (self.path/'.stokowski').chmod(0o770)
        with self.assertRaisesRegex(Hold,'custody'):
            retain_prepared_checkpoint(self.path,exact,Mock())
        self.assertFalse(self.file.exists())
        (self.path/'.stokowski').chmod(0o700)
        with self.assertRaisesRegex(Hold,'owner_changed'):
            retain_prepared_checkpoint(self.path,exact,Mock(side_effect=Hold('owner_changed')))
        self.assertFalse(self.file.exists())

    async def test_authenticated_prepared_original_materializes_once_without_new_invocation(self):
        import json
        from uif.stokowski_cloudflare.native_composition import _retain_handoff_original, workspace_recovery_digest
        self.file.unlink()
        exact=(json.dumps(self.binding,sort_keys=True,indent=2)+'\n').encode()
        self.proof['checkpoint_receipt_sha256']=sha256(exact).hexdigest()
        request_id=digest({'kind':'uif.native-review-bind/1','fence':asdict(self.claim.lease.fence),
                           'review_attempt_id':self.reviewer})
        (self.path/'.git').mkdir(mode=0o700)
        _retain_handoff_original(self.path/'.git/uif-original-effects',request_id+'.review-checkpoint',exact,8192)
        self.composition._private_postimages[self.issue.id]=workspace_recovery_digest(self.path)
        self.assertEqual(self.reuse(),self.binding)
        before=(self.file.stat().st_ino,self.file.stat().st_mtime_ns,self.file.read_bytes())
        self.assertEqual(self.reuse(),self.binding)
        self.assertEqual((self.file.stat().st_ino,self.file.stat().st_mtime_ns,self.file.read_bytes()),before)
        self.assertEqual(self.composition._private_postimages[self.issue.id],workspace_recovery_digest(self.path))
        self.publication.save.assert_not_called()

    async def test_absent_prepared_original_is_held_without_materializing(self):
        from uif.stokowski_cloudflare.native_composition import workspace_recovery_digest
        self.file.unlink()
        (self.path/'.git').mkdir(mode=0o700)
        (self.path/'.git/uif-original-effects').mkdir(mode=0o700)
        self.composition._private_postimages[self.issue.id]=workspace_recovery_digest(self.path)
        with self.assertRaises(FileNotFoundError):self.reuse()
        self.assertFalse(self.file.exists())

    async def test_refetched_issue_matches_scope_without_replacing_original_attempt(self):
        self.context=(self.owner,SimpleNamespace(id=self.issue.id,identifier=self.issue.identifier),self.record)
        self.assertEqual(self.reuse(),self.binding)
        reads=0
        def replace_attempt(issue):
            nonlocal reads
            reads+=1
            if reads==2:
                self.owner.running[issue]=SimpleNamespace(state_name='independent-review',workers_ai_review=self.record)
            return self.claim
        self.composition.current=replace_attempt
        with self.assertRaisesRegex(Hold,'native_owner'):self.reuse()
