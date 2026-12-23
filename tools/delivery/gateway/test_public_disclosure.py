import copy,json,os,tempfile,unittest,hashlib,time
from pathlib import Path
from unittest.mock import patch,AsyncMock
from types import SimpleNamespace
from public_disclosure import accepted,digest,current_manifest,verify_wire,claim_wire,WireScopeDenied,permitted,is_public_route
class ProofFixtures(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory()
  self.root=Path(self.temp.name);self.root.chmod(0o700)
  self.nonce='a'*32; self.body={'model':'uif-tools','messages':[{'role':'user','content':'public fixture'}],'stream':False}
  self.headers={'x-uif-trusted-ingress':'host','x-uif-proof-nonce':self.nonce,
   'x-uif-run-id':'run-0123456789abcdef','x-uif-issue-id':'0d5d808d-a7f6-4268-807d-1bb4df3e7f5b',
   'x-opencode-session-id':'ses_fixture','x-uif-role':'read','x-uif-ordinal':'1'}
  self.rec={k:v for k,v in self.headers.items() if k not in ('x-uif-trusted-ingress','x-uif-proof-nonce')}
  self.rec.update(version=1,scope='public',nonce=self.nonce,issued_unix=100,expires_unix=160,
   ingress_fields=sorted(self.body),ingress_sha256=digest(self.body),wire_sha256_by_provider={'external:xkiro/fixture/model':'b'*64})
  self.marker=self.root/('public-disclosure-'+hashlib.sha256(self.rec['x-uif-issue-id'].encode()).hexdigest()+'.json')
  self.manifest={'schema':'uif-public-disclosure/v1','issue_id':self.rec['x-uif-issue-id'],'role':'read','stage':'evidence','prior_history':'fresh-only','complete_body_authorization':'explicit-exact-canonical-bodies','requests':[{'ingress_sha256':self.rec['ingress_sha256'],'wire_sha256_by_provider':self.rec['wire_sha256_by_provider']}]}
  raw=json.dumps(self.manifest).encode();self.marker.write_bytes(raw);self.marker.chmod(0o600);self.rec['manifest_sha256']=hashlib.sha256(raw).hexdigest()
 def tearDown(self):self.temp.cleanup()
 def write(self,rec=None,mode=0o600,raw=None):
  p=self.root/(self.nonce+'.json');p.write_bytes(raw if raw is not None else json.dumps(rec or self.rec).encode());p.chmod(mode);return p
 def accept(self,**kwargs):
  return accepted(kwargs.get('root',self.root),kwargs.get('headers',self.headers),kwargs.get('body',self.body),now=kwargs.get('now',110))
 def test_exact_and_replay(self):
  self.write();self.assertEqual(self.accept(),self.rec);self.assertIsNone(self.accept())
 def test_stale(self):
  self.write();self.assertIsNone(self.accept(now=161))
 def test_future(self):
  self.write();self.assertIsNone(self.accept(now=99))
 def test_wrong_binding(self):
  self.write();self.assertIsNone(self.accept(headers={**self.headers,'x-uif-role':'review'}))
 def test_wrong_body(self):
  self.write();self.assertIsNone(self.accept(body={**self.body,'tools':[{'type':'function','function':{'name':'private'}}]}))
 def test_shared_caller_cannot_consume(self):
  p=self.write();self.assertIsNone(self.accept(headers={**self.headers,'x-uif-trusted-ingress':'worker'}));self.assertTrue(p.exists())
 def test_mode(self):
  self.write(mode=0o644);self.assertIsNone(self.accept())
 def test_symlink(self):
  p=self.root/'linked';p.write_text(json.dumps(self.rec));p.chmod(0o600);(self.root/(self.nonce+'.json')).symlink_to(p);self.assertIsNone(self.accept())
 def test_hardlink(self):
  p=self.write();os.link(p,self.root/'copy');self.assertIsNone(self.accept())
 def test_duplicate(self):
  self.write(raw=json.dumps(self.rec).encode()[:-1]+b',"scope":"public"}');self.assertIsNone(self.accept())
 def test_invalid_provider_hash(self):
  rec=copy.deepcopy(self.rec);rec['wire_sha256_by_provider']['external:xkiro/fixture/model']='anything';self.write(rec);self.assertIsNone(self.accept())
 def test_private_root(self):
  self.write();self.root.chmod(0o755);self.assertIsNone(self.accept())
 def test_manifest_revocation_and_mismatch(self):
  self.write();proof=self.accept();self.assertTrue(proof)
  self.marker.write_bytes(self.marker.read_bytes()+b"\n")
  self.assertFalse(current_manifest(self.root,proof))
  self.assertFalse(permitted(self.root,proof,'external:xkiro/fixture/model',now=110))
 def test_nonce_claims_body_not_in_independent_owner_manifest(self):
  rec=copy.deepcopy(self.rec); rec['wire_sha256_by_provider']['external:xkiro/fixture/model']='c'*64
  self.write(rec);self.assertIsNone(self.accept())
 def test_exact_wire_requires_current_manifest_and_candidate(self):
  route='external:xkiro/fixture/model';wire={'model':'fixture','messages':self.body['messages']}
  self.rec['wire_sha256_by_provider'][route]=digest(wire)
  self.manifest['requests'][0]['wire_sha256_by_provider']=self.rec['wire_sha256_by_provider']
  raw=json.dumps(self.manifest).encode();self.marker.write_bytes(raw);self.rec['manifest_sha256']=hashlib.sha256(raw).hexdigest()
  now=int(time.time());self.rec['issued_unix']=now-1;self.rec['expires_unix']=now+30
  self.write();proof=self.accept(now=now)
  verify_wire(self.root,proof,route,json.dumps(wire))
  claim_wire(self.root,proof,route,json.dumps(wire))
  with self.assertRaises(WireScopeDenied):claim_wire(self.root,proof,route,json.dumps(wire))
  with self.assertRaises(WireScopeDenied):verify_wire(self.root,proof,route,json.dumps({**wire,'temperature':1}))
  with self.assertRaises(WireScopeDenied):verify_wire(self.root,proof,'external:xkiro/other/model',json.dumps(wire))
  self.marker.write_bytes(raw+b"\n")
  with self.assertRaises(WireScopeDenied):verify_wire(self.root,proof,route,json.dumps(wire))
 def test_normal_scope_unaffected(self):
  self.assertTrue(permitted(self.root,None,'external:groq/openai/gpt-oss-20b'))
  self.assertFalse(permitted(self.root,None,'external:xkiro/fixture/model'))

class GatewaySelectionFixtures(unittest.IsolatedAsyncioTestCase):
 async def test_public_candidate_and_ordinary_share_same_pool(self):
  from quota import SharedAllowance
  import external_free as external
  f=ProofFixtures();f.setUp()
  try:
   now=int(time.time());f.rec['issued_unix']=now-1;f.rec['expires_unix']=now+30
   f.write();proof=f.accept(now=now);self.assertIsNotNone(proof)
   public='external:xkiro/fixture/model';normal='external:groq/openai/gpt-oss-20b'
   with patch.dict(os.environ,{},clear=True):
    a=SharedAllowance();a.public_owner_root=f.root;a.public_scope.set(proof)
    a.external_keys={'xkiro':'synthetic','groq':'synthetic'}
    a.external_current=AsyncMock(side_effect=lambda name:{public:12345} if name=='xkiro' else {normal:12345})
    a.ready_routes=lambda:{public,normal}
    a.discover=AsyncMock()
    with patch('quota.workers_held',return_value=False):
     eligible=await a.availability()
     self.assertEqual(eligible,{public,normal})
     a.discover.assert_awaited_once_with({normal}) # no unapproved qualification prompt
     rows=[{'litellm_params':{'model':external.native_model('xkiro','fixture/model'),'api_base':external.BASES['xkiro']}},
           {'litellm_params':{'model':external.native_model('groq','openai/gpt-oss-20b'),'api_base':external.BASES['groq']}}]
     a.selection.set(eligible)
     self.assertEqual(await a.async_filter_deployments('uif-tools',rows),rows)
     a.public_scope.set(None)
     self.assertEqual(await a.async_filter_deployments('uif-tools',rows),rows[1:])
     a.external_current.reset_mock();a.discover.reset_mock()
     self.assertEqual(await a.availability(),{normal})
     a.external_current.assert_awaited_once_with('groq')
  finally:f.tearDown()

if __name__=='__main__':unittest.main()
