import asyncio
from contextvars import ContextVar
from dataclasses import asdict,replace
from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock,Mock,patch

import test_stokowski_native_stock_author as fixture
from stokowski import models,publication
from uif.effect_authority import AuthorityIdentity,ClaimFence,Lease,Scope,SourcePin
from uif.handoff_store import digest,Hold
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.remote_authority import NativeAssignment
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_native_author_receipt import encode_native_author_receipt
from uif.stokowski_native_stock_author import reserve_stock_native_author
from uif.stokowski_normal_candidate_checkpoint import prepare_normal_author_candidate,read_normal_candidate
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_trial_original import ORDINARY_FIELD
from uif.stokowski_writable_native_admission import WritableNativeAuthorAdmission

class CandidateCheckpointTests(IsolatedAsyncioTestCase):
 async def asyncSetUp(self):
  self.fx=fixture.StockNativeAuthorTests();self.addCleanup(self.fx.doCleanups);await self.fx.setup_fixture()
  f=self.fx;self.root=f.root;self.root.chmod(0o700)
  self.issue=models.Issue(id=f.issue_id,identifier='UIF-1',title='Retained author',description='Fixture',state='In Progress')
  scope_sha=publication.scope(self.issue);f.stage=replace(f.stage,scope_sha256=scope_sha);f.call=replace(f.call,stage=f.stage)
  f.choice=replace(f.choice,observation=replace(f.choice.observation,request=replace(f.choice.observation.request,scope_sha256=scope_sha)))
  reserved=await reserve_stock_native_author(f.stage,f.choice,f.port)
  rpc,frames=f.protocol()
  with rpc,frames:result=await reserved.invoke(f.call)
  self.result=result
  self.enterContext(patch.dict('os.environ',f.env))
  self.original_checkpoint=publication.checkpoint;self.addCleanup(setattr,publication,'checkpoint',self.original_checkpoint)
  command=publication.command
  def local_remote(path,*args):
   if args[:2]==('git','ls-remote'):return f.base+'\trefs/heads/develop'
   return command(path,*args)
  self.enterContext(patch.object(publication,'command',side_effect=local_remote))
  identity=AuthorityIdentity('fixture','a'*64,'b'*64,'native')
  source=SourcePin('maldous/uif','develop',f.base,f.base,f.git('rev-parse','HEAD^{tree}'))
  scope=Scope('1447590493',LinearKey(f.workspace_id,f.project_id,f.issue_id))
  fence=ClaimFence(scope,source,identity.session_id,1,1,'lease',identity.authority_id,identity.deployment_sha256,identity.policy_sha256)
  claim=NativeClaim('UIF','author',Lease(fence,int(datetime.now(timezone.utc).timestamp())+300))
  grant=NativeAssignment(scope,source,'c'*64,scope_sha,1,('author',),expected_grant_sha256='d'*64)
  info=self.root.stat();self.admission=WritableNativeAuthorAdmission('UIF','UIF-1',grant,self.root,(info.st_dev,info.st_ino),('proof.md',),'e'*64)
  provider=dict(route_id=f.route.route_id,client=f.route.client,model=f.route.model,role='author',invocation=f.turn.invocation,
   session_id=result.session_id,stock_author_proof=asdict(result.stock_author_proof),
   author_workspace_receipt=encode_native_author_receipt(result.author_receipt).decode())
  intent={k:v for k,v in provider.items() if k not in ('session_id','stock_author_proof','author_workspace_receipt')}
  original=dict(issue_id=f.issue_id,identifier='UIF-1',workspace=str(self.root),scope=scope_sha,run=3,attempt=2,intent=intent,disposition='unresolved')
  self.record=dict(issue_id=f.issue_id,identifier='UIF-1',state='investigate',scope_sha256=scope_sha,run=3,attempt=2,
   provider_receipt=provider,provider_intent=intent,result_text=result.text,session_id=result.session_id,**{ORDINARY_FIELD:original})
  publication.save(self.root,Path('.stokowski/settlement.json'),self.record)
  self.attempt=NS(state_name='investigate',settlement_record=self.record)
  self.owner=NS(project_name='UIF',running={f.issue_id:self.attempt},_tasks={f.issue_id:asyncio.current_task()},
   claimed={f.issue_id},completed=set(),_pending_gates={},_slot_held={f.issue_id},pool=NS(is_paused=lambda _:False),
   _issue_current_state={f.issue_id:'investigate'},_issue_state_runs={f.issue_id:3},
   _publication_current_issue=AsyncMock(return_value=self.issue),_publication_comments=AsyncMock(return_value=[]),
   _states_for=lambda _: {'independent-review':NS(publication={})},
   _delivery_authority=lambda _:dict(role='review',repo='maldous/uif',base='develop',origin='https://github.com/maldous/uif.git'))
  self.composition=NS(remote=NS(identity=identity,read_claim=Mock(return_value=claim),verify_claim=lambda *a:True,
   clock=lambda:datetime.now(timezone.utc)),normal_delivery_proof=lambda _:None,_running=ContextVar('candidate-test',default=None))

 async def prepare(self):
  self.owner._tasks[self.issue.id]=asyncio.current_task()
  return await prepare_normal_author_candidate(composition=self.composition,publication=publication,port=self.fx.port,
   owner=self.owner,issue=self.issue,attempt=self.attempt,admission=self.admission)

 async def test_real_core_checkpoint_before_control_and_retry_preserves_exact_commit(self):
  self.assertFalse((self.root/publication.BINDING).exists());self.assertFalse((self.root/publication.RECORD).exists())
  binding=await self.prepare();raw=(self.root/publication.BINDING).read_bytes();head=self.fx.git('rev-parse','HEAD')
  self.assertNotEqual(head,self.fx.base);self.assertEqual(binding['candidate'],head)
  self.assertFalse((self.root/publication.RECORD).exists())
  self.assertEqual(await self.prepare(),binding);self.assertEqual(self.fx.git('rev-parse','HEAD'),head)
  self.assertEqual((self.root/publication.BINDING).read_bytes(),raw)
  candidate=read_normal_candidate(publication=publication,port=self.fx.port,
   hint=OrdinaryAdmissionCandidate('UIF',self.issue.id,publication.scope(self.issue)),admission=self.admission)
  self.assertEqual(candidate.binding.candidate,head)
  self.assertEqual(self.record[ORDINARY_FIELD]['disposition'],'unresolved')

 async def test_retained_develop_workspace_without_tracking_ref_reaches_real_core_checkpoint(self):
  self.fx.git('switch','-c','develop')
  self.fx.git('update-ref','-d','refs/remotes/origin/develop')
  self.assertFalse((self.root/publication.WORKING_SOURCE).exists())
  binding=await self.prepare()
  self.assertEqual(self.fx.git('rev-parse','refs/remotes/origin/develop'),self.fx.base)
  self.assertEqual(self.fx.git('rev-parse','refs/heads/develop'),self.fx.base)
  self.assertEqual(self.fx.git('branch','--show-current'),binding['branch'])
  self.assertTrue(binding['branch'].startswith('stokowski/uif-1/'))
  self.assertFalse((self.root/publication.WORKING_SOURCE).exists())
  self.assertEqual(await self.prepare(),binding)

 async def test_retained_workspace_divergent_tracking_ref_is_preserved(self):
  other=self.fx.git('commit-tree',self.fx.base+'^{tree}','-p',self.fx.base,'-m','Other owned edition')
  self.fx.git('update-ref','refs/remotes/origin/develop',other)
  branch=self.fx.git('branch','--show-current')
  with self.assertRaisesRegex(Hold,'baseline_ref_changed'):await self.prepare()
  self.assertEqual(self.fx.git('rev-parse','refs/remotes/origin/develop'),other)
  self.assertEqual(self.fx.git('branch','--show-current'),branch)
  self.assertFalse((self.root/publication.BINDING).exists())

 async def test_changed_canonical_source_does_not_seed_retained_ref(self):
  self.fx.git('update-ref','-d','refs/remotes/origin/develop')
  command=publication.command
  def changed(path,*args):
   if args[:2]==('git','ls-remote'):return 'f'*40+'\trefs/heads/develop'
   return command(path,*args)
  with patch.object(publication,'command',side_effect=changed):
   with self.assertRaisesRegex(Hold,'baseline_source_changed'):await self.prepare()
  self.assertFalse((self.root/'.git/refs/remotes/origin/develop').exists())
  self.assertFalse((self.root/publication.BINDING).exists())

 async def test_actual_review_entry_reuses_control_bound_candidate_without_checkpoint_call(self):
  binding=await self.prepare()
  candidate=read_normal_candidate(publication=publication,port=self.fx.port,
   hint=OrdinaryAdmissionCandidate('UIF',self.issue.id,publication.scope(self.issue)),admission=self.admission)
  grant=replace(self.admission.assignment,attempts=('author','review','publish'),expected_grant_sha256=None)
  claim=replace(self.composition.remote.read_claim.return_value,attempt_id='review')
  proof=NS(assignment=grant,claim=claim,stage_attempts=(('investigate','author'),('independent-review','review'),('publish','publish')),
   workspace=self.root,workspace_directory=self.admission.workspace_directory,candidate=candidate)
  self.composition.normal_delivery_proof=lambda _:proof
  token=self.composition._running.set((grant,claim))
  try:
   self.assertEqual(publication.checkpoint(self.root,self.issue,3,self.owner._delivery_authority({}),[]),binding)
   self.assertEqual(self.fx.git('rev-parse','HEAD'),binding['candidate'])
  finally:self.composition._running.reset(token)

 async def test_crash_after_binding_before_completion_journal_reuses_existing_checkpoint(self):
  binding=await self.prepare()
  for path in (self.root/'.git/uif-original-effects').glob('*.normal-candidate'):path.unlink()
  head=self.fx.git('rev-parse','HEAD');self.assertEqual(await self.prepare(),binding)
  self.assertEqual(self.fx.git('rev-parse','HEAD'),head)

 async def test_changed_result_or_unapproved_workspace_holds_before_checkpoint(self):
  self.record['result_text']='changed';publication.save(self.root,Path('.stokowski/settlement.json'),self.record)
  with self.assertRaises(Hold):await self.prepare()
  self.assertEqual(self.fx.git('rev-parse','HEAD'),self.fx.base)
  self.assertFalse((self.root/publication.BINDING).exists())

 async def test_composed_stock_and_legacy_selectors_share_one_original_writer(self):
  from uif.stokowski_trial_original import retain_dynamic_ordinary_original
  from uif.native_model_adapter import Unavailable
  workspace=self.root;calls=[]
  class Core:
   def _settlement_path(self,issue):return workspace
   def _save_settlement(self,issue,record):
    calls.append(record)
    publication.save(workspace,Path('.stokowski/settlement.json'),record)
  orchestration=NS(Orchestrator=Core)
  fallback=lambda *args:(self.issue.id,workspace,None,None)
  exact=lambda *args:(self.issue.id,workspace,publication.scope(self.issue),self.fx.route)
  retain_dynamic_ordinary_original(orchestration,publication,fallback)
  writer=Core._save_settlement
  retain_dynamic_ordinary_original(orchestration,publication,exact)
  self.assertIs(Core._save_settlement,writer)
  record={k:v for k,v in self.record.items() if k!=ORDINARY_FIELD}
  record['provider_intent']={**record['provider_intent'],'selected_route':{**asdict(self.fx.route),'roles':sorted(self.fx.route.roles)}}
  # Start from the true existing unresolved original, with matching reservation.
  prior=publication.read(workspace,Path('.stokowski/settlement.json'))
  prior[ORDINARY_FIELD]['intent']=record['provider_intent']
  publication.save(workspace,Path('.stokowski/settlement.json'),prior)
  Core()._save_settlement(self.issue,record)
  self.assertEqual(len(calls),1)
  self.assertEqual(record[ORDINARY_FIELD]['disposition'],'unresolved')
  retain_dynamic_ordinary_original(orchestration,publication,
   lambda *args:(self.issue.id,workspace,'0'*64,self.fx.route))
  with self.assertRaises(Unavailable):Core()._save_settlement(self.issue,record)
  self.assertEqual(len(calls),1)

 async def test_stock_original_uses_real_remote_current_object_after_prior_checks(self):
  from uif.stokowski_cloudflare.remote_authority import RemoteAuthority
  from uif.stokowski_cloudflare.native_composition import NativeComposition
  from uif.stokowski_normal_candidate_checkpoint import install_stock_author_original_retention
  claim=self.composition.remote.read_claim.return_value;grant=self.admission.assignment
  calls=[];remote_record=[claim]
  def request(path,body,**kwargs):
   calls.append((path,body))
   if path=='/v1/claim/read':return asdict(remote_record[0])
   self.assertEqual(path,'/v1/project/read')
   key=grant.scope.key
   return {'binding':{'project':'UIF','workspace_id':key.workspace_id,'project_id':key.project_id,
    'repository_id':grant.scope.repository_id,'repository':grant.source.repository},'evidence_sha256':'a'*64}
  remote=RemoteAuthority(NS(request=request),native=self.composition.remote.identity,quota_issuer=None,route=None,
   repository_id='different-offmenu-repository',workspace_id=grant.scope.key.workspace_id,
   project_id='different-offmenu-project',clock=lambda:datetime.now(timezone.utc))
  original=remote.read_claim('UIF',claim.attempt_id,True)
  latest=remote.read_claim('UIF',claim.attempt_id,True)
  self.assertEqual(original,latest);self.assertIsNot(original,latest)
  self.assertFalse(remote.verify_claim(remote.identity,original))
  composition=object.__new__(NativeComposition);composition.remote=remote
  composition._writable_author_runtime=NS(resolve_author_admission=lambda current:
   self.admission if remote.verify_claim(remote.identity,current) else None)
  composition._running=ContextVar('real-original-retention-test',default=(grant,original))
  composition._uif_canary_stock_author_owner=NS(sender_ports=NS(read_terminal_route=lambda *args:self.fx.route))
  workspace=self.root
  class Core:
   project_name='UIF'
   def _settlement_path(self,issue):return workspace
   def _save_settlement(self,issue,record):publication.save(workspace,Path('.stokowski/settlement.json'),record)
  install_stock_author_original_retention(NS(Orchestrator=Core),publication,composition)
  publication.save(workspace,Path('.stokowski/settlement.json'),{})
  record={k:v for k,v in self.record.items() if k not in (ORDINARY_FIELD,'provider_receipt','session_id')}
  record['provider_intent']={**record['provider_intent'],'selected_route':{**asdict(self.fx.route),'roles':sorted(self.fx.route.roles)}}
  Core()._save_settlement(self.issue,record)
  saved=publication.read(workspace,Path('.stokowski/settlement.json'))
  self.assertEqual(saved[ORDINARY_FIELD]['disposition'],'unresolved')
  self.assertEqual(saved[ORDINARY_FIELD]['intent'],record['provider_intent'])
  self.assertTrue(remote.verify_claim(remote.identity,remote._verified_claim.get()))
  self.assertEqual([path for path,_ in calls],['/v1/claim/read','/v1/project/read']*3)
  # Same-principal current reads do not authorize a replacement fence or an
  # expired original. Neither failure alters the genuine retained preimage.
  before=(workspace/'.stokowski/settlement.json').read_bytes()
  for changed in (replace(claim,lease=replace(claim.lease,fence=replace(claim.lease.fence,generation=2))),
                  replace(claim,lease=replace(claim.lease,expires_at=1))):
   remote_record[0]=changed
   with self.assertRaises(Hold):Core()._save_settlement(self.issue,dict(record))
   self.assertEqual((workspace/'.stokowski/settlement.json').read_bytes(),before)
