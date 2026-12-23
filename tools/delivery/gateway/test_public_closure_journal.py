import copy,tempfile,unittest
from pathlib import Path
from public_closure_journal import *
from test_public_closure import INITIAL,NEXT,RESPONSE,BLOB,PATH0

ROUTE='external:xkiro/fixture/model:free'
MODELS={ROUTE:'fixture/model:free'}
MANIFEST={'schema':'uif-public-disclosure/v2','role':'read','stage':'evidence','prior_history':'fresh-only',
 'complete_body_authorization':'public-read-closure/v1','source_blobs_sha256':{PATH0.removeprefix('/work/'):sha(BLOB)},
 'closure':{'initial_ingress_sha256':sha(canonical(decode(INITIAL))),'wire_models':MODELS,'allow_public_protocol_ids':True}}

def receipt(raw,nonce,refs=None):
    return {'version':2,'nonce':nonce,'manifest_sha256':sha(canonical(MANIFEST)),
      'ingress_sha256':sha(canonical(decode(raw))),'closure_steps':refs or [],
      'wire_sha256_by_provider':expected_wires(decode(raw),MODELS),'x-uif-run-id':'run-123',
      'x-uif-issue-id':'fixture','x-opencode-session-id':'ses_123','x-uif-role':'read','x-uif-ordinal':'1'}

class Journal(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.root.chmod(0o700)
        self.first=receipt(INITIAL,'a'*32);reserve_attempt(self.root,self.first)
    def next(self):
        wire_claim(self.root,self.first,ROUTE)
        ref=record_response(self.root,self.first,RESPONSE,BLOB)
        rec=receipt(NEXT,'b'*32,[ref]);reserve_attempt(self.root,rec)
        return ref,rec
    def test_initial_and_exact_prior_wire_response(self):
        self.assertTrue(verify_closure(self.root,MANIFEST,self.first,decode(INITIAL)))
        _,rec=self.next();self.assertTrue(verify_closure(self.root,MANIFEST,rec,decode(NEXT)))
    def test_duplicate_attempt_persists_even_new_nonce(self):
        with self.assertRaises(FileExistsError):reserve_attempt(self.root,receipt(INITIAL,'c'*32))
    def test_before_wire_or_unknown_response_cannot_advance(self):
        with self.assertRaises(OSError):record_response(self.root,self.first,RESPONSE,BLOB)
        wire_claim(self.root,self.first,ROUTE)
        bogus={'nonce':self.first['nonce'],'response_sha256':'0'*64};rec=receipt(NEXT,'b'*32,[bogus]);reserve_attempt(self.root,rec)
        self.assertFalse(verify_closure(self.root,MANIFEST,rec,decode(NEXT)))
    def test_exact_chain_must_match_source_and_same_session(self):
        ref,rec=self.next();v=decode(NEXT);v['messages'][-1]['content']='unproven'
        self.assertFalse(verify_closure(self.root,MANIFEST,rec,v))
        for key in ('x-uif-run-id','x-opencode-session-id','manifest_sha256'):
            changed={**rec,key:'other'}
            self.assertFalse(verify_closure(self.root,MANIFEST,changed,decode(NEXT)))
    def test_raw_tamper_prior_wire_or_response_attempt(self):
        ref,rec=self.next()
        for p in (self.root/response_name(self.first['nonce']),self.root/wire_name(self.first['nonce']),self.root/attempt_name(self.first)):
            raw=p.read_bytes();p.write_bytes(raw+b'\n')
            # Response raw digest mandatory; prior wire raw digest mandatory;
            # attempt semantic JSON digest/scope as exact typed binding.
            self.assertFalse(verify_closure(self.root,MANIFEST,rec,decode(NEXT)))
            p.write_bytes(raw)
    def test_response_record_symlink_refused(self):
        ref,rec=self.next();p=self.root/response_name(self.first['nonce']);raw=p.read_bytes();p.unlink()
        other=self.root/'other';other.write_bytes(raw);other.chmod(0o600);p.symlink_to(other)
        self.assertFalse(verify_closure(self.root,MANIFEST,rec,decode(NEXT)))
    def test_no_second_wire_claim_same_nonce(self):
        wire_claim(self.root,self.first,ROUTE)
        with self.assertRaises(FileExistsError):wire_claim(self.root,self.first,ROUTE)
if __name__=='__main__': unittest.main()
