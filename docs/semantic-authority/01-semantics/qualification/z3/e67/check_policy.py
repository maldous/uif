"""C38/C47 scoped decision denotation; independent finite indexed and maximum-fold presentations.
Inputs are already selected clauses with evaluated applicability, not catalogue decoding or authority.
"""
import ctypes as C, ctypes.util, json
z=C.CDLL(ctypes.util.find_library('z3'))
def api(n,r,a):
    f=getattr(z,n);f.restype=r;f.argtypes=a;return f
P=C.c_void_p;S=C.c_char_p
cfg=api('Z3_mk_config',P,[])();ctx=api('Z3_mk_context',P,[P])(cfg);api('Z3_del_config',None,[P])(cfg)
run=api('Z3_eval_smtlib2_string',S,[P,S]);version=api('Z3_get_full_version',S,[])().decode()
def op(o,*a):return '('+o+' '+' '.join(map(str,a))+')'
def A(*xs):return op('and',*xs) if xs else 'true'
def O(*xs):return op('or',*xs) if xs else 'false'
def eq(a,b):return op('=',a,b)
def ne(a,b):return op('not',eq(a,b))
def ite(c,a,b):return op('ite',c,a,b)
def neg(a):return op('not',a)
# decision: 0 notApplicable, 1 permit, 2 indeterminate, 3 deny
# applicability: 0 false, 1 true, 2 unresolved; effect: Boolean deny
results=[]
for n in range(5):
    b=['(set-logic QF_LIA)'];q=[]
    def dec(x,t):b.append(f'(declare-const {x} {t})');return x
    def df(x,t,e):b.append(f'(define-fun {x} () {t} {e})');return x
    def ass(e):b.append(f'(assert {e})')
    a=[dec(f'a{i}','Int') for i in range(n)]
    d=[dec(f'd{i}','Bool') for i in range(n)]
    p=[dec(f'p{i}','Int') for i in range(n)]
    for x in a:ass(A(op('<=',0,x),op('<=',x,2)))
    yes=[eq(x,1) for x in a];unknown=[eq(x,2) for x in a]
    def combine(ds):return ite(O(*(eq(x,3) for x in ds)),3,ite(O(*(eq(x,2) for x in ds)),2,ite(O(*(eq(x,1) for x in ds)),1,0)))
    def maxfold(ds):
        m=0
        for x in ds:m=ite(op('>',x,m),x,m)
        return m
    ds=[df(f'cl{i}','Int',ite(yes[i],ite(d[i],3,1),ite(unknown[i],2,0))) for i in range(n)]
    default=df('defaultD','Int',combine(ds)); fold=df('foldD','Int',maxfold(ds))
    top=[df(f'top{i}','Bool',A(yes[i],*(op('=>',yes[j],op('<=',p[j],p[i])) for j in range(n)))) for i in range(n)]
    threat=[df(f'threat{i}','Bool',A(unknown[i],*(op('=>',yes[j],op('<=',p[j],p[i])) for j in range(n)))) for i in range(n)]
    idx=df('indexedPriority','Int',ite(O(*threat),2,combine([ite(top[i],ds[i],0) for i in range(n)])))
    # independent max fold tracks absence explicitly, so all-negative priorities work.
    seen='false'; maximum='0'
    for i in range(n):
        m=df(f'max{i}','Int',ite(A(yes[i],O(neg(seen),op('>',p[i],maximum))),p[i],maximum))
        seen=df(f'seen{i}','Bool',O(seen,yes[i]));maximum=m
    threatRef=O(*(A(unknown[i],O(neg(seen),op('>=',p[i],maximum))) for i in range(n)))
    sel=[ite(A(yes[i],eq(p[i],maximum)),ite(d[i],3,1),0) for i in range(n)]
    ref=df('foldPriority','Int',ite(threatRef,2,maxfold(sel)))
    complete=dec('complete','Bool');core=df('coreD','Int',ite(complete,default,2))
    q += [('default_equivalence',ne(default,fold),'unsat'),('priority_equivalence',ne(idx,ref),'unsat'),('incomplete_never_permits',A(neg(complete),eq(core,1)),'unsat'),('core_permit_iff',ne(eq(core,1),A(complete,O(*(eq(x,1) for x in ds)),*(ne(x,2) for x in ds),*(ne(x,3) for x in ds))),'unsat')]
    if n:
        q += [('permit_witness',A(eq(idx,1),eq(default,1)),'sat'),('deny_witness',eq(idx,3),'sat'),('unknown_witness',eq(idx,2),'sat'),('empty_effect_witness',eq(idx,0),'sat')]
    if n>=2:
        fixed=A(yes[0],neg(d[0]),unknown[1],eq(p[0],p[1]),*(eq(a[i],0) for i in range(2,n)))
        q += [('unknown_tie_blocks',A(fixed,ne(idx,2)),'unsat'),('mutation_ignore_unknown_detected',A(fixed,eq(idx,2),eq(combine([ite(top[i],ds[i],0) for i in range(n)]),1)),'sat')]
        fixed=A(yes[0],neg(d[0]),yes[1],d[1],eq(p[0],p[1]),*(eq(a[i],0) for i in range(2,n)))
        q += [('deny_tie_blocks',A(fixed,ne(idx,3)),'unsat'),('mutation_permit_over_deny_detected',A(fixed,eq(idx,3),O(*(A(top[i],neg(d[i])) for i in range(n)))),'sat')]
    for name,expr,expected in q:
        smt='(reset)\n'+'\n'.join(b)+f'\n(assert {expr})\n(check-sat)\n'+('(get-model)\n' if expected=='sat' else '')
        out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0]
        results.append(dict(bound=n,name=name,expected=expected,actual=actual,model=out.split('\n',1)[1] if actual=='sat' else None))
        assert actual==expected,(n,name,actual,out[:1000])
print(json.dumps(dict(z3=version,scope='0..4 clauses; unrestricted integer priorities; no authority, expression AST, or external catalogue decoding correspondence',results=results),indent=2))
