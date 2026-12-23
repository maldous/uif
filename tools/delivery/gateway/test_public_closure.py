import json,os,unittest,copy
from pathlib import Path
from public_closure import *

PATH0='/work/rust/cix-native/Makefile'
if os.getenv('SYNTHETIC_OPEN_CODE_CAPTURE'):
    ROOT=Path(os.environ['SYNTHETIC_OPEN_CODE_CAPTURE'])
    INITIAL=(ROOT/'synthetic-public-body-0.json').read_bytes()
    NEXT=(ROOT/'synthetic-public-body-1.json').read_bytes()
    RESPONSE=(ROOT/'synthetic-public-response-0.sse').read_bytes()
    BLOB=(ROOT/'cix-public-remote/rust/cix-native/Makefile').read_bytes()
else:
    # Public generic synthetic content, not real platform prompt or issue.
    BLOB=b'before\nsecond\n\nfourth\n'
    a={'model':'uif-tools','messages':[{'role':'system','content':'Synthetic read only.'},{'role':'user','content':'Read supplied sample.'}],'tools':[{'type':'function','function':{'name':'read','parameters':{'type':'object','properties':{'path':{'type':'string'}}}}}],'stream':True,'stream_options':{'include_usage':True},'max_completion_tokens':1000}
    INITIAL=canonical(a)
    call={'id':'call_public_read','type':'function','function':{'name':'read','arguments':json.dumps({'path':PATH0},separators=(',',':'))}}
    b=copy.deepcopy(a);b['messages'] += [{'role':'assistant','content':None,'tool_calls':[call]},{'role':'tool','tool_call_id':'call_public_read','content':stock_read(PATH0,BLOB)}]
    NEXT=canonical(b)
    def chunk(delta,finish):
        return b'data: '+canonical({'id':'synthetic','created':1,'model':'uif-tools','object':'chat.completion.chunk','choices':[{'index':0,'delta':delta,'finish_reason':finish}]})+b'\n\n'
    RESPONSE=chunk({'role':'assistant','tool_calls':[{**call,'index':0}]},None)+chunk({},'tool_calls')+b'data: [DONE]\n\n'

def guard():
    return PublicReadClosure(sha(canonical(decode(INITIAL))),{PATH0:sha(BLOB)},allow_protocol_ids=True)

def started():
    g=guard();g.claim(INITIAL);return g

def continued():
    g=started();g.response(RESPONSE,prior_public_wire_verified=True,read_pinned_blob=lambda p:BLOB);return g

class ActualCapturedClosure(unittest.TestCase):
    def test_actual_stock_open_code_initial_and_multiline_read(self):
        g=continued()
        self.assertEqual(g.claim(NEXT),sha(canonical(decode(NEXT))))
        self.assertTrue(g.pending)
    def test_missing_owner_class(self):
        with self.assertRaises(Unknown):
            PublicReadClosure(sha(canonical(decode(INITIAL))),{PATH0:sha(BLOB)})
    def test_unknown_wire_never_allows_response(self):
        g=started()
        with self.assertRaises(Unknown):
            g.response(RESPONSE,prior_public_wire_verified=False,read_pinned_blob=lambda p:BLOB)
        with self.assertRaises(Unknown): g.claim(NEXT)
    def test_lost_response_holds_exact_duplicate(self):
        g=started()
        for b in (INITIAL,NEXT):
            with self.assertRaises(Unknown): g.claim(b)
    def test_prior_response_different_blob(self):
        g=started()
        with self.assertRaises(Unknown): g.response(RESPONSE,prior_public_wire_verified=True,read_pinned_blob=lambda p:b'private')
    def test_full_body_tamper(self):
        mutations=[
           lambda v:v['messages'][-1].__setitem__('content','undesignated private output'),
           lambda v:v['messages'][-2]['tool_calls'][0].__setitem__('id','forged'),
           lambda v:v['messages'][-2].__setitem__('content','arbitrary generation'),
           lambda v:v['messages'][-2].__setitem__('reasoning_content','unproven'),
           lambda v:v['messages'][0].__setitem__('content','changed system prompt'),
           lambda v:v['tools'].append({'type':'unknown'}),
           lambda v:v.__setitem__('previous_response_id','opaque cache'),
           lambda v:v.__setitem__('stream',1),
           lambda v:v['messages'][-2]['tool_calls'][0]['function'].__setitem__('arguments','{"path":"/work/private"}'),
        ]
        for mutate in mutations:
            v=decode(NEXT);mutate(v)
            with self.subTest(mutate=mutate):
                with self.assertRaises(Unknown): continued().claim(canonical(v))
    def test_response_arbitrary_or_unknown_content(self):
        bad=[
            RESPONSE.replace(b'\x22role\x22:\x22assistant\x22',b'\x22role\x22:\x22assistant\x22,\x22content\x22:\x22arbitrary\x22'),
            RESPONSE.replace(b'\x22role\x22:\x22assistant\x22',b'\x22role\x22:\x22assistant\x22,\x22reasoning_content\x22:\x22arbitrary\x22'),
            RESPONSE.replace(b'\x22name\x22:\x22read\x22',b'\x22name\x22:\x22glob\x22'),
            RESPONSE.replace(b'/work/rust/cix-native/Makefile',b'/work/private'),
            RESPONSE.replace(b'/work/rust/cix-native/Makefile',b'/work/rust/cix-native/Makefile') .replace(b'\\\"path\\\":',b'\\\"path\\\": ',1),
            RESPONSE.replace(b'\x22index\x22:0',b'\x22index\x22:0,\x22index\x22:0',1),
            RESPONSE.replace(b'\x22finish_reason\x22:\x22tool_calls\x22',b'\x22finish_reason\x22:\x22stop\x22'),
            RESPONSE[:-8],
            RESPONSE+b'data: unexpected\n\n',
        ]
        for raw in bad:
            self.assertNotEqual(raw, RESPONSE)
            with self.assertRaises(Unknown): started().response(raw,prior_public_wire_verified=True,read_pinned_blob=lambda p:BLOB)
    def test_repeated_call_id_cannot_extend_chain(self):
        g=continued();g.claim(NEXT)
        with self.assertRaises(Unknown):
            g.response(RESPONSE,prior_public_wire_verified=True,read_pinned_blob=lambda p:BLOB)
    def test_initial_unknown_field(self):
        v=decode(INITIAL);v['metadata']={'private':'unknown'}
        with self.assertRaises(Unknown): guard().claim(canonical(v))
    def test_non_text_bounded(self):
        for raw in (b'\xff',b'\x00',b'a\r\n',b'\tprivate',b'a'*1001):
            with self.assertRaises(Unknown): stock_read(PATH0,raw)
    def test_source_path_traversal(self):
        with self.assertRaises(Unknown): stock_read('/work/../secret',BLOB)
    def test_exact_wire_digest_changes_any_content(self):
        v=decode(NEXT);p=expected_stock_wire(v,'fixture/model:free')
        v['messages'][-1]['content']='changed'
        self.assertNotEqual(p,expected_stock_wire(v,'fixture/model:free'))
if __name__=='__main__': unittest.main()
