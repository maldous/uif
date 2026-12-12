"""Scoped finite denotation of the prior-state fold. Base eligibility abstracts
lineage and independently interpreted decision facts; this is not full E67.
Three ordered events and three grant identities, with explicit time/view cutoffs.
"""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
 f=getattr(z,n);f.restype=r;f.argtypes=a;return f
P=C.c_void_p;S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
def op(o,*a):return '('+o+' '+' '.join(map(str,a))+')'
def A(*a):return op('and',*a) if a else 'true'
def O(*a):return op('or',*a) if a else 'false'
def N(a):return op('not',a)
def E(a,b):return op('=',a,b)
b=['(set-logic QF_LIA)']; q=[]
def dec(n,t):b.append(f'(declare-const {n} {t})');return n
def df(n,t,e):b.append(f'(define-fun {n} () {t} {e})');return n
def ass(e):b.append(f'(assert {e})')
n=3; g=3
seq=[dec(f'seq{i}','Int') for i in range(n)]; recorded=[dec(f'recorded{i}','Int') for i in range(n)]
effect=[dec(f'effect{i}','Int') for i in range(n)]; decision=[dec(f'decision{i}','Int') for i in range(n)]
target=[dec(f'target{i}','Int') for i in range(n)]
basis=[dec(f'basis{i}','Bool') for i in range(n)]
path=[[dec(f'path{i}_{k}','Bool') for k in range(g)] for i in range(n)]
for i in range(n):
 ass(A(op('>=',seq[i],0),op('>=',target[i],0),op('<',target[i],g),op('<=',decision[i],recorded[i]),O(*path[i])))
 if i:ass(A(op('<',seq[i-1],seq[i]),op('<=',recorded[i-1],recorded[i])))
water=dec('watermark','Int');known=dec('knownAt','Int');valid=dec('validAt','Int');ass(op('>=',water,0))
vis=[df(f'visible{i}','Bool',A(op('<=',seq[i],water),op('<=',recorded[i],known))) for i in range(n)]
acc=[]
for i in range(n):
 bad=O(*(A(acc[j],op('<=',effect[j],decision[i]),O(*(A(E(target[j],k),path[i][k]) for k in range(g)))) for j in range(i)))
 acc.append(df(f'accept{i}','Bool',A(vis[i],basis[i],N(bad))))
# Independent prefix equations represented as a mask of accepted records.
ref=[]
for i in range(n):
 alive=[N(O(*(A(ref[j],E(target[j],k),op('<=',effect[j],decision[i])) for j in range(i)))) for k in range(g)]
 ref.append(df(f'ref{i}','Bool',A(vis[i],basis[i],*(op('=>',path[i][k],alive[k]) for k in range(g)))))
withdrawn=[df(f'withdrawn{k}','Bool',O(*(A(acc[i],E(target[i],k),op('<=',effect[i],valid)) for i in range(n)))) for k in range(g)]
# finite witness where all base facts exist and no earlier effective withdrawal hits the path
q += [('positive_joint_witness',A(*acc),'sat')]
for i in range(n):
 q += [(f'representation_{i}',N(E(acc[i],ref[i])),'unsat'),(f'invisible_{i}',A(acc[i],N(vis[i])),'unsat'),(f'unsupported_{i}',A(acc[i],N(basis[i])),'unsat')]
 for j in range(i):
  hits=O(*(A(E(target[j],k),path[i][k]) for k in range(g)))
  q += [(f'prior_ancestor_effect_{j}_{i}',A(acc[j],acc[i],hits,op('<=',effect[j],decision[i])),'unsat')]
self_path=O(*(A(E(target[0],k),path[0][k]) for k in range(g)))
q += [('self_effect_positive',A(acc[0],self_path,op('<=',effect[0],valid),O(*(A(E(target[0],k),withdrawn[k]) for k in range(g)))),'sat'),('self_post_effect_circular',A(vis[0],basis[0],self_path,op('<=',effect[0],decision[0]),E(acc[0],A(vis[0],basis[0],N(acc[0])))),'unsat'),('later_effect_not_backdated_into_qualification',A(acc[0],acc[1],O(*(A(E(target[1],k),path[0][k]) for k in range(g))),op('<=',effect[1],decision[0])),'sat'),('mutation_ignore_prior_withdrawal',A(acc[0],vis[1],basis[1],N(acc[1]),op('<=',effect[0],decision[1]),O(*(A(E(target[0],k),path[1][k]) for k in range(g)))),'sat')]
results=[]
for name,formula,expected in q:
 smt='(reset)\n'+'\n'.join(b)+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
 out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0]
 assert actual==expected,(name,actual,out)
 results.append(dict(name=name,actual=actual,expected=expected,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='three strictly ordered same-journal events; three abstract grant identities; independently supplied base eligibility and lineage paths; no full catalogue translation claim',results=results),indent=2))
