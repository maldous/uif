"""Run with Python 3 and z3-solver. Optional argv[1] verifies the source anchors."""
import hashlib
import json
import sys
import z3 as z

BLOB = '5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0'
anchors = {
    'RoleDefinition': 'participantType referenceContract',
    'ReferenceContract': 'target mode scope validity',
    'Instance': 'type', 'Principal': 'kind',
    'RoleBinding': 'owner role participant position',
    'TypeDefinition': 'parents abstract kind invariants',
    'Envelope': 'namespace kind logicalId revisionId journal recordedAt recordedSequence',
    'Authority': 'issuer principal actions scope delegable valid issuanceAuthority',
    'Revocation': 'target effectiveAt authority',
}
if len(sys.argv) > 1:
    raw = open(sys.argv[1], 'rb').read()
    if hashlib.sha1(b'blob %d\0' % len(raw) + raw).hexdigest() != BLOB:
        raise ValueError('Expected exact proposed RC4.2 blob')
    catalogue = json.loads(raw)
    present = {(f['record'], f['field']) for f in catalogue['fields']}
    for record, fields in anchors.items():
        for name in fields.split():
            if (record, name) not in present:
                raise ValueError((record, name))
    if not set('C06 C20 C21 C34 C38 C44 C51'.split()) <= {c['id'] for c in catalogue['contracts']}:
        raise ValueError('missing contracts')

checks = []
def query(key, expected, expr, observed=None):
    s = z.Solver()
    s.set(timeout=15000, random_seed=0)
    s.add(expr)
    actual = s.check()
    if actual != expected:
        raise RuntimeError((key, str(expected), str(actual), s.reason_unknown()))
    item = dict(id=key, expected=str(expected), actual=str(actual),
                formula_sha256=hashlib.sha256(s.sexpr().encode()).hexdigest())
    if observed:
        item['witness'] = {str(x): str(s.model().eval(x, model_completion=True)) for x in observed}
    if key in [v['id'] for v in checks]:
        raise ValueError('duplicate check')
    checks.append(item)

def prove(key, claim):
    query(key, z.unsat, z.Not(claim))

def witness(key, expr, *observed):
    query(key, z.sat, expr, observed)

I, B = z.IntSort(), z.BoolSort()
A, O, N, Imp, E, U = z.And, z.Or, z.Not, z.Implies, z.Exists, z.ForAll
# Exact subject and revision decomposition. Each coordinate is an injective code,
# compared only in its own sort. This model admits all integer codes per slot.
K = z.Datatype('Exact')
names = 'namespace kind logicalId revisionId'.split()
K.declare('exact', *((n, I) for n in names))
K = K.create()
x,y = z.Consts('x y', K)
coords = [getattr(K,n) for n in names]
eq = [f(x)==f(y) for f in coords]
prove('C34.reconstruct', K.exact(*(f(x) for f in coords)) == x)
prove('C34.equality', (x==y) == A(*eq))
for i, name in enumerate(names):
    witness('C34.drop.'+name, A(x!=y, *[p for j,p in enumerate(eq) if i!=j]), x,y)

# A binding occurrence key k determines participant p. Context c indexes the
# complete owner, role and optional position. No assumption that k determines c.
R = z.Function('binding', K, I, K, B)
L = z.Function('contexts', K, I, B)
P = z.Function('participants', K, K, B)
k,p,q = z.Consts('k p q',K)
c,d = z.Ints('c d')
fd = U([k,c,d,p,q], Imp(A(R(k,c,p),R(k,d,q)),p==q))
join = A(E([q],R(k,c,q)),E([d],R(k,d,p)))
prove('C06.projection.complete', Imp(R(k,c,p),join))
prove('C06.join.sound', Imp(A(fd,join),R(k,c,p)))
total = U([k], E([c],L(k,c)) == E([p],P(k,p)))
functional = U([k,p,q],Imp(A(P(k,p),P(k,q)),p==q))
prove('C06.reproject.context', Imp(total,E([p],A(L(k,c),P(k,p)))==L(k,c)))
prove('C06.reproject.participant', Imp(total,E([c],A(L(k,c),P(k,p)))==P(k,p)))
prove('C06.join.fd', Imp(A(functional,L(k,c),P(k,p),L(k,d),P(k,q)),p==q))
witness('C06.nonempty', A(fd,R(k,c,p),R(x,d,q),k!=x,p!=q,c!=d),k,x,c,d,p,q)
witness('C06.without.fd', A(R(k,c,q),R(k,d,p),N(R(k,c,p))),k,c,d,p,q)
witness('C06.orphan', A(L(k,c),N(E([p],P(k,p)))),k,c)

