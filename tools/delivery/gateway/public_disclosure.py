"""Protected local exact whole-exchange disclosure readback. Never infer public scope."""
import os,stat,time,json,re,hashlib,threading
from pathlib import Path
from public_closure_journal import verify_closure, wire_claim
HEX=re.compile(r'[a-f0-9]{64}\Z')
NONCE=re.compile(r'[a-f0-9]{32}\Z')
UUID=re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z')
RUN=re.compile(r'run-[a-f0-9]+\Z')
SESSION=re.compile(r'ses_[A-Za-z0-9]+\Z')
# These exact provider classes use public-only owner policy. No new adapter or account enrollment.
PUBLIC_ONLY=frozenset({'xkiro','requesty','bazaarlink','gemini','zro','septor','kilo'})
BINDINGS=('x-uif-run-id','x-uif-issue-id','x-opencode-session-id','x-uif-role','x-uif-ordinal')
PROOF_FIELDS=frozenset(('version','scope','nonce','issued_unix','expires_unix','ingress_fields',
                       'ingress_sha256','manifest_sha256','wire_sha256_by_provider',*BINDINGS))
SERVER_ONLY={'litellm_session_id','litellm_trace_id','metadata','litellm_metadata','litellm_call_id'}
def digest(data):
 return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()).hexdigest()
def strict_object(pairs):
 result={}
 for k,v in pairs:
  if k in result:raise ValueError('duplicate key')
  result[k]=v
 return result
def load_json(value):
 return json.loads(value,object_pairs_hook=strict_object,
                   parse_constant=lambda _:(_ for _ in ()).throw(ValueError('nonfinite')))
