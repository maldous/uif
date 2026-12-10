"""Source-only final completion/release; external custody/authority are fixture ports."""
import asyncio
from dataclasses import asdict,replace
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from threading import Lock
from unittest.mock import Mock
import test_stokowski_control_normal_delivery as fixtures
from uif.effect_authority import Completion,ReleaseRequest,ReleaseReceipt,transition_request_sha256
from uif.handoff_store import Hold,digest
from uif.stokowski_normal_review_terminal import continuation_fingerprint
from uif.stokowski_normal_terminal_completion import (SCHEMA,validate_normal_terminal_completion,normal_terminal_completion_sha256)
from uif.stokowski_control_normal_terminal import bind_normal_terminal_completion
from uif.stokowski_normal_terminal_release import install_normal_terminal_release
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal,NativeTerminalReceipt

class Fixture:
 def setup(self,test):
  f=self.f=fixtures.ReclaimedNormalDeliveryControlTest();f.addCleanup=test.addCleanup;f.setUp()
  f.action(f.p.hint);f.claim=replace(f.claim,attempt_id=dict(f.grant.stage_attempts)['publish'])
  self.proof=f.action.read_original(f.p.hint)
  p=self.proof;binding=p.candidate.binding
  original=NativeTerminalOriginal('UIF',binding.issue_id,binding.issue,binding.run,binding.scope_sha256,
   binding.repo,binding.candidate,'publication-original','a'*64,'b'*64,'report-comment','Done')
  receipt=NativeTerminalReceipt(original.operation,digest(asdict(original)),'applied','c'*64)
  self.capture={'schema':SCHEMA,'current':{'project':'UIF','attempt_id':f.claim.attempt_id,'fence':asdict(f.claim.lease.fence)},
   'stage_attempts':[list(x) for x in p.stage_attempts],'continuation_sha256':continuation_fingerprint(p),
   'candidate_sha256':p.candidate_sha256,'terminal_original':asdict(original),'terminal_receipt':asdict(receipt),
   'settlement_sha256':'d'*64,'linear_assignment_sha256':'e'*64,'canonical_sha256':'f'*64,
   'acceptance':{'issue_id':binding.issue_id,'candidate':binding.candidate,'accepted':True,'witness_sha256':'1'*64}}

class ControlCompletionTests(unittest.TestCase):
 def setUp(self):
  self.x=Fixture();self.x.setup(self);self.f=self.x.f
  self.root=Path(self.enterContext(TemporaryDirectory()));self.root.chmod(0o700)
  self.originals={};self.mutations=0;self.lost=False
  def request(path,body,**kw):
   if path=='/v1/attest':
    self.mutations+=1;reply={'fact_sha256':digest(body['fact'])};self.originals[body['request_id']]=reply
    if self.lost:raise OSError('lost ack')
    return reply
   if path=='/v1/transition/original':return self.originals.get(body['request_id'])
   raise AssertionError(path)
  self.read=Mock(return_value=self.x.capture)
  self.issue=bind_normal_terminal_completion(read_continuation=self.f.action.read_original,read_terminal=self.read,
   transport=NS(request=request),journal_root=self.root,control_identity=self.f.control,
   installation_sha256=self.x.proof.installation_sha256,control_uid=__import__('os').geteuid())
 def test_independent_completion_once_and_lost_ack_reconciles_same_original(self):
  sha=normal_terminal_completion_sha256(self.x.capture);self.lost=True
  with self.assertRaises(OSError):self.issue(self.f.p.hint,sha)
  self.lost=False;reply=self.issue(self.f.p.hint,sha)
  self.assertTrue(reply['completion']['accepted']);self.assertEqual(reply['completion']['receipt_sha256'],sha)
  self.assertEqual(self.mutations,1);self.read.assert_called_once()
 def test_wrong_digest_or_nonapplied_terminal_never_registers_completion(self):
  with self.assertRaises(Hold):self.issue(self.f.p.hint,'0'*64)
  self.assertEqual(self.mutations,0)
  bad={**self.x.capture,'terminal_receipt':{**self.x.capture['terminal_receipt'],'outcome':'refused'}}
  self.read.return_value=bad
  with self.assertRaises(Hold):self.issue(self.f.p.hint,normal_terminal_completion_sha256(bad))
  self.assertEqual(self.mutations,0)

