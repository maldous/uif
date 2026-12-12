"""Scoped exact tag alignment for nested lists and positional map key/value roles."""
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
for n,m in itertools.product(range(3),repeat=2):
 b=['(set-logic QF_LIA)']
 def dec(x,t):b.append(f'(declare-const {x} {t})');return x
 def df(x,t,e):b.append(f'(define-fun {x} () {t} {e})');return x
 def ass(e):b.append(f'(assert {e})')
 root,inner,leaf=[dec(x,'Int') for x in ['root','inner','leaf']]
 sr=dec('submittedRoot','Int'); sl=dec('submittedLength','Int'); known=dec('known','Bool')
 si=[dec(f'inner{i}','Int') for i in range(n)]; il=[dec(f'length{i}','Int') for i in range(n)]
 ik=[dec(f'known{i}','Bool') for i in range(n)]
 sv=[[dec(f'leaf{i}_{j}','Int') for j in range(m)] for i in range(n)]
 for x in [root,inner,leaf,sr,sl]+si+il+[x for row in sv for x in row]:ass(op('>=',x,0))
 child=[A(E(si[i],inner),E(il[i],op('ite',ik[i],m,0)),op('=>',ik[i],A(*(E(x,leaf) for x in sv[i])))) for i in range(n)]
 exact=df('exact','Bool',A(E(sr,root),E(sl,op('ite',known,n,0)),op('=>',known,A(*child))))
 flat=df('flat','Bool',A(E(sr,root),E(sl,op('ite',known,n,0)),*(op('=>',known,E(si[i],inner)) for i in range(n)),*(op('=>',known,E(il[i],op('ite',ik[i],m,0))) for i in range(n)),*(op('=>',A(known,ik[i]),E(x,leaf)) for i in range(n) for x in sv[i])))
 q=[('equivalence',N(E(exact,flat)),'unsat'),('root_mismatch',A(exact,N(E(sr,root))),'unsat'),('nonknown_payload_children',A(exact,N(known),N(E(sl,0))),'unsat'),('known_witness',A(exact,known,*ik),'sat')]
 if n:q += [('inner_mismatch',A(exact,known,N(E(si[0],inner))),'unsat'),('missing_inner',A(exact,known,N(E(sl,n))),'unsat')]
 if n and m:q += [('leaf_mismatch',A(exact,known,ik[0],N(E(sv[0][0],leaf))),'unsat'),('mutation_ignore_leaf',A(known,E(sr,root),E(sl,n),*ik,*(E(x,inner) for x in si),*(E(x,m) for x in il),N(E(sv[0][0],leaf)),N(exact)),'sat')]
 for name,expr,want in q:
  smt='(reset)\n'+'\n'.join(b)+'\n(assert '+expr+')\n(check-sat)\n'+('(get-model)\n' if want=='sat' else '')
  out=run(ctx,smt.encode()).decode().strip(); actual=out.splitlines()[0]; assert actual==want,(n,m,name,out)
  results.append(dict(outer=n,inner=m,name=name,expected=want,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='0..2 nested list slots; exact ordered occurrence tags and no children on nonknown values; not full catalogue or SMT translator equivalence',results=results),indent=2))
