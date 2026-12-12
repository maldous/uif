"""Scoped named lookup / positional lowering for finite scalar environments.
No external catalogue decoder or general SMT serializer proof is asserted.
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
def E(a,b):return op('=',a,b)
def N(a):return op('not',a)
def I(c,a,b):return op('ite',c,a,b)
results=[]
for n in range(5):
    b=['(set-logic QF_LIA)']
    def dec(x,t):b.append(f'(declare-const {x} {t})');return x
    def df(x,t,e):b.append(f'(define-fun {x} () {t} {e})');return x
    def ass(e):b.append(f'(assert {e})')
    name=dec('name','Int');names=[dec(f'name{i}','Int') for i in range(n)]
    statuses=[dec(f'status{i}','Int') for i in range(n)];payload=[dec(f'value{i}','Int') for i in range(n)]
    for x in [name]+names:ass(op('>=',x,0))
    for s in statuses:ass(A(op('>=',s,0),op('<=',s,5)))
    match=[E(x,name) for x in names];pos=str(n);rs='5';rv='0';revs='5';revv='0'
    for i in reversed(range(n)):
        pos=I(match[i],i,pos);rs=I(match[i],statuses[i],rs);rv=I(match[i],I(E(statuses[i],0),payload[i],0),rv)
    for i in range(n):
        revs=I(match[i],statuses[i],revs);revv=I(match[i],I(E(statuses[i],0),payload[i],0),revv)
    pos=df('position','Int',pos);rs=df('referenceStatus','Int',rs);rv=df('referenceValue','Int',rv)
    ls='5';lv='0'
    for i in reversed(range(n)):
        ls=I(E(pos,i),statuses[i],ls);lv=I(E(pos,i),I(E(statuses[i],0),payload[i],0),lv)
    ls=df('loweredStatus','Int',ls);lv=df('loweredValue','Int',lv)
    unique=A(*(N(E(x,y)) for i,x in enumerate(names) for y in names[i+1:]))
    q=[('position_bounds',N(A(op('>=',pos,0),op('<=',pos,n))),'unsat'),('membership_equivalence',N(E(op('<',pos,n),O(*match))),'unsat'),('status_equivalence',N(E(ls,rs)),'unsat'),('value_equivalence',N(E(lv,rv)),'unsat'),('absent_invalid',A(N(O(*match)),N(E(ls,5))),'unsat'),('unique_reverse_invariance',A(unique,O(N(E(rs,revs)),N(E(rv,revv)))),'unsat'),('missing_witness',A(N(O(*match)),E(pos,n),E(ls,5)),'sat')]
    if n:
        q += [('known_witness',A(unique,match[0],E(statuses[0],0),E(ls,0),E(lv,payload[0])),'sat'),('nonknown_witness',A(unique,match[0],E(statuses[0],2),E(ls,2)),'sat')]
    if n>=2:
        q += [('duplicate_order_counterexample',A(match[0],match[1],E(statuses[0],0),E(statuses[1],0),N(E(payload[0],payload[1])),N(E(rv,revv))),'sat')]
    for nameq,formula,expected in q:
        smt='(reset)\n'+'\n'.join(b)+'\n(assert '+formula+')\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
        out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==expected,(n,nameq,out)
        results.append(dict(bound=n,name=nameq,expected=expected,actual=actual,smt=smt,model=out.split('\n',1)[1] if actual=='sat' else None))
print(json.dumps(dict(z3=version,scope='0..4 named scalar entries, abstract natural names, six statuses, mathematical integer payload; no catalogue decoding or full AST translation',results=results),indent=2))
