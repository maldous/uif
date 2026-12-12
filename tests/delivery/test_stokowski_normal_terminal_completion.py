"""Source-only final completion/release; external custody/authority are fixture ports."""
from dataclasses import asdict,replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock
import test_stokowski_control_normal_delivery as fixtures
from uif.handoff_store import Hold,digest
from uif.stokowski_normal_terminal_completion import (SCHEMA,continuation_fingerprint,normal_terminal_completion_sha256)
from uif.stokowski_control_normal_terminal import bind_normal_terminal_completion
from uif.stokowski_native_terminal_settlement import NativeTerminalOriginal,NativeTerminalReceipt

class Fixture:
 def setup(self,test):
  f=self.f=fixtures.NormalDeliveryControlTest();f.addCleanup=test.addCleanup;f.setUp()
  authored = f.action(f.p.hint)
  f.claim = replace(f.claim, attempt_id=dict(f.grant.stage_attempts)['publish'])
  self.proof = replace(authored, claim=f.claim)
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
  self.issue=bind_normal_terminal_completion(read_continuation=lambda _: self.x.proof,read_terminal=self.read,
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


class RefillReleaseObservationTests(unittest.IsolatedAsyncioTestCase):
 def setUp(self):
  self.x = Fixture()
  self.x.setup(self)
  self.original = NativeTerminalOriginal(**self.x.capture["terminal_original"])
  self.proof = self.x.proof

 async def test_refill_waits_for_exact_authenticated_release(self):
  from unittest.mock import AsyncMock
  from uif.effect_authority import ReleaseRequest, ReleaseReceipt, transition_request_sha256
  from uif.stokowski_foo_refill import bind_normal_release_observer

  retained = AsyncMock(return_value=(self.x.capture, self.proof))
  def release_request(completion):
   return ReleaseRequest(self.x.f.native, completion, digest({"release": asdict(completion)}))
  observe = Mock(return_value=None)
  remote = NS(historical_release_request=release_request, observe_release_in_realm=observe)
  read = bind_normal_release_observer(remote=remote, repository="maldous/uif", read_retained=retained)

  self.assertIsNone(await read(self.original.operation))
  request, realm = observe.call_args.args
  self.assertEqual(realm, self.proof.installation_sha256)
  observe.return_value = ReleaseReceipt(request.kind, request.request_id,
                                        transition_request_sha256(request), request.completion)
  result = await read(self.original.operation)
  self.assertEqual(result.original, self.original)
  self.assertEqual(result.release_sha256, digest(asdict(observe.return_value)))
  observe.return_value = replace(observe.return_value, request_sha256="e"*64)
  with self.assertRaises(Hold):
   await read(self.original.operation)
  observe.reset_mock()
  with self.assertRaises(Hold):
   await read("f"*64)
  observe.assert_not_called()

 async def test_owner_event_refreshes_before_waking_existing_intake(self):
  from unittest.mock import AsyncMock
  from uif.effect_authority import ReleaseRequest, ReleaseReceipt, SourcePin, transition_request_sha256
  from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
  from uif.stokowski_foo_refill import FooReleaseRefill, RefillSourceReceipt, prepare_foo_release_refill

  capture, proof = self.x.capture, self.proof
  callbacks, actions, journal = [], [], {}
  head = "2"*40
  pin = SourcePin("maldous/uif", "develop", head, head, "3"*40)
  authority_released = False

  def release_request(completion):
   return ReleaseRequest(self.x.f.native, completion, digest({"release": asdict(completion)}))

  def release_original(request, realm):
   self.assertEqual(realm, proof.installation_sha256)
   if authority_released:
    return ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request),
                          request.completion)

  async def refresh(witness):
   actions.append("refresh")
   journal[witness.operation] = RefillSourceReceipt(witness.operation, pin, witness.release_sha256)

  async def observe_source(_project):
   actions.append("observe current develop")
   return CurrentOrdinarySource(pin, head, Path("/fixture"), "4"*64)

  ports = FooReleaseRefill(
   remote=NS(historical_release_request=release_request, observe_release_in_realm=release_original),
   read_retained=AsyncMock(return_value=(capture, proof)),
   observe_refresh=AsyncMock(side_effect=journal.get), refresh_source=refresh,
   select_standing_source=observe_source, can_refill=lambda: True,
   request_refill=lambda: actions.append("wake existing scanner") or True, subscribe_release=callbacks.append)
  mount = prepare_foo_release_refill(ports, project="UIF", repository="maldous/uif")
  self.assertEqual(callbacks, [])
  mount()
  original = self.original.operation
  self.assertFalse(await callbacks[0](original))
  self.assertEqual(actions, [])
  authority_released = True
  self.assertTrue(await callbacks[0](original))
  self.assertEqual(actions, ["refresh", "observe current develop", "wake existing scanner"])
  self.assertFalse(await callbacks[0](original))
  self.assertEqual(actions.count("wake existing scanner"), 1)


