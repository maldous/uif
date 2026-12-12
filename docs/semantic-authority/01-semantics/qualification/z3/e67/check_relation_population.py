"""Bounded C06 role denotation. Exact IDs are abstract tokens. Type membership
and independently selected expected populations are inputs, not decoded catalogue.
"""
import ctypes as C, ctypes.util, itertools, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
 f=getattr(z,n);f.restype=r;f.argtypes=a;return f
P=C.c_void_p; S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
def op(o,*a):return '('+o+' '+' '.join(map(str,a))+')'
def A(*a):return op('and',*a) if a else 'true'
def O(*a):return op('or',*a) if a else 'false'
def E(a,b):return op('=',a,b)
def N(a):return op('not',a)
def I(c,a,b):return op('ite',c,a,b)
def count(xs):return op('+',*(I(x,1,0) for x in xs)) if len(xs)>1 else (I(xs[0],1,0) if xs else '0')
def unique(xs):return A(*(N(E(a,b)) for i,a in enumerate(xs) for b in xs[i+1:]))
results=[]
for n,m in itertools.product(range(2,4),range(5)):
 b=['(set-logic QF_LIA)'];q=[]
 def dec(x,t='Int'):b.append(f'(declare-const {x} {t})');return x
 def df(x,t,e):b.append(f'(define-fun {x} () {t} {e})');return x
 def ass(e):b.append(f'(assert {e})')
 rel=dec('relation');typ=dec('relationType')
 ids=[dec(f'role{i}') for i in range(n)];owners=[dec(f'roleOwner{i}') for i in range(n)]
 lo=[dec(f'lo{i}') for i in range(n)];hi=[dec(f'hi{i}') for i in range(n)]
 ordered=[dec(f'ordered{i}','Bool') for i in range(n)];distinct=[dec(f'distinct{i}','Bool') for i in range(n)]
 bid=[dec(f'binding{j}') for j in range(m)];bo=[dec(f'owner{j}') for j in range(m)];br=[dec(f'roleRef{j}') for j in range(m)]
 subject=[dec(f'subject{j}') for j in range(m)];revision=[dec(f'revision{j}') for j in range(m)]
 pos=[dec(f'position{j}') for j in range(m)];selected=[dec(f'included{j}','Bool') for j in range(m)]
 conforms=[[dec(f'conforms{i}_{j}','Bool') for j in range(m)] for i in range(n)]
 for i in range(n):ass(A(op('>=',lo[i],0),op('>=',hi[i],lo[i])))
 for p in pos:ass(op('>=',p,-1)) # -1 denotes absent in this encoding
 # Closed population is every independently expected slot, not a free pass flag.
 matches=[[E(br[j],ids[i]) for j in range(m)] for i in range(n)]
 closure=A(*selected);base=A(closure,unique(ids),unique(bid),* (E(x,typ) for x in owners),* (E(x,rel) for x in bo), 'true' if m>=2 else 'false')
 belongs=A(*(O(*(A(matches[i][j],conforms[i][j]) for i in range(n))) for j in range(m)))
 local=[];alternate=[]
 for i in range(n):
  mask=matches[i];card=count(mask)
  positions=A(*(op('=>',mask[j],I(ordered[i],op('>=',pos[j],0),E(pos[j],-1))) for j in range(m)))
  pair=A(*(op('=>',A(mask[j],mask[k]),A(op('=>',ordered[i],N(E(pos[j],pos[k]))),op('=>',distinct[i],N(E(subject[j],subject[k]))))) for j in range(m) for k in range(j+1,m)))
  local.append(A(op('<=',lo[i],card),op('<=',card,hi[i]),positions,pair))
  # Alternative explicit subset enumeration and constraints over just those members.
  cases=[]
  for bits in itertools.product([False,True],repeat=m):
   js=[j for j,x in enumerate(bits) if x]
   cases.append(A(*(mask[j] if bits[j] else N(mask[j]) for j in range(m)),op('<=',lo[i],len(js)),op('<=',len(js),hi[i]),*(I(ordered[i],op('>=',pos[j],0),E(pos[j],-1)) for j in js),*(op('=>',ordered[i],N(E(pos[j],pos[k]))) for j,k in itertools.combinations(js,2)),*(op('=>',distinct[i],N(E(subject[j],subject[k]))) for j,k in itertools.combinations(js,2))))
  alternate.append(O(*cases))
 valid=df('qualified','Bool',A(base,belongs,*local))
 ref=df('reference','Bool',A(base,belongs,*alternate))
 q += [('representation_equivalence',N(E(valid,ref)),'unsat'),('omitted_population',A(valid,N(closure)),'unsat'),('role_owner_mismatch',A(valid,N(E(owners[0],typ))),'unsat')]
 if m:
  q += [('binding_owner_mismatch',A(valid,N(E(bo[0],rel))),'unsat'),('unknown_role',A(valid,N(O(*(matches[i][0] for i in range(n))))),'unsat'),('no_conforming_type',A(valid,N(O(*(A(matches[i][0],conforms[i][0]) for i in range(n))))),'unsat'),('unordered_position',A(valid,matches[0][0],N(ordered[0]),N(E(pos[0],-1))),'unsat')]
 if m>=2:
  q += [('nonvacuous_joint_witness',valid,'sat'),('duplicate_binding_identity',A(valid,E(bid[0],bid[1])),'unsat'),('duplicate_ordered_position',A(valid,ordered[0],matches[0][0],matches[0][1],E(pos[0],pos[1])),'unsat'),('same_subject_different_revision',A(valid,distinct[0],matches[0][0],matches[0][1],E(subject[0],subject[1]),N(E(revision[0],revision[1]))),'unsat'),('mutation_ignore_role_constraints',A(base,belongs,matches[0][0],matches[0][1],E(lo[0],1),E(hi[0],1),N(valid)),'sat')]
 for name,expr,want in q:
  smt='(reset)\n'+'\n'.join(b)+'\n(assert '+expr+')\n(check-sat)\n'+('(get-model)\n' if want=='sat' else '')
  out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==want,(n,m,name,out)
  results.append(dict(roles=n,bindings=m,name=name,expected=want,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='2..3 roles, 0..4 bindings; finite maxima, Nat positions or absent, resolved type facts, abstract exact IDs and logical subject IDs; complete expected roles are fixed slots; no catalogue decoder or Lean serializer proof',results=results),indent=2))
