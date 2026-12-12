"""Finite unordered range correspondence: occurrence bijection vs counts."""
import ctypes as C, ctypes.util, itertools, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
    f=getattr(z,n);f.restype=r;f.argtypes=a;return f
P=C.c_void_p;S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
def op(o,*a):return '('+o+' '+' '.join(map(str,a))+')'
def A(*a):return op('and',*a) if a else 'true'
def O(*a):return op('or',*a) if a else 'false'
def E(a,b):return op('=',a,b)
def N(a):return op('not',a)
def count(xs,x):return op('+',*(op('ite',E(y,x),1,0) for y in xs)) if len(xs)>1 else (op('ite',E(xs[0],x),1,0) if xs else '0')
results=[]
for n in range(5):
 for m in range(5):
  xs=[f'x{i}' for i in range(n)];ys=[f'y{i}' for i in range(m)]
  b=['(set-logic QF_LIA)']+[f'(declare-const {x} Int)\n(assert (>= {x} 0))' for x in xs+ys]
  bij=O(*(A(*(E(xs[i],ys[j]) for i,j in enumerate(p))) for p in itertools.permutations(range(m)))) if n==m else 'false'
  hist=A(*(E(count(xs,x),count(ys,x)) for x in xs+ys))
  membership=A(*(E(O(*(E(x,y) for y in xs)),O(*(E(x,y) for y in ys))) for x in xs+ys))
  b += [f'(define-fun bij () Bool {bij})',f'(define-fun hist () Bool {hist})',f'(define-fun members () Bool {membership})']
  q=[('bijection_implies_counts',A('bij',N('hist')),'unsat'),('counts_imply_bijection',A('hist',N('bij')),'unsat')]
  if n==m:q.append(('exact_population_witness','bij','sat'))
  if n:q.append(('omitted_expected',A('bij',N(O(*(E(xs[0],y) for y in ys)))),'unsat'))
  if m:q.append(('extra_submitted',A('bij',N(O(*(E(ys[0],x) for x in xs)))),'unsat'))
  if n==m and n>=3:q.append(('mutation_set_equality_ignores_multiplicity',A('members',N('hist')),'sat'))
  for name,formula,expected in q:
   smt='(reset)\n'+'\n'.join(b)+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
   out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0]
   assert actual==expected,(n,m,name,out)
   results.append(dict(expectedSize=n,submittedSize=m,name=name,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='0..4 occurrence slots independently; unrestricted natural element identities; no catalogue range-selector or external serializer proof',results=results),indent=2))