def current_manifest(root,rec):
 try:
  expected=rec['manifest_sha256']
  if not isinstance(expected,str) or not HEX.fullmatch(expected):return False
  name='public-disclosure-'+hashlib.sha256(rec['x-uif-issue-id'].encode()).hexdigest()+'.json'
  fd=os.open(root,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
  try:
   st=os.fstat(fd)
   if st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700:return False
   child=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
   with os.fdopen(child,'rb') as f:
    st=os.fstat(f.fileno())
    if st.st_uid!=os.geteuid() or not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1 or not 1<=st.st_size<=65536:return False
    raw=f.read(65537)
    if len(raw)!=st.st_size or hashlib.sha256(raw).hexdigest()!=expected:return False
    m=load_json(raw)
    if isinstance(m,dict) and m.get('schema')=='uif-public-disclosure/v2':
     return (rec.get('version')==2 and m.get('issue_id')==rec['x-uif-issue-id'] and
             verify_closure(root,m,rec,rec.get('_closure_body')))
    if (not isinstance(m,dict) or m.get('schema')!='uif-public-disclosure/v1'
        or m.get('issue_id')!=rec['x-uif-issue-id'] or m.get('role')!=rec['x-uif-role']
        or m.get('stage')!='evidence' or m.get('prior_history')!='fresh-only'
        or m.get('complete_body_authorization')!='explicit-exact-canonical-bodies'
        or not isinstance(m.get('requests'),list)):return False
    matches=[x for x in m['requests'] if isinstance(x,dict) and x.get('ingress_sha256')==rec['ingress_sha256']]
    return len(matches)==1 and matches[0].get('wire_sha256_by_provider')==rec['wire_sha256_by_provider']
  finally:os.close(fd)
 except (OSError,ValueError,TypeError,KeyError):return False
def accepted(root,headers,body,now=None):
 """No body, key, proof ID or failure values printed; unknown returns None."""
 if headers.get('x-uif-trusted-ingress')!='host':return None
 if not isinstance(body,dict):return None
 nonce=headers.get('x-uif-proof-nonce')
 if not isinstance(nonce,str) or not NONCE.fullmatch(nonce):return None
 fd=None
 try:
  fd=os.open(root,os.O_DIRECTORY|os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC)
  st=os.fstat(fd)
  if st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)!=0o700:return None
  name=nonce+'.json';used=nonce+'.used'
  inp=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
  with os.fdopen(inp,'rb') as f:
   st=os.fstat(f.fileno())
   if (st.st_uid!=os.geteuid() or not stat.S_ISREG(st.st_mode) or
       stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1 or not 1<=st.st_size<=65536):return None
   raw=f.read(65537)
   if len(raw)!=st.st_size:return None
  # Exclusive custody even under concurrent duplicate requests.
  os.link(name,used,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
  lk=os.stat(used,dir_fd=fd,follow_symlinks=False)
  if (lk.st_dev,lk.st_ino)!=(st.st_dev,st.st_ino):return None
  os.unlink(name,dir_fd=fd);os.fsync(fd)
  rec=load_json(raw)
  if not isinstance(rec,dict) or type(rec.get('version')) is not int or rec['version'] not in (1,2):return None
  if set(rec)!=(PROOF_FIELDS if rec['version']==1 else PROOF_FIELDS|{'closure_steps'}):return None
  if rec['scope']!='public' or rec['nonce']!=nonce:return None
  now=int(time.time()) if now is None else now
  start,end=rec['issued_unix'],rec['expires_unix']
  if type(start) is not int or type(end) is not int or not start<=now<=end or not 0<end-start<=60:return None
  if any(type(rec[k]) is not str or not rec[k] or headers.get(k)!=rec[k] for k in BINDINGS):return None
  if not (UUID.fullmatch(rec['x-uif-issue-id']) and RUN.fullmatch(rec['x-uif-run-id']) and SESSION.fullmatch(rec['x-opencode-session-id']) and rec['x-uif-role']=='read' and rec['x-uif-ordinal']=='1'):return None
  fields=rec['ingress_fields']
  if (not isinstance(body,dict) or not isinstance(fields,list) or not fields or
      any(not isinstance(k,str) for k in fields) or fields!=sorted(set(fields)) or
      not set(fields)<=set(body) or set(body)-set(fields)-SERVER_ONLY):return None
  if not isinstance(rec['ingress_sha256'],str) or not HEX.fullmatch(rec['ingress_sha256']) or not isinstance(rec['manifest_sha256'],str) or not HEX.fullmatch(rec['manifest_sha256']):return None
  if digest({k:body[k] for k in fields})!=rec['ingress_sha256']:return None
  wire=rec['wire_sha256_by_provider']
  if not isinstance(wire,dict) or not wire or any(not isinstance(k,str) or not k or
     not isinstance(v,str) or not HEX.fullmatch(v) for k,v in wire.items()):return None
  if rec['version']==2:rec['_closure_body']={k:body[k] for k in fields}
  return rec if current_manifest(root,rec) else None
 except (OSError,ValueError,TypeError,KeyError):return None
 finally:
  if fd is not None:os.close(fd)

def is_public_route(route):
 if not isinstance(route,str) or not route.startswith('external:'):return False
 return route[len('external:'):].split('/',1)[0] in PUBLIC_ONLY

def permitted(root,rec,route,now=None):
 """An exact still-current provider wire authorization, not availability."""
 if not is_public_route(route):return True
 if not isinstance(rec,dict):return False
 now=int(time.time()) if now is None else now
 try:
  return (rec['issued_unix']<=now<=rec['expires_unix']
          and route in rec['wire_sha256_by_provider']
          and current_manifest(root,rec))
 except (KeyError,TypeError,ValueError):return False

class WireScopeDenied(RuntimeError):
 """No request bytes may reach a public-only upstream after scope loss."""

def verify_wire(root,rec,route,body):
 if not permitted(root,rec,route):raise WireScopeDenied('Public exchange authority unavailable before provider request.')
 try: actual=digest(load_json(body))
 except (ValueError,TypeError):raise WireScopeDenied('Public exchange wire body unavailable.')
 if actual!=rec['wire_sha256_by_provider'][route]:
  raise WireScopeDenied('Public exchange wire body differs before provider request.')

_wire_lock=threading.Lock()

def claim_wire(root,rec,route,body):
 # The proof is a single original provider transport. Once the exact wire
 # can leave, do not replay it or give another candidate the same custody.
 with _wire_lock:
  if not isinstance(rec,dict) or rec.get('_wire_claimed'):
   raise WireScopeDenied('Original public exchange transport already claimed.')
  verify_wire(root,rec,route,body)
  if rec.get('version')==2:
   try:wire_claim(root,rec,route)
   except (OSError,ValueError,TypeError,KeyError):raise WireScopeDenied('Original closure wire custody unavailable.')
  rec['_wire_claimed']=True
