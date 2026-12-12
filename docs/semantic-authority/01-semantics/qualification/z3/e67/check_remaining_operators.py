"""Scoped bounded reference, capability-membership and proposition models.
The records and interpreted values are inputs; this is not a catalogue decoder,
full Lean correspondence, or access-control implementation.
"""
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
def I(c,a,b):return op('ite',c,a,b)
def count(xs):return op('+',*(I(x,1,0) for x in xs)) if len(xs)>1 else (I(xs[0],1,0) if xs else '0')
results=[]
class Model:
    def __init__(self):self.b=['(set-logic QF_LIA)'];self.q=[]
    def dec(self,n,t='Int'):
        self.b.append(f'(declare-const {n} {t})');return n
    def df(self,n,t,e):self.b.append(f'(define-fun {n} () {t} {e})');return n
    def ass(self,e):self.b.append(f'(assert {e})')
    def add(self,n,e,w='unsat'):self.q.append((n,e,w))
    def execute(self,family,bound):
        for name,e,w in self.q:
            smt='(reset)\n'+'\n'.join(self.b)+'\n(assert '+e+')\n(check-sat)\n'+('(get-model)\n' if w=='sat' else '')
            out=run(ctx,smt.encode()).decode().strip();actual=out.splitlines()[0];assert actual==w,(family,bound,name,out)
            results.append(dict(family=family,bound=bound,name=name,expected=w,actual=actual,smt=smt,model=out.split('\n',1)[1] if w=='sat' else None))
