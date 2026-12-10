"""Successor transport/stage custody: genuine DTOs, external authority fixtures only."""
from copy import deepcopy
from dataclasses import replace
from unittest import TestCase
import test_stokowski_control_normal_delivery as control_fixture
from uif.effect_authority import Lease,ReleaseReceipt
from uif.handoff_store import Hold,decode,wire
from uif.stokowski_cloudflare.ordinary_grant_caller import FirstOrdinaryGrant
from uif.stokowski_control_normal_delivery import ReclaimedOrdinaryGrant
from uif.stokowski_normal_delivery_transport import continuation_document,parse_continuation

class ReclaimedTransportTests(TestCase):
 def fixture(self,reclaimed=True):
  f=control_fixture.ReclaimedNormalDeliveryControlTest() if reclaimed else control_fixture.NormalDeliveryControlTest()
  f.addCleanup=self.addCleanup;f.setUp();return f
 def roundtrip(self,proof):return parse_continuation(decode(wire(continuation_document(proof)),limit=65536))
 def test_successor_roundtrip_preserves_predecessor_without_first_grant_pin(self):
  f=self.fixture();proof=f.action(f.p.hint);restored=self.roundtrip(proof)
  self.assertEqual(restored,proof);self.assertIs(type(restored.grant.first),ReclaimedOrdinaryGrant)
  self.assertIs(type(restored.grant.first.previous),Lease);self.assertIs(type(restored.grant.first.previous_release),ReleaseReceipt)
  self.assertEqual(restored.assignment.previous_completion_sha256,restored.grant.first.previous_release.completion.receipt_sha256)
  self.assertIsNone(restored.assignment.expected_grant_sha256)
  self.assertEqual(restored.grant.body()['stopped_predecessor'],f.grant.first.stopped_predecessor);f.verify(restored)
 def test_first_flow_keeps_exact_gen1_document(self):
  f=self.fixture(False);proof=f.action(f.p.hint);doc=continuation_document(proof)
  self.assertIs(type(self.roundtrip(proof).grant.first),FirstOrdinaryGrant)
  self.assertNotIn('stopped_predecessor',proof.grant.body());self.assertNotIn('previous',doc['grant']['first'])
  self.assertEqual(self.roundtrip(proof),proof)
 def test_missing_or_changed_stopped_material_is_not_accepted(self):
  f=self.fixture();doc=decode(wire(continuation_document(f.action(f.p.hint))),limit=65536);cases=[]
  bad=deepcopy(doc);del bad['grant']['first']['stopped_predecessor'];cases.append(bad)
  bad=deepcopy(doc);bad['grant']['first']['stopped_predecessor']['workspace_quiescence_sha256']='0'*64;cases.append(bad)
  bad=deepcopy(doc);bad['assignment']['previous_completion_sha256']='0'*64;cases.append(bad)
  bad=deepcopy(doc);bad['grant']['first']['previous_release']['completion']['accepted']=True;cases.append(bad)
  for bad in cases:
   with self.subTest(change=bad),self.assertRaises((Hold,ValueError,TypeError)):parse_continuation(bad)
 def test_successor_cannot_be_stripped_into_false_first_grant(self):
  f=self.fixture();doc=decode(wire(continuation_document(f.action(f.p.hint))),limit=65536)
  for key in ['previous','previous_release','previous_grant_sha256','stopped_predecessor']:del doc['grant']['first'][key]
  doc['assignment']['previous']=None;doc['assignment']['previous_completion_sha256']=None
  with self.assertRaisesRegex(Hold,'first_generation'):parse_continuation(doc)
 def test_later_generation_or_reused_predecessor_lease_is_not_this_successor(self):
  f=self.fixture();doc=decode(wire(continuation_document(f.action(f.p.hint))),limit=65536)
  for field,value in [('generation',3),('lease_id',f.grant.first.previous.fence.lease_id)]:
   bad=deepcopy(doc);bad['claim']['lease']['fence'][field]=value
   with self.subTest(field=field),self.assertRaisesRegex(Hold,'reclaimed_generation'):parse_continuation(bad)

