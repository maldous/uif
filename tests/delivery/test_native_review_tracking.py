"""Narrow author review tracking settles only after both original receipts."""
import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import test_marked_successor_entry as fixture
import test_native_investigation_report as report_fixture
from uif.handoff_store import Hold, wire
from uif.stokowski_cloudflare.native import _native_report
from uif.stokowski_cloudflare.native_composition import _COMMENT_SLOTS, install_sinks
from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable


class NativeReviewTrackingTest(fixture.SuccessorEntryTest):
    finish_result = report_fixture.NativeInvestigationReportTest.finish_result

    def install_owner(self):
        saved, effects = [], []
        async def empty(*args, **kwargs):
            return None
        async def current_issue(owner, issue):
            return issue
        async def transition(owner, issue, event, *, assessed_input=None, settlement=None):
            self.assertIsNone(settlement)
            effects.append('transition')
            owner._issue_current_state[issue.id] = 'independent-review'
            await owner._announce_state(issue, 'independent-review', 1)
            owner.retry_attempts[issue.id] = SimpleNamespace(native_context=('offmenu','independent-review',1,self.scope))
            effects.append('schedule')
            return True
        async def settle(owner, issue, attempt):
            record = attempt.settlement_record
            record['attempted'] = True
            effects.append('attempted')
            await owner._transition(issue, 'complete', assessed_input=None, settlement=record)
            record['phase'] = 'complete'
            owner._save_settlement(issue, record)
            owner._finish_worker_bookkeeping(issue, attempt)
            return True
        def save(owner,issue,record):
            saved.append(dict(record))
            (self.case.path/'.stokowski/settlement.json').write_bytes(wire(record))
        namespace = {name:empty for name in _COMMENT_SLOTS}
        namespace.update(_publication_current_issue=current_issue, _reconcile=empty, _resume_settlement=settle, _transition=transition,
            _save_settlement=save,
            _schedule_retry=lambda *args, **kwargs:None)
        Owner = type('Owner', (), namespace)
        owner = Owner()
        owner.__dict__.update(vars(self.owner))
        self.owner = owner
        owner.retry_attempts = {}
        owner._announced_states = set()
        owner._settlement_path = lambda issue:self.case.path
        def finish(issue,attempt):
            effects.append('finish')
            owner.running.pop(issue.id,None)
            owner._tasks.pop(issue.id,None)
        owner._finish_worker_bookkeeping = Mock(side_effect=finish)
        owner._states_for = lambda issue:{
            'investigate':SimpleNamespace(transitions={'complete':'independent-review'}),
            'independent-review':self.review_stage}
        self.review_stage = SimpleNamespace(type='agent',permission_mode='plan',runner='cloudflare',publication=None)
        self.grant = replace(self.grant, attempts=(*self.grant.attempts,self.successor+'-auto-review'))
        self.case.item['review_of'] = {self.successor+'-auto-review':self.successor}
        module = SimpleNamespace(Orchestrator=Owner, LinearClient=lambda *args:None,
            publication_mod=SimpleNamespace(save=lambda *args:None), logger=Mock(),
            make_state_comment=lambda **kwargs:(
                '<!-- stokowski:state {"state": "independent-review", "run": 1, '
                '"timestamp": "2030-01-11T12:00:00+00:00", "workflow": "offmenu"} -->\n\n'
                '**[Stokowski]** Entering state: **independent-review** (run 1) · workflow `offmenu`'))
        install_sinks(module,self.native)
        self.native._successor_settlement_qualified=True
        return owner,saved,effects

    def original_record(self):
        content='{"summary":"Evidence found", "verdict":"approve"}'
        report={'summary':'Evidence found','verdict':'approve'}
        self.attempt.status='settling'
        self.attempt.result_text=_native_report(content)
        self.attempt.report=report
        self.attempt.report_posted=True
        self.attempt.settlement_record={'issue_id':self.issue.id,'identifier':self.issue.identifier,
            'state':'investigate','session_id':self.successor,'run':1,'scope_sha256':self.scope,
            'report':report,'report_posted':True,'phase':'transition','event':'complete',
            'target':'independent-review','result_text':self.attempt.result_text,'original_status':'succeeded'}
        return content

    async def ready(self):
        self.advance_claim();self.completed_workspace_fixture()
        owner,saved,effects=self.install_owner()
        context=self.enter(self.select())
        context.__enter__()
        self.native._seen_fences[self.issue.id]=self.claim.lease.fence
        self.addCleanup(context.__exit__,None,None,None)
        content=self.original_record()
        (self.case.path/'.stokowski/settlement.json').write_bytes(wire(self.attempt.settlement_record))
        await self.finish_result(content)
        self.native._slot.set('_publish_run_report')
        from uif.stokowski_cloudflare.native_composition import _LinearClient
        await _LinearClient(None,self.native).post_comment(self.issue.id,self.native._recipient_execution.get().report.body)
        return owner,saved,effects

    async def test_tracking_receipt_precedes_attempt_and_no_review_dispatch_or_release(self):
        owner,saved,effects=await self.ready()
        original=self.access._request
        def request(path,*args,**kwargs):
            result=original(path,*args,**kwargs)
            if path=='/v1/linear/comment':
                self.assertNotIn('attempted',self.attempt.settlement_record)
                raise AuthorityUnavailable('lost committed tracking reply')
            return result
        self.access._request=request
        self.assertTrue(await owner._resume_settlement(self.issue,self.attempt),getattr(self.attempt,'error',None))
        self.assertEqual(effects,['attempted','transition','schedule','finish'])
        self.assertEqual(self.attempt.settlement_record['phase'],'complete')
        from uif.stokowski_cloudflare.native_composition import workspace_recovery_digest
        self.assertEqual(self.native._private_postimages[self.issue.id],workspace_recovery_digest(self.case.path))
        self.assertEqual(self.calls.count('/v1/send'),1)
        self.assertEqual(self.calls.count('/v1/linear/comment'),2)
        self.assertFalse(any('/review/' in path or '/release' in path for path in self.calls))

    async def test_wrong_review_edge_and_nonplan_stage_hold_without_attempt(self):
        owner,saved,effects=await self.ready()
        for change in ('edge','plan','runner','publication'):
            self.case.item['review_of']={self.successor+'-auto-review':self.successor}
            self.review_stage.permission_mode='plan';self.review_stage.runner='cloudflare'
            self.review_stage.publication=None
            if change=='edge':self.case.item['review_of']={}
            if change=='plan':self.review_stage.permission_mode='default'
            if change=='runner':self.review_stage.runner='codex'
            if change=='publication':self.review_stage.publication={'role':'publish'}
            self.assertFalse(await owner._resume_settlement(self.issue,self.attempt))
            self.assertNotIn('attempted',self.attempt.settlement_record)
        self.assertEqual(effects,[])
        self.assertEqual(self.calls.count('/v1/linear/comment'),1)

    async def test_true_unknown_tracking_holds_without_attempt_or_replay(self):
        owner,saved,effects=await self.ready()
        original=self.access._request
        def request(path,*args,**kwargs):
            if path=='/v1/linear/comment':
                self.calls.append(path)
                raise AuthorityUnavailable('unknown tracking')
            return original(path,*args,**kwargs)
        self.access._request=request
        self.assertFalse(await owner._resume_settlement(self.issue,self.attempt))
        self.assertNotIn('attempted',self.attempt.settlement_record)
        self.assertEqual(effects,[])
        self.assertEqual(self.calls.count('/v1/linear/comment'),2)

    async def test_unknown_cold_tracking_has_no_write_and_cannot_create_clock(self):
        owner,saved,effects=await self.ready()
        permit=self.native._recipient_execution.get()
        token=self.native._recipient_execution.set(None)
        before={path.name:path.read_bytes() for path in self.journal.iterdir() if path.is_file()}
        try:
            self.assertFalse(await owner._resume_settlement(self.issue,self.attempt))
        finally:
            self.native._recipient_execution.reset(token)
        after={path.name:path.read_bytes() for path in self.journal.iterdir() if path.is_file()}
        self.assertEqual(before,after)
        self.assertNotIn('attempted',self.attempt.settlement_record)
        self.assertEqual(effects,[])
        self.assertEqual(self.calls.count('/v1/linear/comment'),1)

    async def test_changed_native_disk_and_missing_registered_task_hold_before_tracking(self):
        owner,saved,effects=await self.ready()
        disk=self.case.path/'.stokowski/settlement.json'
        original=disk.read_bytes()
        disk.write_bytes(wire(dict(self.attempt.settlement_record,report={'summary':'changed','verdict':'approve'})))
        self.assertFalse(await owner._resume_settlement(self.issue,self.attempt))
        disk.write_bytes(original)
        owner._tasks.pop(self.issue.id)
        self.assertFalse(await owner._resume_settlement(self.issue,self.attempt))
        self.assertEqual(effects,[])
        self.assertNotIn('attempted',self.attempt.settlement_record)
        self.assertEqual(self.calls.count('/v1/linear/comment'),1)

    async def test_pause_during_publication_reread_preserves_unattempted_original(self):
        owner,saved,effects=await self.ready()
        disk=self.case.path/'.stokowski/settlement.json'
        original_disk=disk.read_bytes()
        original_record=dict(self.attempt.settlement_record)
        async def pause_during_reread(issue):
            await asyncio.sleep(0)
            owner.pool.is_paused=lambda project:True
            return issue
        owner._publication_current_issue=pause_during_reread
        self.assertFalse(await owner._resume_settlement(self.issue,self.attempt))
        self.assertEqual(self.attempt.settlement_record,original_record)
        self.assertEqual(disk.read_bytes(),original_disk)
        self.assertEqual(effects,[])
        self.assertEqual(owner._issue_current_state[self.issue.id],'investigate')
        self.assertEqual(owner.retry_attempts,{})
        self.assertIs(owner.running[self.issue.id],self.attempt)
        self.assertNotIn('attempted',self.attempt.settlement_record)

    async def test_completion_during_publication_reread_does_not_transition_original(self):
        owner,saved,effects=await self.ready()
        async def complete_during_reread(issue):
            await asyncio.sleep(0)
            owner.completed.add(issue.id)
            return issue
        owner._publication_current_issue=complete_during_reread
        self.assertFalse(await owner._resume_settlement(self.issue,self.attempt))
        self.assertNotIn('attempted',self.attempt.settlement_record)
        self.assertEqual(effects,[])
        self.assertEqual(owner.retry_attempts,{})

    async def test_exact_review_publication_role_preserves_completed_postimage(self):
        owner,saved,effects=await self.ready()
        self.review_stage.publication={'role':'review'}
        self.assertTrue(await owner._resume_settlement(self.issue,self.attempt))
        from uif.stokowski_cloudflare.native_composition import workspace_recovery_digest
        self.assertEqual(self.native._private_postimages[self.issue.id],workspace_recovery_digest(self.case.path))
        self.assertEqual(effects,['attempted','transition','schedule','finish'])
