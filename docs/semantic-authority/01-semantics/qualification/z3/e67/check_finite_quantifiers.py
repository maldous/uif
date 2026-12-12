"""Scoped finite quantifier status and support fold qualification (0..4 predicates)."""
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
def E(a,b):return op('=',a,b)
def N(a):return op('not',a)
def I(c,a,b):return op('ite',c,a,b)
results=[]
for n in range(5):
 b=['(set-logic QF_LIA)']; q=[]
 def dec(x,t):b.append(f'(declare-const {x} {t})');return x
 def df(x,t,e):b.append(f'(define-fun {x} () {t} {e})');return x
 def ass(e):b.append(f'(assert {e})')
 complete=dec('complete','Bool');rangeStatus=dec('rangeStatus','Int')
 ss=[dec(f's{i}','Int') for i in range(n)]
 pp=[dec(f'p{i}','Bool') for i in range(n)]; nn=[dec(f'n{i}','Bool') for i in range(n)]
 for s in [rangeStatus]+ss:ass(A(op('<=',0,s),op('<=',s,5)))
 def reduce(a,b):return I(O(E(a,5),E(b,5)),5,I(O(E(a,3),E(b,3)),3,I(A(E(a,0),E(b,0)),0,2)))
 fs='0';ap='true';an='false';ep='false';en='true'
 for i in reversed(range(n)):
  fs=df(f'fs{i}','Int',reduce(ss[i],fs));ap=df(f'ap{i}','Bool',A(pp[i],ap));an=df(f'an{i}','Bool',O(nn[i],an));ep=df(f'ep{i}','Bool',O(pp[i],ep));en=df(f'en{i}','Bool',A(nn[i],en))
 gate=A(E(rangeStatus,0),complete)
 s=df('status','Int',I(gate,fs,I(E(rangeStatus,5),5,I(E(rangeStatus,3),3,2))))
 ref=df('refStatus','Int',I(gate,I(O(*(E(x,5) for x in ss)),5,I(O(*(E(x,3) for x in ss)),3,I(A(*(E(x,0) for x in ss)),0,2))),I(E(rangeStatus,5),5,I(E(rangeStatus,3),3,2))))
 known=E(s,0)
 q += [('status_equivalence',N(E(s,ref)),'unsat'),('known_exact',N(E(known,A(gate,*(E(x,0) for x in ss)))),'unsat'),('incomplete_unknown',A(E(rangeStatus,0),N(complete),N(E(s,2))),'unsat')]
 for label,fold,direct in [('forall_positive',ap,A(*pp)),('forall_negative',an,O(*nn)),('exists_positive',ep,O(*pp)),('exists_negative',en,A(*nn))]:q.append((label,A(known,N(E(fold,direct))),'unsat'))
 q.append(('known_witness',known,'sat'))
 if n:
  q += [('invalid_dominates',A(gate,E(ss[0],5),N(E(s,5))),'unsat'),('known_zero_support_witness',A(known,*(N(x) for x in pp+nn),N(ep),N(en)),'sat'),('unknown_blocks_known',A(gate,E(ss[0],2),known),'unsat')]
 if n>=2:
  q += [('mutation_partial_exists',A(gate,E(ss[0],0),pp[0],E(ss[1],2),N(known)),'sat'),('mutation_partial_forall',A(gate,E(ss[0],0),N(pp[0]),E(ss[1],2),N(known)),'sat')]
 for name,formula,expected in q:
  smt='(reset)\n'+'\n'.join(b)+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
  out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==expected,(n,name,out)
  results.append(dict(bound=n,name=name,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='0..4 already typed predicates; complete range gate, status and classical/support folds; no catalogue projection or external SMT translation proof',results=results),indent=2))
