"""Provisional finite outcome-coverage semantics; not catalogue translation.
Bounds: 0..3 required outcomes and 0..3 submitted outcome rows, independently.
Support for a complete selected combination is an input, not inferred from links.
"""
import ctypes as C, ctypes.util, json, itertools
z=C.CDLL(ctypes.util.find_library('z3'))
def api(name,restype,args):
 f=getattr(z,name);f.restype=restype;f.argtypes=args;return f
P=C.c_void_p;S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
def op(o,*a):return '('+o+' '+' '.join(map(str,a))+')'
def A(*a):return op('and',*a) if a else 'true'
def O(*a):return op('or',*a) if a else 'false'
def E(a,b):return op('=',a,b)
def N(a):return op('not',a)
def I(c,a,b):return op('ite',c,a,b)
def count(xs):return op('+',*(I(x,1,0) for x in xs)) if len(xs)>1 else (I(xs[0],1,0) if xs else '0')
def unique(xs):return A(*(N(E(x,y)) for i,x in enumerate(xs) for y in xs[i+1:]))
results=[]
for n,m in itertools.product(range(4),repeat=2):
 b=['(set-logic QF_LIA)'];q=[]
 def dec(x,t):b.append(f'(declare-const {x} {t})');return x
 def df(x,t,e):b.append(f'(define-fun {x} () {t} {e})');return x
 def ass(e):b.append(f'(assert {e})')
 exp=[dec(f'e{i}','Int') for i in range(n)];sub=[dec(f's{j}','Int') for j in range(m)]
 for x in exp+sub:ass(op('>=',x,0))
 p=[dec(f'p{j}','Bool') for j in range(m)];neg=[dec(f'n{j}','Bool') for j in range(m)]
 match=[[E(x,y) for y in sub] for x in exp]
 closed=df('closed','Bool',A(unique(exp),unique(sub),*(O(*row) for row in match),*(O(*(match[i][j] for i in range(n))) for j in range(m))))
 # Independent closure: occurrence bijections, not mutual inclusion alone.
 bij=O(*(A(*(E(exp[i],sub[j]) for i,j in enumerate(perm))) for perm in itertools.permutations(range(m)))) if n==m else 'false'
 refClosed=df('refClosed','Bool',A(unique(exp),bij))
 positive=[A(x,N(y)) for x,y in zip(p,neg)];negative=[A(N(x),y) for x,y in zip(p,neg)]
 conflict=[A(x,y) for x,y in zip(p,neg)];unknown=[A(N(x),N(y)) for x,y in zip(p,neg)]
 available=dec('availableCount','Int');chosen=dec('selectedCount','Int')
 ass(A(op('>=',available,0),op('>=',chosen,0),op('<=',chosen,available)))
 allSelected=df('allSelected','Bool',A(op('>',available,0),E(chosen,available)))
 # 0 incomplete, 1 notApplicable, 2 conflict, 3 unknown, 4 full, 5 zero, 6 partial
 outcome=df('coverage','Int',I(N(closed),0,I('true' if n==0 else 'false',1,I(O(*conflict),2,I(O(*unknown),3,I(A(*positive),4,I(A(*negative),5,6)))))))
 ref=df('reference','Int',I(N(refClosed),0,I('true' if n==0 else 'false',1,I(op('>',count(conflict),0),2,I(op('>',count(unknown),0),3,I(E(count(positive),n),4,I(E(count(negative),n),5,6)))))))
 q += [('closure_equivalence',N(E(closed,refClosed)),'unsat'),('coverage_equivalence',N(E(outcome,ref)),'unsat'),('incomplete_not_full',A(N(closed),E(outcome,4)),'unsat'),('duplicate_never_closed',A(closed,N(unique(sub))),'unsat'),('full_no_negative_residual',A(E(outcome,4),O(*negative)),'unsat'),('full_no_unknown_or_conflict',A(E(outcome,4),O(*(unknown+conflict))),'unsat')]
 if n==0:q += [('empty_never_full',E(outcome,4),'unsat')]
 if n:q += [('omission_blocks',A(closed,N(O(*match[0]))),'unsat')]
 if m:q += [('extra_blocks',A(closed,N(O(*(match[i][0] for i in range(n))))),'unsat')]
 if n==m:
  q += [('joint_closed_witness',closed,'sat')]
  if n==0:q += [('empty_witness',E(outcome,1),'sat')]
  else:
   q += [(label,E(outcome,code),'sat') for label,code in [('full_witness',4),('zero_witness',5),('unknown_witness',3),('conflict_witness',2)]]
   q += [('mutation_unknown_as_zero',A(closed,*unknown,E(outcome,3)),'sat'),('mutation_all_candidates_selected_implies_full',A(closed,allSelected,*negative,E(outcome,5)),'sat')]
   if n>=2:q += [('partial_witness',E(outcome,6),'sat'),('mutation_promote_partial',A(closed,positive[0],negative[1],E(outcome,6)),'sat')]
 for name,formula,want in q:
  smt='(reset)\n'+'\n'.join(b)+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if want=='sat' else '')
  out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0]
  assert actual==want,(n,m,name,out)
  results.append(dict(required=n,submitted=m,name=name,expected=want,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='Finite independently supplied outcome populations and combination-level support; no catalogue/Lean serializer proof, candidate selection or evidence derivation. The all-selected countermodel uses an independent nonempty candidate-count and selected-count equality; no capability-to-outcome warrant is asserted.',results=results),indent=2))
