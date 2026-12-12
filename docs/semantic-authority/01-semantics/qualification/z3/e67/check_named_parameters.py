"""Bounded exact named scalar bindings; no catalogue decoder or full domain semantics."""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
 f=getattr(z,n); f.restype=r; f.argtypes=a; return f
P=C.c_void_p; S=C.c_char_p
cfg=api('Z3_mk_config',P,[])(); ctx=api('Z3_mk_context',P,[P])(cfg); api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]); version=api('Z3_get_full_version',S,[])().decode()
def op(o,*a):return '('+o+' '+' '.join(map(str,a))+')'
def A(*a):return op('and',*a) if a else 'true'
def O(*a):return op('or',*a) if a else 'false'
def E(a,b):return op('=',a,b)
def N(a):return op('not',a)
results=[]
for n in range(4):
 for m in range(4):
  b=['(set-logic QF_LIA)']
  def dec(x,t):b.append(f'(declare-const {x} {t})');return x
  def df(x,t,e):b.append(f'(define-fun {x} () {t} {e})');return x
  def ass(x):b.append(f'(assert {x})')
  dn=[dec(f'dn{i}','Int') for i in range(n)]; dr=[dec(f'dr{i}','Int') for i in range(n)]; ds=[dec(f'ds{i}','Bool') for i in range(n)]
  bn=[dec(f'bn{j}','Int') for j in range(m)]; br=[dec(f'br{j}','Int') for j in range(m)]; bs=[dec(f'bs{j}','Bool') for j in range(m)]; ps=[dec(f'ps{j}','Bool') for j in range(m)]
  for x in dn+dr+bn+br:ass(op('>=',x,0))
  def unique(xs):return A(*(N(E(x,y)) for i,x in enumerate(xs) for y in xs[i+1:]))
  un=df('uniqueNames','Bool',A(unique(dn),unique(bn)))
  match=[[df(f'match{i}_{j}','Bool',A(E(dn[i],bn[j]),E(dr[i],br[j]),E(ds[i],bs[j]),E(ds[i],ps[j]))) for j in range(m)] for i in range(n)]
  total=df('complete','Bool',A(un,*(O(*match[i]) for i in range(n)),*(O(*(match[i][j] for i in range(n))) for j in range(m))))
  # With distinct names, counting the matches per declaration and binding is equivalent to mutual inclusion.
  def count(xs):return op('+',*(op('ite',x,1,0) for x in xs)) if len(xs)>1 else (op('ite',xs[0],1,0) if xs else '0')
  ref=df('reference','Bool',A(un,*(E(count(match[i]),1) for i in range(n)),*(E(count([match[i][j] for i in range(n)]),1) for j in range(m))))
  q=[('equivalence',N(E(total,ref)),'unsat'),('cardinality',A(total,'true' if n!=m else 'false'),'unsat'),('duplicates_block',A(total,N(un)),'unsat')]
  if n==m:q.append(('witness',total,'sat'))
  if n and m:
   q += [('domain_mismatch',A(total,E(dn[0],bn[0]),N(E(dr[0],br[0]))),'unsat'),('payload_sort_mismatch',A(total,E(dn[0],bn[0]),N(E(ds[0],ps[0]))),'unsat')]
  if n==m==1:
   q += [('mutation_revision_ignored',A(E(dn[0],bn[0]),E(ds[0],bs[0]),E(ds[0],ps[0]),N(E(dr[0],br[0])),N(total)),'sat'),('mutation_payload_sort_ignored',A(E(dn[0],bn[0]),E(dr[0],br[0]),E(ds[0],bs[0]),N(E(ds[0],ps[0])),N(total)),'sat')]
  for name,formula,expected in q:
   smt='(reset)\n'+'\n'.join(b)+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
   out=run(ctx,smt.encode()).decode().strip(); actual=out.splitlines()[0]; assert actual==expected,(n,m,name,out)
   results.append(dict(declarations=n,bindings=m,name=name,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='0..3 declaration and binding slots independently; exact abstract domain identities and scalar sorts; no payload conformance beyond scalar sort',results=results),indent=2))
