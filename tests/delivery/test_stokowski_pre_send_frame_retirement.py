import asyncio,hashlib
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock
from uif.effect_authority import Completion,ReleaseRequest,ReleaseReceipt,transition_request_sha256
from uif.handoff_store import digest,wire,Hold
from uif.stokowski_pre_send_frame_retirement import *
import test_stokowski_writable_author_runtime as fixture
import stokowski.publication as pub
from stokowski.models import RunAttempt
from stokowski.orchestrator import Orchestrator
class PreSendFrameTest(IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  f=fixture.WritableAuthorRuntimeTest();f.addCleanup=self.addCleanup;f.setUp();self.f=f;f.enter();f.remote.acquire.reset_mock()
  self.admission=f.admission;self.lease=f.claim.lease;self.workspace=f.workspace
  key=self.admission.assignment.claim(f.remote.identity).request_id;self.key=key
  marker=(f.evidence/(key+'.author-only-admission')).read_bytes()
  self.record={'issue_id':f.issue.id,'identifier':f.issue.identifier,'state':'investigate','run':1,'attempt':None,
   'kind':'worker','phase':'transition','original_status':'pending','scope_sha256':f.assignment.scope_sha256,
   'report':None,'result_text':'','report_posted':False,'publication_event':None,'assessed_input':None,
   'event':None,'target':None,'metrics':{'input_tokens':0,'output_tokens':0,'total_tokens':0},'session_id':None,
   'scoped_author_delivery':True,'scoped_author_original':{'attempt_id':f.claim.attempt_id,
    'scope_sha256':f.assignment.scope_sha256,'workspace_sha256':self.admission.placement_sha256}}
  (self.workspace/'.stokowski').mkdir(mode=0o700);pub.save(self.workspace,Path('.stokowski/settlement.json'),self.record)
  self.raw=read_frame(pub,self.workspace)
  self.technical=wire({'schema':'uif.technical-pre-provider-worker-failure/1','issue_id':f.issue.id,
   'generic_core_settlement_preserved':True,'generic_core_settlement_sha256':hashlib.sha256(self.raw).hexdigest(),
   'fence_sha256':digest(asdict(self.lease.fence)),'generation':1,'marker_sha256':hashlib.sha256(marker).hexdigest(),
   'control_flow':{'observed_invocation_sender_invoke_not_entered':True,'native_save_not_reached_after_guard_exception':True}})
  self.material={'schema':'uif.claimed-author-stopped-completion/1','disposition':'stopped-before-author',
   'fence':asdict(self.lease.fence),'attempt_id':f.claim.attempt_id,'claim_request_id':key,
   'admission_original_sha256':hashlib.sha256(marker).hexdigest(),'before_author_evidence_sha256':hashlib.sha256(self.technical).hexdigest()}
  self.completion=Completion(self.lease.fence,False,digest(self.material))
  request=ReleaseRequest(f.remote.identity,self.completion,digest({'release':asdict(self.completion)}))
  self.release=ReleaseReceipt(request.kind,request.request_id,transition_request_sha256(request),self.completion)
  self.registered=True;self.released=True;self.calls=[]
  def request(path,body=None,**kwargs):
   self.calls.append(path);self.assertEqual(path,'/v1/completion/read')
   return asdict(self.completion) if self.registered else None
  f.remote.transport=NS(request=request);f.remote.observe_release_in_realm=lambda *a:self.release if self.released else None
  self.owner=f.owner;self.attempt=RunAttempt(issue_id=f.issue.id,issue_identifier=f.issue.identifier,state_name='investigate',status='settling')
  self.attempt.settlement_record=dict(self.record);self.owner.running[f.issue.id]=self.attempt;self.owner.claimed.add(f.issue.id)
  self.owner._tasks={f.issue.id:asyncio.current_task()};self.owner._settlement_path=lambda issue:self.workspace
  self.owner._save_settlement=lambda issue,r:Orchestrator._save_settlement(self.owner,issue,r)
  self.owner._finish_worker_bookkeeping=Mock(side_effect=lambda issue,attempt:self.owner.running.pop(issue.id))
  self.composition=NS(remote=f.remote,ordinary_native_broker=lambda:NS(_owner=lambda _:(self.owner,asyncio.get_running_loop())))
  self.publication=NS(**{n:getattr(pub,n) for n in ('_open_scoped_directory','_read_regular_bytes','read')},scope=lambda _:f.assignment.scope_sha256)
 def retire(self):return retire_pre_send_frame(composition=self.composition,publication=self.publication,owner=self.owner,
  issue=self.f.issue,attempt=self.attempt,admission=self.admission,final_lease=self.lease,material=self.material,
  technical_bytes=self.technical,installation_sha256='1'*64)
 async def test_real_core_fd_and_released_retirement(self):
  self.assertEqual(validate_pre_send_frame(read_frame(pub,self.workspace),self.admission,self.lease,self.material,self.technical),self.record)
  self.assertTrue(self.retire());self.owner._finish_worker_bookkeeping.assert_called_once()
  self.assertNotIn(self.f.issue.id,self.owner.claimed)
  closed=pub.read(self.workspace,Path('.stokowski/settlement.json'))
  self.assertEqual(closed['phase'],'complete');self.assertEqual(closed['original_status'],'pending')
  self.assertIsNone(closed['event']);self.assertEqual(closed['result_text'],'')
  self.assertTrue(validated_retired_frame(pub,self.workspace,self.admission.workspace_directory,self.lease.fence,self.f.remote,'1'*64))
  proof=NS(request_id=self.key,generation=1,sha256=self.material['admission_original_sha256'])
  self.assertEqual(retirement_journal_names(self.workspace,self.admission.workspace_directory,(proof,),self.f.remote,'1'*64),{self.key+SUFFIX})
  self.f.remote.acquire.assert_not_called()
 async def test_no_completion_or_release_preserves_frame(self):
  for attribute in ('registered','released'):
   setattr(self,attribute,False);self.assertFalse(self.retire());setattr(self,attribute,True)
   self.assertEqual(read_frame(pub,self.workspace),self.raw)
   self.owner._finish_worker_bookkeeping.assert_not_called()
 async def test_save_failure_reconciles_disk_without_mutating_memory_first(self):
  old=self.owner._save_settlement
  self.owner._save_settlement=Mock(side_effect=OSError('beforewrite'))
  with self.assertRaises(OSError):self.retire()
  self.assertEqual(self.attempt.settlement_record,self.record)
  def lost(*args):old(*args);raise OSError('lost acknowledgement')
  self.owner._save_settlement=lost
  with self.assertRaises(OSError):self.retire()
  self.assertEqual(self.attempt.settlement_record,self.record)
  self.owner._save_settlement=old;self.assertTrue(self.retire())
  self.owner._finish_worker_bookkeeping.assert_called_once()
 async def test_unknown_intent_refuses_without_bookkeeping(self):
  pub.save(self.workspace,Path('.stokowski/settlement.json'),dict(self.record,provider_intent={'role':'author'}))
  with self.assertRaises(Hold):self.retire()
  self.owner._finish_worker_bookkeeping.assert_not_called()