class ReclaimedNativeStageTests(TestCase):
 def setUp(self):
  import os,subprocess
  from pathlib import Path
  from tempfile import TemporaryDirectory
  from threading import Lock
  from types import SimpleNamespace
  from dataclasses import asdict,fields
  from hashlib import sha256
  from datetime import datetime,timezone
  from uif.effect_authority import Completion,ReleaseRequest,SourcePin,transition_request_sha256
  from uif.handoff_store import digest
  from uif.stokowski_control_normal_delivery import ApprovedNormalDeliveryPlan
  from uif.stokowski_cloudflare.native_composition import _clean_git_environment,workspace_recovery_digest
  self.f=control_fixture.NormalDeliveryControlTest();self.f.addCleanup=self.addCleanup;self.f.setUp();f=self.f
  tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);parent=Path(tmp.name);parent.chmod(0o700)
  root=parent/f.p.admission.issue_identifier;root.mkdir(mode=0o700);self.root=root
  env=_clean_git_environment()
  def git(*args):return subprocess.check_output(['git','-C',str(root),*args],env=env,stderr=subprocess.DEVNULL,text=True).strip()
  git('init','-b','develop');git('config','user.name','Test');git('config','user.email','test@example.invalid')
  git('config','commit.gpgsign','false');git('remote','add','origin','https://github.com/maldous/uif.git')
  (root/'owned.txt').write_text('base\n');git('add','owned.txt');git('commit','-m','base')
  base=git('rev-parse','HEAD');source=SourcePin('maldous/uif','develop',base,base,git('rev-parse','HEAD^{tree}'))
  info=root.stat();placement={'path':str(root),'device':info.st_dev,'inode':info.st_ino,
   'git_config_sha256':sha256((root/'.git/config').read_bytes()).hexdigest(),
   'prepared_tree_sha256':workspace_recovery_digest(root)}
  self.receipt={'workspace':placement,'workspace_receipt_sha256':digest(placement)}
  first=replace(f.grant.first,source=source)
  previous=replace(f.claim.lease,fence=replace(f.claim.lease.fence,source=source))
  stopped={'schema':'uif.claimed-author-stopped-completion/1','disposition':'stopped-before-author',
   'fence':asdict(previous.fence),'attempt_id':first.attempt_id,'claim_request_id':'original-claim',
   'grant_sha256':digest(first.body()['grant']),'admission_original_sha256':'1'*64,
   'before_author_evidence_sha256':'2'*64,'workspace_quiescence_sha256':'3'*64}
  completion=Completion(previous.fence,False,digest(stopped));release=ReleaseRequest(f.native,completion,digest({'release':asdict(completion)}))
  receipt=ReleaseReceipt(release.kind,release.request_id,transition_request_sha256(release),completion)
  successor=replace(first,request_id='successor-grant',attempt_id='reclaimed-author',reconstruction_sha256='7'*64)
  reclaimed=ReclaimedOrdinaryGrant(**{x.name:getattr(successor,x.name) for x in fields(FirstOrdinaryGrant)},
   previous=previous,previous_release=receipt,previous_grant_sha256=stopped['grant_sha256'],stopped_predecessor=stopped)
  assignment=replace(f.p.admission.assignment,source=source,attempts=(successor.attempt_id,),
   reconstruction_sha256=successor.reconstruction_sha256,previous=previous,
   previous_completion_sha256=completion.receipt_sha256,expected_grant_sha256=None)
  f.p.admission=replace(f.p.admission,assignment=assignment,workspace=root,
   workspace_directory=(info.st_dev,info.st_ino),approved_paths=('owned.txt',),placement_sha256=digest(placement))
  f.grant=replace(f.grant,first=reclaimed,stage_attempts=(('investigate',successor.attempt_id),
   ('independent-review','review-original'),('publish','publish-original')))
  f.plan=ApprovedNormalDeliveryPlan(f.p.admission,f.grant)
  f.claim=replace(f.claim,attempt_id=successor.attempt_id,lease=replace(previous,
   fence=replace(previous.fence,generation=2,lease_id='reclaimed-lease')))
  observed=f.p.source.return_value;f.p.source.return_value=replace(observed,source=source,current_develop=base)
  git('checkout','-b',f.candidate.binding.branch);(root/'owned.txt').write_text('candidate\n');git('add','owned.txt');git('commit','-m','candidate')
  f.candidate=replace(f.candidate,binding=replace(f.candidate.binding,candidate=git('rev-parse','HEAD'),integration_baseline=base),
   candidate_tree=git('rev-parse','HEAD^{tree}'),author_attempt_id=successor.attempt_id,workspace_directory=(info.st_dev,info.st_ino))
  self.proof=parse_continuation(decode(wire(continuation_document(f.action(f.p.hint))),limit=65536))
  self.metadata_queries=[];self.stage_bodies=[]
  def metadata(claim,query):
   self.metadata_queries.append((claim,query));self.assertIsNone(query.expected_grant_sha256)
   self.assertEqual(query,f.p.admission.assignment)
   return f.p.admission,self.receipt
  def request(path,body=None,**kw):
   if path=='/v1/claim/attempt':
    self.stage_bodies.append(body)
    self.assertEqual(body['current'],asdict(f.claim.lease));self.assertEqual(body['expected_attempt_id'],f.claim.attempt_id)
    f.claim=replace(f.claim,attempt_id=body['attempt_id']);return {'observed':True}
   return f.transport.request(path,body,**kw)
  remote=SimpleNamespace(identity=f.native,read_claim=lambda *_:f.claim,verify_claim=lambda *_:True,
   clock=lambda:datetime.fromtimestamp(1000,timezone.utc),transport=SimpleNamespace(request=request),
   status=lambda:{'role':'native','stopped':False,'installation_sha256':f.p.installation,
    'commissioned_sha256':f.p.installation,'coordinator_epoch':assignment.expected_coordinator_epoch})
  self.c=SimpleNamespace(remote=remote,_provisioned_record=lambda *_:self.fail('reclaimed proof consulted first provisioned row'),observe_writable_author_workspace=metadata,
   _normal_deliveries={},_normal_delivery_lock=Lock(),_seen_fences={},_private_postimages={})
  self.issue=SimpleNamespace(id=f.p.hint.issue_id,identifier=f.p.admission.issue_identifier)
  self.owner=SimpleNamespace(project_name='UIF',cfg=SimpleNamespace(workspace=SimpleNamespace(resolved_root=lambda:parent)),running={})
 def test_install_and_ordered_review_publish_keep_authentic_successor_assignment(self):
  from uif import stokowski_normal_delivery_native as native
  current=native.install(self.c,self.owner,self.issue,None,self.proof)
  self.assertEqual(current.lease.fence.generation,2)
  self.assertIsNone(self.c._normal_deliveries[self.issue.id][2].assignment.expected_grant_sha256)
  self.assertEqual(self.c._normal_deliveries[self.issue.id][2],self.f.p.admission)
  with self.assertRaisesRegex(Hold,'stage_order_changed'):native.advance(self.c,self.proof,'publish-original')
  current=native.advance(self.c,self.proof,'review-original');self.assertEqual(current.attempt_id,'review-original')
  current=native.advance(self.c,self.proof,'publish-original');self.assertEqual(current.attempt_id,'publish-original')
  self.assertEqual(current.lease.fence,self.proof.claim.lease.fence)
  self.assertEqual(self.f.calls.count('/v1/ordinary/delivery/continue'),1)
 def test_cold_review_and_publish_use_root_metadata_without_author_relabel(self):
  from uif import stokowski_normal_delivery_native as native
  for stage in ['review-original','publish-original']:
   self.f.claim=replace(self.f.claim,attempt_id=stage)
   proof=self.f.action.read_original(self.f.p.hint)
   self.c._normal_deliveries.clear()
   native.install(self.c,self.owner,self.issue,None,proof)
   self.assertEqual(self.metadata_queries[-1][0].attempt_id,stage)
   self.assertEqual(native.lookup(self.c,self.issue.id)[0],proof)
   self.assertIsNone(self.c._normal_deliveries[self.issue.id][2].assignment.expected_grant_sha256)
  self.assertEqual(self.f.calls.count('/v1/ordinary/delivery/continue'),1)
 def test_changed_root_decision_and_missing_metadata_hold_without_first_reconstruction(self):
  from uif import stokowski_normal_delivery_native as native
  self.c.observe_writable_author_workspace=lambda *_:None
  with self.assertRaisesRegex(Hold,'original_admission_unavailable'):native.install(self.c,self.owner,self.issue,None,self.proof)
  self.assertEqual(self.c._normal_deliveries,{})
  bad=replace(self.f.p.admission,approved_paths=('different.txt',))
  self.c.observe_writable_author_workspace=lambda *_:(bad,self.receipt)
  with self.assertRaisesRegex(Hold,'original_changed'):native.install(self.c,self.owner,self.issue,None,self.proof)
  self.assertEqual(self.c._normal_deliveries,{})

 def test_lost_stage_ack_reads_same_original_without_duplicate_stage_cas(self):
  from uif import stokowski_normal_delivery_native as native
  native.install(self.c,self.owner,self.issue,None,self.proof)
  send=self.c.remote.transport.request
  def lost(path,body=None,**kw):
   result=send(path,body,**kw)
   if path=='/v1/claim/attempt':raise OSError('lost ack')
   return result
  self.c.remote.transport.request=lost
  for _ in range(2):
   claim=native.advance(self.c,self.proof,'review-original')
   self.assertEqual(claim.lease.fence,self.proof.claim.lease.fence)
  self.assertEqual(len(self.stage_bodies),1)
  self.assertEqual(self.f.calls.count('/v1/ordinary/delivery/continue'),1)
 def test_progressing_control_read_updates_only_current_claim(self):
  from uif import stokowski_normal_delivery_native as native
  native.install(self.c,self.owner,self.issue,None,self.proof)
  native.advance(self.c,self.proof,'review-original')
  current=self.f.action.read_original(self.f.p.hint)
  native.install(self.c,self.owner,self.issue,None,current)
  self.assertEqual(native.lookup(self.c,self.issue.id)[0],current)
  self.assertEqual(replace(self.proof,claim=current.claim),current)
  self.assertEqual(self.c._normal_deliveries[self.issue.id][2],self.f.p.admission)
