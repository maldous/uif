"""Bounded E67 field population correspondence, not complete authority semantics.
Independent journal/row/submitted populations, exact natural identities, arbitrary
referenced target IDs (including dangling IDs), per-edge authority oracle.
Two finite presentations: raw-index and extensional edge-union membership.
"""
import ctypes as C, ctypes.util, json, itertools
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
 f=getattr(z,n); f.restype=r; f.argtypes=a; return f
P=C.c_void_p; S=C.c_char_p
cfg=api('Z3_mk_config',P,[])(); ctx=api('Z3_mk_context',P,[P])(cfg); api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]); version=api('Z3_get_full_version',S,[])().decode()
N=3; R=3; T=2; U=3
b=['(set-logic QF_LIA)']
def A(*xs):return '(and '+' '.join(xs)+')' if xs else 'true'
def O(*xs):return '(or '+' '.join(xs)+')' if xs else 'false'
def Not(x):return f'(not {x})'
def Eq(x,y):return f'(= {x} {y})'
def Le(x,y):return f'(<= {x} {y})'
def Lt(x,y):return f'(< {x} {y})'
def Imp(x,y):return f'(=> {x} {y})'
def decl(x,t):b.append(f'(declare-const {x} {t})');return x
def define(x,e):b.append(f'(define-fun {x} () Bool {e})');return x
def ass(x):b.append(f'(assert {x})')
for x in ['journal','key','watermark','knownAt','validAt']:decl(x,'Int')
for x in ['journal','key','watermark']:ass(Le(0,x))
for i in range(N):
 decl(f'p{i}','Bool')
 for k in ['id','j','k','seq','recorded','assessed','start','finish']:decl(f'{k}{i}','Int')
 for k in ['id','j','k','seq']:ass(Le(0,f'{k}{i}'))
 define(f'vis{i}',A(f'p{i}',Eq(f'j{i}','journal'),Le(f'seq{i}','watermark'),Le(f'recorded{i}','knownAt')))
 define(f'rel{i}',A(f'vis{i}',Eq(f'k{i}','key')))
 define(f'cur{i}',A(f'rel{i}',Le(f'assessed{i}','validAt'),Le(f'start{i}','validAt'),Lt('validAt',f'finish{i}')))
for r in range(R):
 decl(f'row{r}','Bool');decl(f'src{r}','Int');decl(f'bp{r}','Bool');decl(f'bound{r}','Int')
 for t in range(T):
  decl(f'has{r}{t}','Bool');decl(f'tgt{r}{t}','Int');decl(f'q{r}{t}','Bool');ass(Le(0,f'tgt{r}{t}'))
for u in range(U):
 decl(f'sub{u}','Bool');decl(f'ssrc{u}','Int');decl(f'stgt{u}','Int');decl(f'sbp{u}','Bool');decl(f'sbound{u}','Int');ass(Le(0,f'stgt{u}'))
# Edge tuple = (presence, source record slot, exact target identity, option tag, boundary).
raw=[(A(f'row{r}',f'has{r}{t}'),f'src{r}',f'tgt{r}{t}',f'bp{r}',f'bound{r}',f'q{r}{t}') for r in range(R) for t in range(T)]
sub=[(f'sub{u}',f'ssrc{u}',f'stgt{u}',f'sbp{u}',f'sbound{u}',None) for u in range(U)]
def same(e,d):return A(Eq(e[1],d[1]),Eq(e[2],d[2]),Eq(e[3],d[3]),Imp(e[3],Eq(e[4],d[4])))
def rel(e):return O(*(A(Eq(e[1],i),f'rel{i}') for i in range(N)))
def derived(e):return A(e[0],rel(e))
def valid(e,q):
 return A(e[3],q,O(*(A(Eq(e[1],i),f'rel{i}',f'rel{j}',Eq(f'id{j}',e[2]),Not(Eq(f'id{i}',f'id{j}')),Eq(f'k{i}',f'k{j}'),Lt(f'assessed{j}',f'assessed{i}'),Le(f'assessed{i}',e[4])) for i in range(N) for j in range(N))))
