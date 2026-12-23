"""Host/gateway shared protected append-only proof for owner public read class.
No deployment/provider selection, credentials or worker-owned authority here.
"""
import base64,hashlib,json,os,re,stat,time
from pathlib import Path
from public_closure import (
    PublicReadClosure,Unknown,canonical,decode,sha,expected_stock_wire,parse_read_response,
    MAX_BODY,MAX_BLOB,PATH,HASH,
)

NONCE=re.compile(r'[a-f0-9]{32}\Z')
BINDINGS=('x-uif-run-id','x-uif-issue-id','x-opencode-session-id','x-uif-role','x-uif-ordinal')
MAX_RECORD=MAX_BODY
MAX_CHAIN=8

def key(*parts):
    return sha('\0'.join(parts).encode())

def owner_root(root):
    fd=os.open(root,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
    st=os.fstat(fd)
    if st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700:
        os.close(fd);raise Unknown('owner directory unavailable')
    return fd

def read_raw(root,name,maxsize=MAX_RECORD):
    if '/' in name or name in ('','.','..'): raise Unknown('invalid owner file')
    fd=owner_root(root)
    try:
        obj=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
        with os.fdopen(obj,'rb') as stream:
            st=os.fstat(stream.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1 or not 0<st.st_size<=maxsize:
                raise Unknown('owner file unavailable')
            raw=stream.read(maxsize+1)
            if len(raw)!=st.st_size: raise Unknown('owner file changed')
            return raw
    finally: os.close(fd)

def create_exact(root,name,obj):
    raw=canonical(obj)
    if len(raw)>MAX_RECORD: raise Unknown('owner record too large')
    fd=owner_root(root)
    try:
        n=os.open(name,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=fd)
        with os.fdopen(n,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.fsync(fd)
        return sha(raw)
    finally: os.close(fd)

def binding(rec):
    return {k:rec[k] for k in BINDINGS}

def attempt_name(rec):
    return 'closure-attempt-'+key(rec['x-uif-issue-id'],rec['x-uif-run-id'],rec['x-uif-ordinal'],rec['ingress_sha256'])+'.json'

def reserve_attempt(root,rec):
    """Before any potential transport; persists across relay restart.
    Existing exact marker means prior attempt (possibly unknown); do not replay.
    """
    obj={'version':2,'phase':'attempted','nonce':rec['nonce'],'manifest_sha256':rec['manifest_sha256'],
         'ingress_sha256':rec['ingress_sha256'],'closure_steps':rec['closure_steps'],**binding(rec)}
    return create_exact(root,attempt_name(rec),obj)

def verify_attempt(root,rec):
    try:
        raw=read_raw(root,attempt_name(rec),65536)
        obj=decode(raw)
        expected={'version':2,'phase':'attempted','nonce':rec['nonce'],'manifest_sha256':rec['manifest_sha256'],
                  'ingress_sha256':rec['ingress_sha256'],'closure_steps':rec['closure_steps'],**binding(rec)}
        return raw==canonical(expected) and canonical(obj)==canonical(expected)
    except (Unknown,OSError,ValueError,TypeError,KeyError):return False

def wire_name(nonce):
    if not NONCE.fullmatch(nonce):raise Unknown('invalid proof nonce')
    return 'closure-wire-'+nonce+'.json'

def wire_claim(root,rec,route):
    """Gateway only, after complete wire digest check, before possible send."""
    if not verify_attempt(root,rec):raise Unknown('host attempt unavailable')
    obj={'version':2,'phase':'wire-claimed','nonce':rec['nonce'],'manifest_sha256':rec['manifest_sha256'],
         'ingress_sha256':rec['ingress_sha256'],'route':route,'wire_sha256':rec['wire_sha256_by_provider'][route],
         'closure_steps':rec['closure_steps'],**binding(rec)}
    return create_exact(root,wire_name(rec['nonce']),obj)

def read_wire(root,rec):
    raw=read_raw(root,wire_name(rec['nonce']),65536);obj=decode(raw)
    expected={'version':2,'phase':'wire-claimed','nonce':rec['nonce'],'manifest_sha256':rec['manifest_sha256'],
         'ingress_sha256':rec['ingress_sha256'],'route':obj['route'],'wire_sha256':rec['wire_sha256_by_provider'][obj['route']],
         'closure_steps':rec['closure_steps'],**binding(rec)}
    if canonical(obj)!=canonical(expected) or not verify_attempt(root,rec):
        raise Unknown('prior wire claim unavailable')
    return obj,sha(raw)

def response_name(nonce):
    if not NONCE.fullmatch(nonce):raise Unknown('invalid proof nonce')
    return 'closure-response-'+nonce+'.json'

def record_response(root,rec,response,blob):
    """Host only, complete observed response. No worker or model-side hook file.
    A wire claim without complete response cannot advance.
    """
    wire,wire_sha=read_wire(root,rec)
    _,path,_=parse_read_response(response)
    if len(blob)>MAX_BLOB: raise Unknown('read too large')
    obj={'version':2,'phase':'completed-read-response','nonce':rec['nonce'],'wire_sha256':wire_sha,
         'response_b64':base64.b64encode(response).decode(),'response_sha256':sha(response),
         'blob_b64':base64.b64encode(blob).decode(),'blob_sha256':sha(blob),'path':path}
    return {'nonce':rec['nonce'],'response_sha256':create_exact(root,response_name(rec['nonce']),obj)}

def manifest_class(manifest):
    if manifest.get('schema')!='uif-public-disclosure/v2' or manifest.get('role')!='read' or manifest.get('stage')!='evidence' or manifest.get('prior_history')!='fresh-only' or manifest.get('complete_body_authorization')!='public-read-closure/v1':
        raise Unknown('owner class unavailable')
    c=manifest.get('closure')
    if not isinstance(c,dict) or set(c)!={'initial_ingress_sha256','wire_models','allow_public_protocol_ids'} or c['allow_public_protocol_ids'] is not True:
        raise Unknown('owner closure invalid')
    blobs=manifest.get('source_blobs_sha256')
    if not isinstance(blobs,dict):raise Unknown('owner blobs missing')
    files={'/work/'+k:v for k,v in blobs.items()}
    models=c['wire_models']
    if not isinstance(models,dict) or not models or len(models)>64 or any(not isinstance(k,str) or not k.startswith('external:') or not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9._:/-]{1,192}',v) for k,v in models.items()):
        raise Unknown('wire projection unavailable')
    return c['initial_ingress_sha256'],files,models

def expected_wires(obj,models):
    return {route:expected_stock_wire(obj,model) for route,model in models.items()}

def verify_closure(root,manifest,rec,body):
    """Gateway independently reconstructs each request and owner-pinned result.

    Receipt refs are host-only and raw source/response material remains in
    protected dir. All tokens of current complete body must equal derived
    transcript; exact final wire projection is separately checked by gateway.
    """
    try:
        initial_hash,files,models=manifest_class(manifest)
        refs=rec['closure_steps']
        if not isinstance(refs,list) or len(refs)>MAX_CHAIN or not isinstance(body,dict):
            return False
        messages=body.get('messages')
        if not isinstance(messages,list) or len(messages)!=2+2*len(refs):
            return False
        initial=dict(body,messages=messages[:2])
        g=PublicReadClosure(initial_hash,files,allow_protocol_ids=True)
        prefix=canonical(initial)
        for i,ref in enumerate(refs):
            if not isinstance(ref,dict) or set(ref)!={'nonce','response_sha256'} or not NONCE.fullmatch(ref['nonce']) or not HASH.fullmatch(ref['response_sha256']):
                return False
            d=g.claim(prefix)
            prior={'nonce':ref['nonce'],'manifest_sha256':rec['manifest_sha256'],'ingress_sha256':d,
                   'wire_sha256_by_provider':expected_wires(decode(prefix),models),'closure_steps':refs[:i],**binding(rec)}
            wire,wsha=read_wire(root,prior)
            rr=read_raw(root,response_name(ref['nonce']),MAX_RECORD)
            if sha(rr)!=ref['response_sha256']:return False
            report=decode(rr)
            if set(report)!={'version','phase','nonce','wire_sha256','response_b64','response_sha256','blob_b64','blob_sha256','path'} or report['version']!=2 or report['phase']!='completed-read-response' or report['nonce']!=ref['nonce'] or report['wire_sha256']!=wsha:
                return False
            response=base64.b64decode(report['response_b64'],validate=True)
            blob=base64.b64decode(report['blob_b64'],validate=True)
            if sha(response)!=report['response_sha256'] or sha(blob)!=report['blob_sha256'] or len(blob)>MAX_BLOB:
                return False
            _,path,_=parse_read_response(response)
            if path!=report['path']:return False
            g.response(response,prior_public_wire_verified=True,read_pinned_blob=lambda p:blob if p==path else b'')
            prefix=canonical(dict(body,messages=messages[:2+2*(i+1)]))
        _,d=g.candidate(canonical(body))
        return d==rec['ingress_sha256'] and expected_wires(body,models)==rec['wire_sha256_by_provider'] and verify_attempt(root,rec)
    except (Unknown,OSError,ValueError,TypeError,AttributeError,KeyError):return False