class DurableNativeReleaseEventTests(unittest.IsolatedAsyncioTestCase):
 async def test_verified_retirement_notifies_once_and_survives_restart(self):
  from threading import RLock
  from unittest.mock import AsyncMock
  from uif.effect_authority import Completion, ReleaseRequest, ReleaseReceipt, transition_request_sha256
  from uif.stokowski_foo_release_events import FooNativeReleaseEvents
  from uif.stokowski_normal_delivery_native import retire

  x = Fixture()
  x.setup(self)
  root = Path(self.enterContext(TemporaryDirectory()))
  workspace = root / "work"
  (workspace / ".git").mkdir(parents=True, mode=0o700)
  proof = replace(x.proof, workspace=workspace)
  terminal = NativeTerminalOriginal(**x.capture["terminal_original"])
  row = {"phase": "complete", "terminal_retired": True, "state": "publish",
         "native_terminal_original": asdict(terminal)}
  publication = NS(read=Mock(return_value=row))
  events = FooNativeReleaseEvents(root / "events", publication)
  completion = Completion(proof.claim.lease.fence, True, normal_terminal_completion_sha256(x.capture))
  request = ReleaseRequest(x.f.native, completion, digest({"release": asdict(completion)}))
  release = ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request), completion)
  observe = Mock(return_value=None)
  comp = NS(_normal_deliveries={terminal.issue_id: (proof,)}, _normal_delivery_lock=RLock(),
            _foo_release_events=events, remote=NS(historical_release_request=Mock(return_value=request),
                                                  observe_release_in_realm=observe))
  with self.assertRaises(Hold):
   retire(comp, terminal.issue_id, release)
  self.assertFalse((root / "events").exists())

  observe.return_value = release
  retire(comp, terminal.issue_id, release)
  self.assertEqual(comp._normal_deliveries, {})
  self.assertTrue((root / "events" / (terminal.operation + ".notice")).is_file())
  # Simulate process loss after retirement but before notification.
  replay = FooNativeReleaseEvents(root / "events", publication)
  delivered = AsyncMock(side_effect=[False, True])
  replay.subscribe(delivered)
  pool = NS(is_paused=Mock(return_value=True))
  owner = NS(project_name="UIF", pool=pool)
  await replay.reconcile(owner)
  delivered.assert_not_called()
  pool.is_paused.return_value = False
  await replay.reconcile(owner)
  await replay.reconcile(owner)
  await replay.reconcile(owner)
  self.assertEqual(delivered.await_count, 2)
  self.assertTrue(all(call.args == (terminal.operation,) for call in delivered.await_args_list))
  self.assertTrue((root / "events" / (terminal.operation + ".delivered")).is_file())

 async def test_local_release_receipt_recovers_notice_without_resubmitting_release(self):
  from contextvars import ContextVar
  from threading import RLock
  from uif.effect_authority import Completion, ReleaseRequest, ReleaseReceipt, transition_request_sha256
  from uif.handoff_store import wire
  from uif.stokowski_cloudflare.native_composition import NativeComposition
  from uif.stokowski_foo_release_events import FooNativeReleaseEvents

  x = Fixture()
  x.setup(self)
  root = Path(self.enterContext(TemporaryDirectory()))
  workspace = root / "work"
  directory = workspace / ".git" / "uif-original-effects"
  directory.mkdir(parents=True, mode=0o700)
  proof = replace(x.proof, workspace=workspace)
  original = NativeTerminalOriginal(**x.capture["terminal_original"])
  notice = {"phase": "complete", "terminal_retired": True, "state": "publish",
            "native_terminal_original": asdict(original)}
  completion = Completion(proof.claim.lease.fence, True, normal_terminal_completion_sha256(x.capture))
  request = ReleaseRequest(x.f.native, completion, digest({"release": asdict(completion)}))
  release = ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request), completion)
  (directory / (request.request_id + ".released")).write_bytes(wire(asdict(release)))
  (directory / (request.request_id + ".released")).chmod(0o600)
  remote = NS(identity=x.f.native, historical_release_request=Mock(return_value=request),
              observe_release_in_realm=Mock(return_value=release), release=Mock())
  comp = NS(remote=remote, _recipient_execution=ContextVar("recipient", default=None),
            _normal_deliveries={original.issue_id: (proof,)}, _normal_delivery_lock=RLock(),
            _foo_release_events=FooNativeReleaseEvents(root / "events", NS(read=Mock(return_value=notice))))
  grant = NS(scope=proof.assignment.scope, claim=Mock(return_value=request))
  NativeComposition.try_release(comp, grant, workspace)
  remote.release.assert_not_called()
  remote.observe_release_in_realm.assert_called_once_with(request, proof.installation_sha256)
  self.assertTrue((root / "events" / (original.operation + ".notice")).is_file())
