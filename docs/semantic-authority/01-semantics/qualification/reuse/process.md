# Independent review of process, authority and temporal semantics

The candidate is RC4.2 proposed, Git blob `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0`. These findings test the proposed wording. They carry no presumption that it is adopted. Scope is decision outcomes on finite complete inputs, plus the explicitly identified mathematical fragments. The listed catalogues and abstracts cannot establish ISO clause conformance.

## P1 · Reject direct substitution of XACML deny-overrides for C38 and C47

An approver and a second potentially approving rule with uncertain applicability can produce different decisions across the two models. Let D, P, N, I mean deny, permit, not applicable and indeterminate. Let d, p, b be internal indeterminacies with possible effects deny, permit and both. Use [XACML 3.0 with Errata 01](https://docs.oasis-open.org/xacml/3.0/xacml-3.0-core-spec-en.html) §§7.10–7.11 and Annex C.2. Map d, p, b to I with the other three outcomes unchanged. The mapping forgets the possible effect before composition.

On {P,p}, XACML returns P. C38 returns I. On {P,d}, both collapse to I. Thus equal projected inputs can have distinct projected XACML results. No function of the four projected input values alone can reproduce every XACML result. This implication concerns a projection, never the whole language.

The exact disagreement family for this one combiner has P and p present, with D, d and b absent. N is immaterial. A D forces D in both models. Otherwise b or d forces I after projection. With those removed, P takes precedence over p only in XACML. A sufficient translation for the UIF outcome alone maps I to b and preserves D, P, N. Its reverse is the preceding collapse. The round trip is identity on four values and fails on d and p in the other direction. This abstract algebra embedding does not establish that an XACML rule can emit b at will. Table 4 restricts that case. A representation without new semantics is the maximum in the chain N < P < I < D with empty maximum N. Preserve a separate complete population check, grant and evidence evaluation. Do not discard advice or obligations when required.

## P2 · Return the approval population to Phase 0

The enumeration `CombiningPolicy.allPermit` refers to the required set. C38 refers to applicable clauses. With N outside the applicable set, D and I are tested first. Only P and N remain, so nonempty unanimous applicable permission holds exactly when P is present. This proves redundancy with denyOverrides on the four-outcome decision fragment. If two officers must approve, a P and an N do not meet a compulsory two-person approval requirement. A policy with one applicable officer can still produce P under C38. Distinguish eligibility from required approval quorum. Until the business requirement resolves this, retain both labels as unresolved. A compulsory reading needs an independently fixed population and an all-members test, both available in relational algebra. An untrusted submission omitting the second officer cannot establish unanimity.

## Reproducible finite check of P1 and P2

Run this block in ordinary Python 3 with assertions enabled. Results cover all 64 and 16 presence subsets, including empty input. The mathematical reduction to presence follows because the decisions here use existential tests and unanimity after filtering, independent of order or repetition. There is no such reduction claimed for repeated effects, priorities or audit traces.

```python
from itertools import combinations

def subsets(xs):
    return [set(c) for n in range(len(xs)+1) for c in combinations(xs,n)]

def collapse(x):
    return 'I' if x in 'dpb' else x

def xacml(s):
    if 'D' in s: return 'D'
    if 'b' in s or ('d' in s and s & {'P','p'}): return 'b'
    return next((x for x in 'dPp' if x in s), 'N')

def conservative(s):
    return max(s, key='NPID'.index, default='N')

def unanimous(s):
    if 'D' in s: return 'D'
    if 'I' in s: return 'I'
    return 'P' if s - {'N'} == {'P'} else 'N'

bad = [s for s in subsets('DPNdpb')
       if collapse(xacml(s)) != conservative(set(map(collapse,s)))]
assert bad == [set('Pp'), set('PNp')]
for s in subsets('DPIN'):
    lifted = {('b' if x == 'I' else x) for x in s}
    assert set(map(collapse,lifted)) == s
    assert collapse(xacml(lifted)) == conservative(s) == unanimous(s)
assert unanimous(set('PN')) == 'P' and not all(x == 'P' for x in 'PN')
print('64 XACML subsets, 2 mismatches, 16 lifted subsets agree, 16 unanimous subsets agree')
```

## P3 · Separate ODRL conflict scope from action-specific permission

[ODRL 2.2 §2.10](https://www.w3.org/TR/odrl-model/#conflict) defaults to policy invalidation on conflict. For a single asset, choose two distinct actions with no implication link and one assignee. Conflicting permission and prohibition for action A coexist with an independent permission for B. The default voids the policy. A per-action C47 evaluation of B could still permit. Retain the source conflict strategy and validate at policy scope before decision aggregation. Neither an invalid policy nor a missing grant automatically supplies a denial finding in another theory.

## P4 · Reuse the four-valued algebra, qualify the admission predicate separately

For C18 translate two bits (p,n) to the subset of {true,false} including true exactly for p and false exactly for n. Membership is the inverse. In [Fitting §2, Fig. 1](https://melvinfitting.org/bookspapers/pdf/papers/BilSemLP.pdf) inclusion is knowledge order. Truth order increases positive evidence and decreases negative evidence. Meet therefore intersects positives and unions negatives, join does the converse, and negation exchanges the bits. This is an isomorphism of the indicated fragment by the product order and subset representation. It does not identify incomplete evaluation with the empty subset. The predicate accepting only {true} loses truth when false evidence is added. C48 correctly requires scrutiny of its recursive use. For C40 encode positive and negative evidence in two relations per atom. A finite inflationary monotone accumulation over n ground atoms has at most 2n strict additions. Each strict step consumes at least one previously absent bit. This bound excludes the cost of evaluating predicates and testing completeness.

## P5 · Temporal and concurrency countermodels

- **C38 C44 C50.** Let two authorised journal entries have equal recording time and sequences 7 and 8. At the same valid and known times, cutoff 7 sees only the first. Cutoff 8 sees the second as well. An effective retroactive replacement can reverse the determination. Any projection dropping the watermark and retaining only both times identifies distinguishable views. Compose a time relation with a journal key and inclusive sequence inequality. Never equate distinct journals by numeric sequence. A replacement whose own validity expires must still suppress its predecessor where required. Retain suppression independently of the current-validity join.
- **C07 C19 C39.** Use the set of outputs of the classifier over admissible completions. A nonempty singleton identifies a determinate result. Explicitly reject contradictory established inputs. With failed established, passed unknown and their incompatibility declared, allowing completions that violate incompatibility gives an ambiguous outcome while excluding them can leave failed as the sole possible result. Pin the domain of completions. This is a Phase 0 interpretation question if those readings remain possible. A deterministic execution order alone cannot settle it.
- **C10 C11 C33.** Model a shared capacity q by a marking with free and allocated amounts. Reserve x only for 0 < x ≤ free. Move x from free to allocated, preserving their sum by cancellation. Two requests of 6 against 10 pass separate snapshot checks but together exceed capacity. Atomic validation of the summed reservations or serial transitions remove that witness. Unit conversion, lease domains and valid-time segmentation remain prerequisites.
- **C10 C13.** A transition system allowing recovery and stuttering may remain forever unrecovered. Invariant preservation cannot prove eventual recovery. Decide separately whether continuous enablement and weak fairness are justified. A deadline additionally needs elapsed time and progress assumptions.
- **C51.** Fix the observer frame and let K retain the independently authorised observations and release values. A deterministic observation O factors through K exactly if equal K values imply equal O values. For each k in the image define f(k) as the unique O(x) for K(x)=k. The converse follows by substitution. Two datasets with identical public rows and different hidden row counts refute an unqualified total-count release. Prove the property for the combined interface including exposed metadata.

The counterexamples exclude specific translations. They do not justify inventing a new policy, evidence or process language. Independent review of integrated executable mappings, completeness sources and full standards applicability remains open.

## P6 · Conditional realisation of the repaired tag inside a flat policy

The companion check in `policy.py` uses XACML §7.11 Table 4, Annex A.3 default propagation, boolean equality and logical negation, and Annex C.2. Assume an existing pure translation of a clause into a rule with stable Boolean condition c, determinate effect and target. Add a second rule with the same target, opposite declared effect and condition `not(boolean-equal(c,c))`. A determinate c makes the companion inapplicable. Indeterminate c under a matching target gives two opposite indeterminacies. An indeterminate target does likewise. A nonmatching target makes both rules inapplicable. The pair produces the desired internal tag b for indeterminacy under deny-overrides, without a rule directly asserting b. Flatten the pairs under that combiner only. This is sufficient for the decision fragment under the stated assumptions. It is not a compiler or a conformance proof.

Both evaluations must share the same frozen context. If c changes from true to false between reads, the companion can fire a real opposite decision. Diagnostic, advice and obligation observables, policy-level targets, identities of generated rules, and source expression translation remain separate proof obligations. The test checks all 18 effect, target and condition combinations, then all 32 subsets of the resulting five distinct outcome pairs.
