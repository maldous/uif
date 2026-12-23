"""Dormant trusted-host closure prototype. Not imported by production.

The owner/native validated initial body and pinned blobs are independent inputs.
The trusted relay must feed complete observed responses, never model hook claims.
The only derived transcript allowed is a structured read call (no free text),
followed by an independently reconstructed, byte-identical public Git blob read.
No provider routing or transport side effect occurs here.
"""
import hashlib
import json
import re
from copy import deepcopy

MAX_BODY=24*1024*1024
MAX_BLOB=128*1024
MAX_LINES=1000
PATH=re.compile(r'/work/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*(?:/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)*\Z')
CALL=re.compile(r'call_[A-Za-z0-9_]{1,64}\Z')
HASH=re.compile(r'[a-f0-9]{64}\Z')
REQUEST_KEYS={'model','messages','tools','stream','stream_options','max_completion_tokens'}

class Unknown(ValueError):
    """No disclosure proof; ordinary provider selection may continue."""

def canonical(obj):
    return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def decode(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BODY:
        raise Unknown('unbounded body')
    def unique(pairs):
        obj={}
        for k,v in pairs:
            if k in obj: raise Unknown('duplicate key')
            obj[k]=v
        return obj
    def bad(_): raise Unknown('nonfinite value')
    try:
        return json.loads(raw,object_pairs_hook=unique,parse_constant=bad)
    except (ValueError,TypeError,UnicodeError) as e:
        raise Unknown('bad JSON') from e

def stock_read(path, blob):
    """Strict observed UTF-8 LF text subset; unknown formatting stays ordinary."""
    if not PATH.fullmatch(path) or not isinstance(blob,bytes) or not 0<len(blob)<=MAX_BLOB:
        raise Unknown('unsupported read')
    try:
        text=blob.decode('utf-8',errors='strict')
    except UnicodeError as e:
        raise Unknown('not UTF-8') from e
    if any(ord(ch)<32 and ch!='\n' or ord(ch)==127 for ch in text):
        raise Unknown('unknown formatting')
    rows=text.split('\n')
    if rows[-1]=='': rows.pop()
    if not rows or len(rows)>MAX_LINES or any(len(row)>1000 for row in rows):
        raise Unknown('unsupported read size')
    return f'Read file {path}, lines 1-{len(rows)}\n'+'\n'.join(f'{i}: {row}' for i,row in enumerate(rows,1))

def parse_read_response(raw):
    """Accept exactly one complete witnessed OpenAI-compatible SSE read call.

    No response text, reasoning, opaque artifacts, hidden cache references,
    second tool call, unknown frame field, incomplete finish, or trailing data.
    """
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BODY:
        raise Unknown('unbounded response')
    chunks=raw.split(b'\n\n')
    if chunks[-1:]!=[b''] or len(chunks)<3 or chunks[-2]!=b'data: [DONE]':
        raise Unknown('incomplete SSE')
    frames=chunks[:-2]
    role=False; finish=False; usage=False; call_id=None; name=''; args=''; identity=None
    for row in frames:
        if usage or not row.startswith(b'data: ') or b'\n' in row:
            raise Unknown('unexpected SSE frame')
        obj=decode(row[6:])
        if not isinstance(obj,dict) or set(obj) not in ({'id','object','created','model','choices'},{'id','object','created','model','choices','usage'}) or obj.get('object')!='chat.completion.chunk':
            raise Unknown('unsupported chunk')
        key=(obj['id'],obj['created'],obj['model'])
        if identity is None: identity=key
        if key!=identity: raise Unknown('different stream identity')
        choices=obj['choices']
        # Actual stock LiteLLM appends one purely numeric usage-only chunk
        # after the complete tool call. These counters are not propagated.
        if finish:
            u=obj.get('usage')
            if choices!=[] or not isinstance(u,dict) or set(u)!={'prompt_tokens','completion_tokens','total_tokens'} or any(type(x) is not int or not 0<=x<=1000000000 for x in u.values()) or u['total_tokens']!=u['prompt_tokens']+u['completion_tokens']:
                raise Unknown('unknown post-finish content')
            usage=True
            continue
        if 'usage' in obj:raise Unknown('unexpected usage payload')
        if not isinstance(choices,list) or len(choices)!=1: raise Unknown('choice count')
        c=choices[0]
        if not isinstance(c,dict) or set(c)!={'index','delta','finish_reason'} or c['index']!=0:
            raise Unknown('unsupported choice')
        d=c['delta']
        if not isinstance(d,dict) or set(d)-{'role','tool_calls','content'} or d.get('content') is not None:
            raise Unknown('dynamic assistant content')
        if 'role'in d:
            if role or d['role']!='assistant': raise Unknown('unexpected role')
            role=True
        if 'tool_calls'in d:
            tc=d['tool_calls']
            if not isinstance(tc,list) or len(tc)!=1: raise Unknown('tool count')
            x=tc[0]
            if not isinstance(x,dict) or set(x)-{'index','id','type','function'} or x.get('index')!=0:
                raise Unknown('tool index')
            if 'id'in x:
                if call_id is not None or not isinstance(x['id'],str) or not CALL.fullmatch(x['id']):
                    raise Unknown('unknown protocol ID')
                call_id=x['id']
            if x.get('type','function')!='function': raise Unknown('tool type')
            f=x.get('function',{})
            if not isinstance(f,dict) or set(f)-{'name','arguments'}: raise Unknown('tool shape')
            for key in ('name','arguments'):
                if key in f and not isinstance(f[key],str): raise Unknown('tool fragment')
            name+=f.get('name','');args+=f.get('arguments','')
        if c['finish_reason'] is not None:
            if c['finish_reason']!='tool_calls': raise Unknown('no complete tool call')
            finish=True
    if not role or not finish or call_id is None or name!='read':
        raise Unknown('unsupported response')
    a=decode(args.encode())
    if not isinstance(a,dict) or set(a)!={'path'} or not isinstance(a['path'],str) or not PATH.fullmatch(a['path']) or args.encode()!=canonical(a):
        raise Unknown('unsupported read arguments')
    return {'role':'assistant','content':None,'tool_calls':[{'id':call_id,'type':'function','function':{'name':'read','arguments':args}}]},a['path'],call_id

class PublicReadClosure:
    """Per-original trusted host state. Inputs from owner, not the worker.

    Exact initial body and exact owner-approved blob bytes must independently
    originate from the native owner and public Git object readback. State
    never permits unknown transport replay. Any unknown continuation terminates
    the public chain; it does not deny ordinary work.
    """
    def __init__(self, initial_digest, blob_digests, *, allow_protocol_ids=False):
        if not isinstance(initial_digest,str) or not HASH.fullmatch(initial_digest) or not allow_protocol_ids:
            raise Unknown('owner class missing')
        if not isinstance(blob_digests,dict) or not blob_digests or len(blob_digests)>64:
            raise Unknown('owner blobs missing')
        if any(not isinstance(k,str) or not PATH.fullmatch(k) or not isinstance(v,str) or not HASH.fullmatch(v) for k,v in blob_digests.items()):
            raise Unknown('owner blobs invalid')
        self.initial_digest=initial_digest
        self.blobs=dict(blob_digests)
        self.body=None
        self.pending=False
        self.closed=False
        self.used=set()
        self.ids=set()
        self.next_body=None
    def candidate(self, raw):
        """Check actual complete body. Call before network, claim separately."""
        if self.closed or self.pending:
            raise Unknown('retained or closed transport')
        try:
            obj=decode(raw); d=sha(canonical(obj))
            if not isinstance(obj,dict) or set(obj)!=REQUEST_KEYS or obj.get('model')!='uif-tools':
                raise Unknown('unknown request envelope')
            if d in self.used: raise Unknown('duplicate original')
            if self.body is None:
                if d!=self.initial_digest or not isinstance(obj.get('messages'),list) or [m.get('role') for m in obj['messages']]!=['system','user']:
                    raise Unknown('unknown initial')
            elif self.next_body is None or canonical(obj)!=canonical(self.next_body):
                raise Unknown('unproven continuation')
            return obj,d
        except (Unknown,TypeError,KeyError,AttributeError,ValueError):
            self.closed=True
            raise Unknown('unproven request') from None
    def claim(self, raw):
        """Reserve each exact outbound body before possible provider effect."""
        obj,d=self.candidate(raw)
        self.body=deepcopy(obj); self.used.add(d); self.pending=True; self.next_body=None
        return d
    def response(self, raw, *, prior_public_wire_verified, read_pinned_blob):
        """Trusted relay feeds complete observed response; no worker attestation.

        read_pinned_blob must read the originally approved immutable Git object,
        never current worktree or a tool-supplied result.
        """
        if not self.pending or self.closed:
            raise Unknown('no exact original request')
        try:
            if not prior_public_wire_verified: raise Unknown('prior wire unproven')
            assistant,path,call_id=parse_read_response(raw)
            if call_id in self.ids or path not in self.blobs:
                raise Unknown('unknown read or reused ID')
            blob=read_pinned_blob(path)
            if sha(blob)!=self.blobs[path]: raise Unknown('blob changed')
            result={'role':'tool','tool_call_id':call_id,'content':stock_read(path,blob)}
            self.next_body=deepcopy(self.body); self.next_body['messages'] += [assistant,result]
            self.ids.add(call_id); self.pending=False
        except (Unknown,TypeError,ValueError,OSError,KeyError):
            self.closed=True
            raise Unknown('unproven response') from None

def expected_stock_wire(obj, upstream_model):
    """Prototype exact projection only for demonstrated stock OpenAI shape.

    No route/account authorization. Final request event hook must compare full
    wire digest before provider transmission. Unknown transforms are refused.
    """
    if set(obj)!=REQUEST_KEYS or not isinstance(upstream_model,str) or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,192}',upstream_model):
        raise Unknown('unsupported projection')
    out=deepcopy(obj);out['model']=upstream_model
    # Actual stock OpenAI-compatible normalization omits assistant null
    # content for structured tool-call messages. No other content change.
    for m in out['messages']:
        if set(m)=={'role','content','tool_calls'} and m['role']=='assistant' and m['content'] is None:
            del m['content']
    return sha(canonical(out))