# Given separately certified subtype closure le, conformance at a supertype
# checks all its inherited requirements on the same subject. Conformance at
# the concrete type plus the two structural inclusions suffices.
le = z.Function('subtype', I,I,B)
meets = z.Function('satisfiesLocalConstraints', K,I,B)
alpha,beta,gamma,delta = z.Ints('actual roleType targetType ancestor')
refl = U([alpha],le(alpha,alpha))
trans = U([alpha,beta,gamma],Imp(A(le(alpha,beta),le(beta,gamma)),le(alpha,gamma)))
antisymm = U([alpha,beta],Imp(A(le(alpha,beta),le(beta,alpha)),alpha==beta))
po = A(refl,trans,antisymm)
def conforms(subject,ty):
    return U([delta],Imp(le(ty,delta),meets(subject,delta)))
participates = A(x==y,conforms(x,alpha),le(alpha,beta),le(alpha,gamma))
prove('C21.inherited.unbounded', Imp(A(po,participates),A(
      conforms(y,beta),conforms(y,gamma),meets(y,alpha),meets(y,beta),meets(y,gamma))))
# Explicit interpretations avoid open-ended quantified model synthesis.
i0,i1 = z.Var(0,I),z.Var(1,I)
chain = i0<=i1
one_edge = O(i0==i1, i1==i0+1)
witness('C21.inherited.nonempty', z.substitute_funs(
     A(po,participates,z.Distinct(alpha,beta,gamma),N(meets(x,delta))),
     (le,chain),(meets,i1>=0)),alpha,beta,gamma,delta,x)
witness('C21.no.transitivity',z.substitute_funs(
     A(refl,antisymm,participates,le(beta,delta),N(meets(y,delta)),alpha==0),
     (le,one_edge),(meets,i1<=1)),alpha,beta,gamma,delta)
# Three nodes (0,1,2) in topological order. Concrete entity 0, entity 1,
# abstract interface 2. Direct and inherited constraints qualified
# independently. Restrict to actual type 0, role type 2, reference target 1.
a,b,h,valid0,valid1,valid2 = z.Bools('parent01 parent12 parent02 valid0 valid1 valid2')
ok0 = A(valid0,Imp(a,valid1),Imp(O(h,A(a,b)),valid2))
role = O(h,A(a,b))
ref = a
admit = A(x==y,ok0,role,ref)
prove('C06.C21.path', admit == A(*eq,valid0,valid1,valid2,a,O(h,b)))
witness('C21.inherited',A(admit,N(h)),a,b,h,x,y)
witness('C21.invariant.loss',A(x==y,role,ref,valid0,valid2,N(admit)),a,b,h,valid1)
witness('C20.target.loss',A(x==y,role,ok0,N(admit)),a,b,h)
label = z.Int('principalKind')
belongs = z.Function('independentlyQualifiedMembership',I,B)
# Two alternative membership interpretations at identical representation label.
m1,m2 = z.Bools('firstMembership secondMembership')
for pos,obs in [(True,m1),(False,m2)]:
    witness('C21.label.'+str(pos),A(label==1,obs==belongs(label),obs==pos),label,obs)

# Policy/authority exercise at a fixed frame. Root/child validity intersection,
# one competent revocation of root, single journal. Exact bindings, competent
# issuance and complete policy are external premises of this profile.
lo,hi,start,end,t,r,seq,eff,cut,w = z.Ints('lo hi start end validAt recorded seq effective knownAt watermark')
g,child,permit,proof = z.Bools('rootQualified delegationQualified policyPermit evidence')
bounds = A(lo<hi,start<end,seq>=0,w>=0)
live = A(lo<=t,t<hi,start<=t,t<end)
revoked = A(r<=cut,seq<=w,eff<=t)
grant = A(g,child,permit,live,N(revoked))
combined = A(g,child,permit,z.If(lo<start,start,lo)<=t,
             t<z.If(hi<end,hi,end),O(r>cut,seq>w,t<eff))
prove('C38.C44.intersection', grant == combined)
cut2,w2,t2 = z.Ints('laterKnownAt laterWatermark laterValidAt')
prove('C38.revocation.monotone', Imp(A(revoked,cut<=cut2,w<=w2,t<=t2),
     N(z.substitute(grant,(cut,cut2),(w,w2),(t,t2)))))
witness('C38.revocation.nonempty', A(bounds,revoked,live,permit,g,child,
    cut<cut2,w<w2,t<t2,t2<hi,t2<end),cut,cut2,w,w2,t,t2)
prove('C38.endExcluded',Imp(t==end,N(grant)))
witness('C44.sameInstant.late',A(bounds,grant,r==cut,eff<=t,seq==w+1,
    N(z.substitute(grant,(w,w+1)))),t,r,eff,cut,seq,w)