for n in range(4):
    m=Model(); fields=['ns','kind','logical','base','part','journal']; request={f:m.dec('q_'+f) for f in fields}
    wm=m.dec('watermark'); known=m.dec('knownAt'); valid=m.dec('validAt'); requestedRevision=m.dec('requestedRevision')
    m.ass(op('>=',wm,0)); m.ass(op('>=',requestedRevision,0))
    records=[]; selected=[]; exact=[]; included=[]; complete=m.dec('complete','Bool')
    for i in range(n):
        r={f:m.dec(f'{f}{i}') for f in fields+['revision','seq','recorded','start','finish']}; records.append(r)
        for k in fields+['revision','seq']:m.ass(op('>=',r[k],0))
        included.append(m.dec(f'included{i}','Bool'))
        selected.append(m.df(f'sel{i}','Bool',A(included[-1],*(E(r[f],request[f]) for f in fields),op('<=',r['seq'],wm),op('<=',r['recorded'],known),op('<=',r['start'],valid),op('<',valid,r['finish']))))
        exact.append(m.df(f'exact{i}','Bool',A(included[-1],*(E(r[f],request[f]) for f in ['ns','kind','logical']),E(r['revision'],requestedRevision))))
    # The bounded model's independent population is all slots. The candidate submits a subset.
    m.ass(E(complete,A(*included)))
    logical=m.df('logicalKnown','Bool',A(complete,E(count(selected),1)))
    pairwise=A(*(N(A(x,y)) for i,x in enumerate(selected) for y in selected[i+1:]))
    m.add('singleton_equivalence',N(E(logical,A(complete,O(*selected),pairwise))))
    m.add('incomplete_blocks',A(logical,N(complete)))
    exactKnown=m.df('exactKnown','Bool',E(count(exact),1))
    if n:
        r=records[0];m.add('exact_history_witness',A(exactKnown,exact[0],op('<',r['finish'],valid)), 'sat')
        m.add('positive_logical_witness',A(logical,selected[0]),'sat')
        m.add('partition_mismatch',A(logical,selected[0],N(E(r['part'],request['part']))))
        m.add('watermark_exclusion',A(logical,selected[0],op('>',r['seq'],wm)))
        m.add('knowledge_exclusion',A(logical,selected[0],op('>',r['recorded'],known)))
        m.add('half_open_boundary',A(logical,selected[0],E(valid,r['finish'])))
    if n>=2:
        m.add('ambiguity_blocks',A(logical,selected[0],selected[1]))
        m.add('mutation_latest_wins',A(complete,selected[0],selected[1],N(logical)),'sat')
    m.execute('reference',n)
    m=Model(); complete=m.dec('complete','Bool'); st=[m.dec(f's{i}') for i in range(n)]; val=[m.dec(f'v{i}','Bool') for i in range(n)]; rel=[m.dec(f'relevant{i}','Bool') for i in range(n)]
    for s in st:m.ass(A(op('>=',s,0),op('<=',s,5)))
    pos=[A(r,E(s,0),v) for r,s,v in zip(rel,st,val)]; false=[A(r,E(s,0),N(v)) for r,s,v in zip(rel,st,val)]
    unresolved=[A(r,N(E(s,0))) for r,s in zip(rel,st)]
    # 0 unknown, 1 known false, 2 known true. Membership is not permission.
    d=m.df('decision','Int',I(complete,I(O(*pos),2,I(A(*(op('=>',r,f) for r,f in zip(rel,false))),1,0)),0))
    ref=m.df('reference','Int',I(complete,I(op('>',count(pos),0),2,I(E(count(unresolved),0),1,0)),0))
    m.add('membership_equivalence',N(E(d,ref)));m.add('absence_requires_complete',A(E(d,1),N(complete)));m.add('positive_requires_witness',A(E(d,2),N(O(*pos))))
    m.add('negative_witness',E(d,1),'sat')
    if n:
        m.add('positive_witness',E(d,2),'sat');m.add('unknown_not_absence',A(complete,unresolved[0],N(O(*pos)),N(E(d,0))))
        m.add('mutation_unknown_as_false',A(complete,unresolved[0],N(O(*pos)),E(d,0)),'sat')
    m.execute('capability',n)
    # Independent argument and qualifier slots of equal cardinality; qualifier bindings unordered.
    m=Model(); domains=[m.dec(f'd{i}') for i in range(n)]; actual=[m.dec(f'a{i}') for i in range(n)]; known=[m.dec(f'k{i}','Bool') for i in range(n)]
    spec=[m.dec(f'q{i}') for i in range(n)]; bind=[m.dec(f'b{i}') for i in range(n)]; sd=[m.dec(f'sd{i}') for i in range(n)]; bd=[m.dec(f'bd{i}') for i in range(n)]; bk=[m.dec(f'bk{i}','Bool') for i in range(n)]
    for x in domains+actual+spec+bind+sd+bd:m.ass(op('>=',x,0))
    def unique(xs):return A(*(N(E(x,y)) for i,x in enumerate(xs) for y in xs[i+1:]))
    matches=[[A(E(spec[i],bind[j]),E(sd[i],bd[j]),bk[j]) for j in range(n)] for i in range(n)]
    uniq=A(unique(spec),unique(bind));args=A(*(A(E(x,y),k) for x,y,k in zip(domains,actual,known)))
    full=m.df('valid','Bool',A(args,uniq,*(O(*row) for row in matches),*(O(*(matches[i][j] for i in range(n))) for j in range(n))))
    ref=m.df('reference','Bool',A(args,uniq,*(E(count(row),1) for row in matches),*(E(count([matches[i][j] for i in range(n)]),1) for j in range(n))))
    m.add('qualifier_membership_count_equivalence',N(E(full,ref)));m.add('positive_witness',full,'sat')
    if n:
        m.add('wrong_argument_domain',A(full,N(E(domains[0],actual[0]))));m.add('nonknown_argument',A(full,N(known[0])));m.add('nonknown_qualifier',A(full,N(bk[0])));m.add('mutation_erase_argument_domain',A(N(E(domains[0],actual[0])),*known,N(full)),'sat')
    if n>=2:m.add('duplicate_qualifier_blocks',A(full,E(bind[0],bind[1])))
    m.execute('proposition',n)
print(json.dumps(dict(z3=version,scope='0..3 slots; independent population subset, abstract exact identity, status and already interpreted typed payload facts; no full catalogue or SMT serializer equivalence',results=results),indent=2))
