"""Scoped nested list/integer domain; abstract exact domain revisions, no catalogue decoder.
Compare recursively evaluated bounds with independently flattened leaf obligations.
"""
import ctypes as C, ctypes.util, json, itertools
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
# Exactly shaped lists of lists. Unknown root and child nodes carry no active payload.
for n,m in itertools.product(range(4),repeat=2):
 b=['(set-logic QF_LIA)']; q=[]
 def dec(x,t): b.append(f'(declare-const {x} {t})'); return x
 def df(x,t,e): b.append(f'(define-fun {x} () {t} {e})'); return x
 lo=dec('lo','Int');hi=dec('hi','Int'); root=dec('rootKnown','Bool');rootOK=dec('rootPredicate','Bool')
 inner=[dec(f'inner{i}','Bool') for i in range(n)]; ip=[dec(f'innerPredicate{i}','Bool') for i in range(n)]
 leaf=[[dec(f'leaf{i}_{j}','Bool') for j in range(m)] for i in range(n)]
 val=[[dec(f'value{i}_{j}','Int') for j in range(m)] for i in range(n)]
 bounds=[[A(op('<=',lo,val[i][j]),op('<=',val[i][j],hi)) for j in range(m)] for i in range(n)]
 rec=[df(f'fits{i}','Bool',op('=>',inner[i],A(ip[i],*(op('=>',leaf[i][j],bounds[i][j]) for j in range(m))))) for i in range(n)]
 fits=df('fits','Bool',op('=>',root,A(rootOK,*rec)))
 ref=df('reference','Bool',A(op('=>',root,rootOK),*(op('=>',A(root,inner[i]),ip[i]) for i in range(n)),*(op('=>',A(root,inner[i],leaf[i][j]),bounds[i][j]) for i in range(n) for j in range(m))))
 est=df('establishes','Bool',A(root,fits))
 q += [('recursive_flat_equivalence',N(E(fits,ref)),'unsat'),('nonknown_no_establishment',A(N(root),est),'unsat'),('root_predicate_required',A(est,N(rootOK)),'unsat'),('nonvacuous_known_witness',A(est,op('<=',lo,hi),*inner,*[x for row in leaf for x in row]),'sat')]
 if n:
  q += [('nested_predicate_required',A(est,inner[0],N(ip[0])),'unsat')]
 if n and m:
  q += [('nested_out_of_bounds_rejected',A(est,inner[0],leaf[0][0],N(bounds[0][0])),'unsat'),('inconsistent_bounds_rejected',A(est,inner[0],leaf[0][0],op('<',hi,lo)),'unsat'),('mutation_omit_leaf_predicate',A(root,rootOK,*inner,*ip,leaf[0][0],N(bounds[0][0]),N(fits)),'sat')]
 for name,formula,expected in q:
  smt='(reset)\n'+'\n'.join(b)+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
  out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==expected,(n,m,name,out)
  results.append(dict(outer=n,inner=m,name=name,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='nested lists with 0..3 outer and 0..3 inner slots; integer bounds, knownness and abstract parent predicates; no complete domain catalogue or external serializer proof',results=results),indent=2))
