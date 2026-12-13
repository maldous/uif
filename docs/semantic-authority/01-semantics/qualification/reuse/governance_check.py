"""Finite, abstract fragment checks. Pure Python 3.9+. No claim of standard conformance."""
import json
from itertools import product, combinations

def subsets(xs):
    xs = list(xs)
    for n in range(len(xs)+1):
        for ss in combinations(xs,n):
            yield frozenset(ss)

def check(prop, reason):
    if not prop:
        raise ValueError(reason)

def check_sacm():
    # Labelled relationships with exactly one claim target, no reasoning.
    # Two references, two claims, two relationship identifiers.
    refs = list(subsets(range(2)))[1:]
    rels = [None] + list(product(refs,range(2),[False,True]))
    valid = loose = 0
    lost = set()
    for r in product(rels, repeat=2):
        targets, sources = {}, set()
        for rid, edge in enumerate(r):
            if edge is None:
                continue
            src, target, counter = edge
            targets[rid] = (target,counter)
            sources.update((rid,s) for s in src)
        back = tuple((frozenset(s for i,s in sources if i==rid), *targets[rid])
                     if rid in targets else None for rid in range(2))
        check(r==back,'SACM selected components lost')
        valid += 1
        lost.add(frozenset((s,targets[i][0]) for i,s in sources))
    # Enumerate independent relational instances. Inverse must cover every valid instance.
    for t in product([None]+list(product(range(2),[False,True])),repeat=2):
        for s in subsets(product(range(2),repeat=2)):
            if any((t[i] is None) == any(j==i for j,_ in s) for i in range(2)):
                continue
            r = tuple((frozenset(k for j,k in s if j==i), *t[i])
                      if t[i] is not None else None for i in range(2))
            check(r in product(rels,repeat=2),'unrepresentable target')
            loose += 1
    check(valid==loose==169 and len(lost)==16,'relationship cardinality')
    return dict(source_models=valid,valid_relational_models=loose,distinct_unsigned_pair_views=len(lost))

def check_order():
    # 0 generation, 1 use, 2 invalidation of one entity, no other event constraints.
    preorders, compatible = 0, []
    for R in subsets(product(range(3),repeat=2)):
        if not all((i,i) in R for i in range(3)):
            continue
        if any((a,b) in R and (b,c) in R and (a,c) not in R for a,b,c in product(range(3),repeat=3)):
            continue
        preorders += 1
        if {(0,1),(1,2)} <= R:
            check((0,2) in R,'transitivity missing')
            compatible.append(R)
    check(preorders==29 and len(compatible)==4,'preorder cardinality')
    forward = frozenset({(0,0),(1,1),(2,2),(0,1),(1,2),(0,2)})
    check(forward in compatible and frozenset((y,x) for x,y in forward) not in compatible,
          'strict chain direction')
    tied = sum((2,1) in R for R in compatible)
    check(tied==2,'tie must be reachable')
    return dict(relations=512,preorders=preorders,compatible=len(compatible),use_tied_to_invalidation=tied)

def check_delegation():
    # One fixed delegation and work item. All other permission conditions established.
    # Complete revocation data. None denotes known absence. Record and effective times independent.
    times = range(3)
    profiles = [None]+list(product(times,repeat=2))
    states = set()
    votes = {}
    for valid,known,rev in product(times,times,profiles):
        permit = rev is None or rev[0]>valid or rev[1]>known
        joined = (('delegate','responsible','work'),(valid,known),rev)
        states.add(joined)
        votes.setdefault(joined[:2],set()).add(permit)
        # Relational anti-join under explicit completeness only.
        veto = {r for r in profiles if r is not None and r[0]<=valid and r[1]<=known}
        check(permit == (rev not in veto),'revocation join mismatch')
    check(len(states)==90 and all(v=={True,False} for v in votes.values()),'separation')
    return dict(models=len(states),projected_views=len(votes),ambiguous_views=sum(len(v)>1 for v in votes.values()))

def check_combiners():
    # Presence sets suffice for the two predicates defined here.
    P,D,N,I = 'permit','deny','notApplicable','indeterminate'
    def deny(s):
        return next((r for r in [D,I,P] if r in s),N)
    def every(s):
        if D in s: return D
        if I in s: return I
        return P if s and all(x==P for x in s) else N
    classes = list(subsets([P,D,N,I]))
    check(all(deny(s)==every(s-{N}) for s in classes),'applicable combiner mismatch')
    diffs = [sorted(s) for s in classes if deny(s)!=every(s)]
    check(diffs==[sorted([N,P])],'alternate semantics separation')
    return dict(presence_classes=len(classes),filtered_differences=0,unfiltered_differences=diffs)

def check_warrants():
    # Two propositional atoms. Each formula modulo equivalence is a set of truth assignments.
    forms = list(subsets(product([False,True],repeat=2)))
    counts = dict(vacuous=0,valid_nonvacuous=0,countermodel=0)
    for H,D,C in product(forms,repeat=3):
        premises = H & D
        counter = premises-C
        check((not counter)==(premises<=C),'entailment')
        key = 'vacuous' if not premises else 'countermodel' if counter else 'valid_nonvacuous'
        counts[key]+=1
    check(sum(counts.values())==4096 and min(counts.values())>0,'nonvacuity')
    # Each atom valuation has 8 assignments to H,D,C. Of these 6
    # have false premises, 7 avoid a refutation. Valuations are independent.
    check(counts==dict(vacuous=6**4,valid_nonvacuous=7**4-6**4,countermodel=8**4-7**4),
          'warrant partition')
    return counts

if __name__=='__main__':
    print(json.dumps(dict(SACM=check_sacm(), PROV_order=check_order(), delegation=check_delegation(),
        combining=check_combiners(), warrants=check_warrants()),sort_keys=True,indent=2))