witness('C38.ancestor.loss',A(bounds,live,g,child,permit,N(grant)),t,r,eff,cut,seq,w)
witness('evidence.without.authority',A(bounds,proof,N(g),live,permit,N(grant)),proof,g)
witness('authority.without.evidence',A(bounds,grant,N(proof)),proof,g)
selected = A(fd,R(k,c,x),admit,bounds,grant,proof,N(h))
witness('joint.selected',selected,k,c,x,y,a,b,h,lo,hi,start,end,t,r,eff,cut,seq,w)
# Independent review. Reproduce overly weak projection conditions before
# requiring two distinct binding keys and participants with both constraints.
witness('joint.singleton',A(selected,U([q,d,p], Imp(R(q,d,p),A(q==k,d==c,p==x)))),k,c,x)
witness('joint.noLocal',A(selected,U([delta],N(meets(x,delta)))),x)
witness('C06.context.collision',A(fd,R(k,c,p),R(k,d,p),c!=d),k,c,d,p)
witness('C06.reproject.collision',A(total,functional,L(k,c),L(k,d),P(k,p),c!=d),k,c,d,p)
fd_context = U([k,c,d,p,q],Imp(A(R(k,c,p),R(k,d,q)),c==d))
fd_left = U([k,c,d],Imp(A(L(k,c),L(k,d)),c==d))
prove('C06.join.fullKey',Imp(A(functional,fd_left,L(k,c),P(k,p),L(k,d),P(k,q)),A(c==d,p==q)))
prove('C06.context.key',Imp(A(fd_context,E([p],R(k,c,p)),E([q],R(k,d,q))),c==d))
second_key,second_actor = z.Consts('secondKey secondActor',K)
# Explicit common order and predicate witnesses interpret both actors, using
# chain 0 <= 1 <= 2 and acceptance exactly on nonnegative node codes.
two = A(selected,fd_context,R(second_key,d,second_actor),k!=second_key,
        c!=d,K.logicalId(x)!=K.logicalId(second_actor),po,
        participates,alpha==0,beta==2,gamma==1,
        conforms(second_actor,alpha),valid0==meets(x,0),
        valid1==meets(x,1),valid2==meets(x,2))
witness('joint.twoBindings',z.substitute_funs(two,(le,chain),(meets,i1>=0)),
        k,second_key,c,d,x,second_actor,alpha,beta,gamma,lo,hi,start,end,t,r,eff,cut,seq,w)
# Boolean support is an independently supplied pair, absent positive support
# alone cannot decide whether negative support exists.
yes,no,other = z.Bools('yes no otherNegative')
witness('open.closed.collision',A(N(yes),no!=other),yes,no,other)
# Fixed public slot returns explicit withheld sentinel. Two authorised states
# agree on visible values but may differ on hidden metadata.
visible = z.Bool('visible')
u,v,n,m = z.Ints('value1 value2 count1 count2')
agree = Imp(visible,u==v)
def output(value): return z.If(visible,value,-1) # visibility tag also observable and fixed
prove('C51.slot',Imp(agree,output(u)==output(v)))
witness('C51.metadata.loss',A(agree,N(visible),n>=0,m>=0,n!=m,u!=v),visible,u,v,n,m)
# Evidence for a fulfilled obligation is not identical to actual fulfilment.
duty,done = z.Bools('duty fulfilled')
witness('obligation.unsatisfied',A(duty,N(done),proof),duty,done,proof)
witness('obligation.satisfied',A(duty,done,proof),duty,done,proof)
# Pointwise minimality for one fixed Boolean query only. If old observations
# coincide, any deterministic old-observation decoder agrees on both states.
decode = z.Function('oldDecoder',I,B)
prove('factor.constantOnFibres', Imp(A(u==v,decode(u)==no,decode(v)==other),no==other))
prove('factor.oneBit', (z.If(no,1,0)==z.If(other,1,0)) == (no==other))
# Mutually dependent declarations without cycles in the proper subtype graph.
# Test only a pair of exact cross-references. No admission authority inferred.
first,second = z.Bools('firstInBatch secondInBatch')
closed = A(Imp(first,second),Imp(second,first))
prove('C20.atomic.noPartial',Imp(closed,first==second))
witness('C20.atomic.pair',A(closed,first,second),first,second)
# Separately satisfiable theories may conflict under shared identity.
witness('alignment.local.left',x==y,x,y)
witness('alignment.local.right',K.namespace(x)!=K.namespace(y),x,y)
query('alignment.inconsistent',z.unsat,A(x==y,K.namespace(x)!=K.namespace(y)))
print(json.dumps(dict(solver=z.get_version_string(),candidate=BLOB,checks=checks),indent=2))