def match(e,items,filter):return O(*(A(filter(d),same(e,d)) for d in items))
# Independent closure: no duplicated exact record IDs or journal sequence,
# one field row per record; sets cannot repeat target identity.
journalok=A(*(Imp(A(f'p{i}',f'p{j}'),A(Not(Eq(f'id{i}',f'id{j}')),Not(A(Eq(f'j{i}',f'j{j}'),Eq(f'seq{i}',f'seq{j}'))))) for i,j in itertools.combinations(range(N),2)))
rowok=A(*(Imp(f'row{r}',O(*(A(f'p{i}',Eq(f'src{r}',i)) for i in range(N)))) for r in range(R)))
rowexact=A(*(Eq('(+ '+' '.join(f'(ite {A(f"row{r}",Eq(f"src{r}",i))} 1 0)' for r in range(R))+')',f'(ite p{i} 1 0)') for i in range(N)))
setok=A(*(Imp(A(f'row{r}',f'has{r}{t}',f'has{r}{v}'),Not(Eq(f'tgt{r}{t}',f'tgt{r}{v}'))) for r in range(R) for t,v in itertools.combinations(range(T),2)))
subok=A(*(Imp(A(e[0],d[0]),Not(same(e,d))) for e,d in itertools.combinations(sub,2)))
# Submitted source slot must denote a journal record for representable inputs.
# Outside-source submissions remain possible as malformed entries, rejected by exactness.
# Same raw edge/boundary must have same oracle decision, independent of index.
for e,d in itertools.combinations(raw,2):ass(Imp(A(e[0],d[0],same(e,d)),Eq(e[5],d[5])))
def rawvalid(e):return valid(e,e[5])
closure=define('closure',A(journalok,rowok,rowexact,setok,subok))
for i,e in enumerate(raw):
 define(f'der{i}',derived(e));define(f'v{i}',rawvalid(e))
# Index-based expansion of Lean indexedComplete.
idx=define('indexedComplete',A(closure,*(Imp(derived(e),A(match(e,sub,lambda d:d[0]),rawvalid(e))) for e in raw),*(Imp(d[0],match(d,raw,derived)) for d in sub)))
# Extensional complete: quantify over every edge in union of raw/submitted.
# The union suffices because edges outside it have both membership predicates false.
def D(e):return match(e,raw,derived)
def M(e):return match(e,sub,lambda d:d[0])
def V(e):return match(e,raw,lambda d:A(d[0],rawvalid(d)))
ext=define('extensionalComplete',A(closure,*(Imp(e[0],A(Eq(D(e),M(e)),Imp(D(e),V(e)))) for e in raw+sub)))
for j in range(N):
 define(f'isup{j}',O(*(A(derived(e),rawvalid(e),Eq(e[2],f'id{j}'),Le(e[4],'validAt')) for e in raw)))
 define(f'esup{j}',O(*(A(e[0],D(e),V(e),Eq(e[2],f'id{j}'),e[3],Le(e[4],'validAt')) for e in raw+sub)))
 define(f'ieff{j}',A(f'cur{j}',Not(f'isup{j}')));define(f'eeff{j}',A(f'cur{j}',Not(f'esup{j}')))
q=[('integrated_positive',A(idx,'isup0','ieff1','p2'),'sat'),('complete_equivalence',Not(Eq(idx,ext)),'unsat')]
for j in range(N):q.extend([(f'suppression_equivalence_{j}',Not(Eq(f'isup{j}',f'esup{j}')),'unsat'),(f'effective_equivalence_{j}',Not(Eq(f'ieff{j}',f'eeff{j}')),'unsat')])
q += [('negative_sequence',Lt('seq0',0),'unsat'),('negative_watermark',Lt('watermark',0),'unsat'),('dangling_target_blocks',A(idx,'der0',*(Not(Eq(raw[0][2],f'id{j}')) for j in range(N))),'unsat'),('dangling_target_representable',A('closure','der0',*(Not(Eq(raw[0][2],f'id{j}')) for j in range(N)),Not(idx)),'sat'),('duplicate_journal_identity_blocks',A(idx,'p0','p1',Eq('id0','id1')),'unsat'),('duplicate_sequence_blocks',A(idx,'p0','p1',Eq('j0','j1'),Eq('seq0','seq1')),'unsat'),('duplicate_submitted_blocks',A(idx,sub[0][0],sub[1][0],same(sub[0],sub[1])),'unsat'),('per_edge_authority_distinct',A('closure','der0','der1',raw[0][5],Not(raw[1][5])),'sat'),('unqualified_edge_blocks',A(idx,'der0',Not(raw[0][5])),'unsat'),('omission_blocks',A(idx,'der0',Not(M(raw[0]))),'unsat'),('extra_blocks',A(idx,sub[0][0],Not(D(sub[0]))),'unsat'),('missing_boundary_blocks',A(idx,'der0',Not(raw[0][3])),'unsat'),('expiry_no_resurrection',A(idx,'isup0','ieff0'),'unsat')]
results=[]
for name,expr,expected in q:
 s='(reset)\n'+'\n'.join(b)+f'\n(assert {expr})\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
 out=run(ctx,s.encode()).decode().strip();status=out.splitlines()[0];results.append({'name':name,'expected':expected,'actual':status,'model':out.split('\n',1)[1] if status=='sat' and '\n' in out else None});assert status==expected,(name,status,out[:500])
print(json.dumps({'z3':version,'scope':'3 record slots, 3 row slots, 2 target occurrences per row, 3 submitted edge slots; full authority and field authenticity are external; source indices denote record values only under exact enumeration; key equivalence abstracted to a natural key ID','results':results},indent=2))