class NativeReleaseTests(unittest.IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.x=Fixture();self.x.setup(self);self.f=self.x.f
  tmp=Path(self.enterContext(TemporaryDirectory()));tmp.chmod(0o700);self.root=tmp
  self.path=tmp/self.x.proof.candidate.binding.issue;self.path.mkdir(mode=0o700)
  (self.path/'.git/uif-original-effects').mkdir(mode=0o700,parents=True)
  info=self.path.stat();self.proof=replace(self.x.proof,workspace=self.path,workspace_directory=(info.st_dev,info.st_ino))
  self.owner=NS(project_name='UIF',pool=None,_slot_held=set(),completed={self.f.p.hint.issue_id},running={},claimed=set(),_tasks={},
   cfg=NS(workspace=NS(resolved_root=lambda:tmp),tracker=NS(project_slug='fixture')))
  c=self.x.capture
  self.record={'phase':'complete','terminal_retired':True,'state':'publish','issue_id':self.f.p.hint.issue_id,
   'scope_sha256':self.f.p.hint.scope_sha256,'native_terminal_original':c['terminal_original'],
   'native_terminal_receipt':c['terminal_receipt']}
  self.publication=NS(read=Mock(return_value=self.record),scope=lambda _:self.f.p.hint.scope_sha256)
  async def fetch(*_):return NS(id=self.f.p.hint.issue_id,identifier=self.proof.candidate.binding.issue,state='Done')
  self.owner._ensure_linear_client=lambda:NS(fetch_issue=fetch)
  self.completion=None;self.receipt=None;self.physical_releases=0;self.lost=True
  self.now=1000
  self.remote=NS(identity=self.f.native,verify_claim=lambda *_:True,read_claim=lambda *_:self.f.claim,
   clock=lambda:datetime.fromtimestamp(self.now,timezone.utc))
  def request(path,body,**kw):
   if path=='/v1/completion/read':return self.completion
   raise AssertionError(path)
  self.remote.transport=NS(request=request)
  self.renewals=[]
  def renew(claim):
   self.assertEqual(claim,self.f.claim)
   self.renewals.append(claim)
   self.f.claim=replace(claim,lease=replace(claim.lease,expires_at=self.now+300))
   return self.f.claim
  self.remote.renew=renew
  def release(completion):
   if self.receipt is None:
    self.physical_releases+=1
    req=ReleaseRequest(self.f.native,completion,digest({'release':asdict(completion)}))
    self.receipt=ReleaseReceipt(req.kind,req.request_id,transition_request_sha256(req),completion)
    if self.lost:raise OSError('lost release ack')
   return self.receipt
  self.remote.release=release
  self.remote.historical_release_request=lambda completion:ReleaseRequest(self.f.native,completion,digest({'release':asdict(completion)}))
  self.remote.observe_release_in_realm=lambda request,realm:self.receipt
  self.composition=NS(remote=self.remote,_normal_delivery_lock=Lock(),_normal_deliveries={self.f.p.hint.issue_id:(self.proof,{},self.f.p.admission)},
   normal_delivery_proof=lambda *_:self.proof)
  async def capture(hint):return self.x.capture
  self.capture=capture
  def attest(hint,sha):
   self.completion={'fence':asdict(self.f.claim.lease.fence),'accepted':True,'receipt_sha256':sha}
   return {'completion':self.completion}
  self.attest=attest
 def install(self,composition):
  class Core:
   async def _tick(self):pass
  self.Core=Core
  return install_normal_terminal_release(composition,NS(Orchestrator=Core),read_terminal=self.capture,
   attest_completion=self.attest,issue_scopes={self.f.p.hint.issue_id:self.f.p.hint.scope_sha256},
   issue_identifiers={self.f.p.hint.issue_id:self.proof.candidate.binding.issue},publication=self.publication,
   journal_root=self.root,installation_sha256=self.proof.installation_sha256)
 async def test_cold_lost_release_ack_uses_original_without_active_claim_or_reissuing_completion(self):
  finish=self.install(self.composition)
  with self.assertRaises(OSError):await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.assertEqual(self.physical_releases,1)
  cold=NS(remote=self.remote,_normal_deliveries={},normal_delivery_proof=Mock(side_effect=AssertionError('active proof after release')))
  self.lost=False
  finish=self.install(cold)
  self.attest=Mock(side_effect=AssertionError('reissued Control completion'))
  await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.assertEqual(self.physical_releases,1)
  cold.normal_delivery_proof.assert_not_called()
  key=self.f.p.admission.assignment.claim(self.f.native).request_id
  self.assertTrue((self.path/'.git/uif-original-effects'/(key+'.released')).exists())
 async def test_unknown_or_wrong_completion_does_not_release(self):
  finish=self.install(self.composition)
  self.completion={'fence':asdict(self.f.claim.lease.fence),'accepted':False,'receipt_sha256':'0'*64}
  with self.assertRaisesRegex(Hold,'completion_unverified'):await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.assertEqual(self.physical_releases,0)

 async def test_existing_tick_respects_pause_and_other_project_before_any_finalization(self):
  from unittest.mock import AsyncMock
  self.capture=AsyncMock(side_effect=self.capture)
  self.install(self.composition)
  self.owner.pool=NS(is_paused=lambda _:True)
  await self.Core._tick(self.owner)
  self.capture.assert_not_awaited();self.assertEqual(self.physical_releases,0)
  self.owner.project_name='OffMenu';self.owner.pool=NS(is_paused=lambda _:False)
  await self.Core._tick(self.owner)
  self.capture.assert_not_awaited();self.assertEqual(self.physical_releases,0)
 async def test_unknown_control_ack_does_not_create_native_release(self):
  def unknown(*_):raise OSError('Control outcome unknown')
  self.attest=unknown
  finish=self.install(self.composition)
  with self.assertRaises(OSError):await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.assertEqual(self.physical_releases,0)

 async def test_bounded_capture_renews_only_same_owner_before_control_roundtrip(self):
  capture=self.capture
  async def slow_bound(hint):
   value=await capture(hint)
   self.now+=120
   return value
  self.capture=slow_bound;self.lost=False
  finish=self.install(self.composition)
  await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.assertEqual(len(self.renewals),2)
  self.assertTrue(all(row.lease.fence==self.proof.claim.lease.fence and row.attempt_id==self.f.claim.attempt_id
   for row in self.renewals))
  self.assertEqual(self.physical_releases,1)
 async def test_insufficient_renewal_window_holds_before_expensive_capture(self):
  from unittest.mock import AsyncMock
  self.capture=AsyncMock(side_effect=AssertionError('unbounded capture'))
  self.remote.renew=lambda claim:claim
  finish=self.install(self.composition)
  with self.assertRaisesRegex(Hold,'window_unavailable'):await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.capture.assert_not_awaited();self.assertEqual(self.physical_releases,0)

 async def test_heartbeat_renews_during_long_async_read_without_blocking_loop(self):
  from unittest.mock import patch
  renewed=asyncio.Event();loop=asyncio.get_running_loop();ordinary_renew=self.remote.renew
  def renew(claim):
   result=ordinary_renew(claim)
   if len(self.renewals)>=2:loop.call_soon_threadsafe(renewed.set)
   return result
  self.remote.renew=renew;capture=self.capture
  async def long_read(hint):
   self.now=1250
   await asyncio.wait_for(renewed.wait(),1)
   return await capture(hint)
  self.capture=long_read;self.lost=False
  with patch('uif.stokowski_normal_terminal_release._HEARTBEAT_SECONDS',0.01):
   await self.install(self.composition)(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.assertGreaterEqual(len(self.renewals),2);self.assertEqual(self.physical_releases,1)

class NativeCaptureDelegationTests(unittest.IsolatedAsyncioTestCase):
 async def test_authenticated_reader_carries_twice_observed_deployment_without_outer_probe_duplication(self):
  from unittest.mock import AsyncMock
  from uif.stokowski_normal_terminal_completion import build_native_normal_terminal_completion
  await NativeReleaseTests.asyncSetUp(self)
  self.owner.completed.clear()
  c=self.x.capture
  record={'phase':'complete','terminal_retired':True,'state':'publish','issue_id':self.f.p.hint.issue_id,
   'scope_sha256':self.f.p.hint.scope_sha256,'native_terminal_original':c['terminal_original'],
   'native_terminal_receipt':c['terminal_receipt'],
   'terminal_readback':{'id':self.f.p.hint.issue_id,'state':'Done'}}
  row={'original':c['terminal_original'],'receipt':c['terminal_receipt'],'settlement_sha256':digest(record),
   'linear_assignment_sha256':c['linear_assignment_sha256'],'deployment_proof':{
    'schema':'uif.retired-terminal-deployment-evidence/1','acceptance':c['acceptance'],'canonical_sha256':c['canonical_sha256']}}
  retired=AsyncMock(return_value=row);outer=AsyncMock(side_effect=AssertionError('duplicated probe'))
  publication=NS(read=Mock(return_value=record))
  capture=build_native_normal_terminal_completion(composition=self.composition,publication=publication,
   owner=lambda _:self.owner,read_retired_terminal=retired,read_deployed_acceptance=outer)
  value=await capture(self.f.p.hint)
  self.assertEqual(value['acceptance'],c['acceptance']);retired.assert_awaited_once();outer.assert_not_awaited()
  self.assertEqual(self.owner.completed,set())
  row['deployment_proof']['schema']='unknown'
  with self.assertRaisesRegex(Hold,'deployment_reader'):await capture(self.f.p.hint)

class ColdPrepacketTests(unittest.IsolatedAsyncioTestCase):
 asyncSetUp=NativeReleaseTests.asyncSetUp
 install=NativeReleaseTests.install
 async def test_cold_done_without_completed_cache_requests_only_enrolled_original_restore(self):
  self.owner.completed.clear()
  self.composition._normal_deliveries.clear()
  self.composition.normal_delivery_proof=Mock(return_value=None)
  self.composition.request_normal_delivery_restore=Mock(return_value=True)
  self.lost=False
  finish=self.install(self.composition)
  await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.composition.request_normal_delivery_restore.assert_called_once()
  args=self.composition.request_normal_delivery_restore.call_args.args
  self.assertIs(args[0],self.owner);self.assertEqual(args[1].state,'Done')
  self.assertEqual(self.owner.completed,set());self.assertEqual(self.physical_releases,0)
  self.composition._normal_deliveries[self.f.p.hint.issue_id]=(self.proof,{},self.f.p.admission)
  self.composition.normal_delivery_proof=Mock(return_value=self.proof)
  await finish(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.assertEqual(self.owner.completed,set());self.assertEqual(self.physical_releases,1)
 async def test_nonterminal_or_unretired_checkpoint_never_hydrates_or_reads_tracker(self):
  self.owner.completed.clear();self.record['terminal_retired']=False
  self.composition.request_normal_delivery_restore=Mock()
  self.owner._ensure_linear_client=Mock(side_effect=AssertionError('nonretired tracker read'))
  await self.install(self.composition)(self.owner,self.f.p.hint.issue_id,self.f.p.hint.scope_sha256)
  self.composition.request_normal_delivery_restore.assert_not_called();self.assertEqual(self.physical_releases,0)
