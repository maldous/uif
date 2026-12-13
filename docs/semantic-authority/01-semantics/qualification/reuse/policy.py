"""UIF policy fragments, Python 3.9+. Optional argv[1] verifies the exact corpus.
An outcome algebra comparison only. No XACML engine or live authorisation.
"""
from itertools import combinations, product
from hashlib import sha1
from pathlib import Path
import json
import sys

REVISION = "21fd6de9467c75175910588e26101cc3ee13f55c"
POLICY = "7b54579a72c16c504bf4a82d875a0ca770d851787ba62035e446ec673e6db54f"
BLOB = "5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0"
CLAUSES = ["C08", "C38", "C44", "C47", "C51"]
def check(prop, why):
    if not prop:
        raise ValueError(why)

if len(sys.argv) > 1:
    raw = Path(sys.argv[1]).read_bytes()
    check(sha1(b"blob %d\0" % len(raw) + raw).hexdigest() == BLOB, "candidate changed")
    cat = json.loads(raw)
    check(set(CLAUSES) <= {r["id"] for r in cat["contracts"]}, "clause set")
    check(any(r["name"] == "CombiningPolicy" and r["value"] == "allPermit" and
              r["meaning"] == "nonempty required set all permit"
              for r in cat["enumerations"]), "population wording")

def subsets(xs):
    return [frozenset(c) for n in range(len(xs)+1) for c in combinations(xs,n)]

# OASIS XACML 3.0 Plus Errata 01, §§7.10-7.11, Annex C.2.
# D,P,N denote Deny, Permit, NotApplicable. d,p,b denote internal
# Indeterminate with possible effect D, P, or both respectively.
def collapse(x):
    return "I" if x in "dpb" else x

def agg(s):
    if "D" in s: return "D"
    if "b" in s or ("d" in s and s & {"P","p"}): return "b"
    return next((x for x in "dPp" if x in s), "N")

def uif(s):
    return next((x for x in "DIP" if x in s), "N")

def unanimous(s):
    if "D" in s: return "D"
    if "I" in s: return "I"
    return "P" if s - {"N"} == {"P"} else "N"

def lift(s, tag):
    return frozenset(tag if x == "I" else x for x in s)

xs, us = subsets("DPNdpb"), subsets("DPIN")
mismatches = []
for s in xs:
    projected = frozenset(map(collapse,s))
    x, y = collapse(agg(s)), uif(projected)
    check((x != y) == ({"P","p"} <= s and not s & {"D","b","d"}), "disagreement criterion")
    if x != y:
        mismatches.append(dict(source=sorted(s), xacml=x, uif=y))
check(len(mismatches) == 2, "bad count")
a, b = frozenset("Pp"), frozenset("Pd")
check(set(map(collapse,a)) == set(map(collapse,b)) and
      collapse(agg(a)) != collapse(agg(b)), "early collapse should lose a distinction")
for s in us:
    check(uif(s) == max(s,key="NPID".index,default="N"), "chain derivation")
    check(uif(s) == unanimous(s), "applicable-only redundancy")
check(unanimous(set("PN")) == "P" and not all(x=="P" for x in "PN"), "required quorum")
# Compare every section of the collapse map. Only b is closed under
# deny-overrides without a final projection or an additional result tag.
public, strict = [], []
for tag in "dpb":
    for s in us:
        check(set(map(collapse,lift(s,tag))) == s, "section")
    if all(collapse(agg(lift(s,tag))) == uif(s) for s in us):
        public.append(tag)
    if all({agg(lift(s,tag))} == lift([uif(s)],tag) for s in us):
        strict.append(tag)
check(public == ["d","b"] and strict == ["b"], "section classification")
for s,t in product(us,repeat=2):
    check(agg({agg(lift(s,"b")),agg(lift(t,"b"))}) == agg(lift(s|t,"b")),
          "composed decision fragment")
check({x for x in "DPNdpb" if lift([collapse(x)],"b") != {x}} == {"p","d"},
      "reverse map loss")

# Conditional rule-level realisation using Annex A.3, boolean-equal and not.
# Assume the rule's already translated, pure, stable guard c is evaluated
# consistently within this request. Same target on both rules. No advice.
# The opposite effect companion has guard not(boolean-equal(c,c)).
def companion(left, right):
    # Default propagation of indeterminate for these two functions.
    return "I" if "I" in (left,right) else ("F" if left == right else "T")

def rule(effect, target, c):
    if target == "N": return "N"
    if target == "I" or c == "I": return effect.lower()
    return effect if c == "T" else "N"

pairs = set()
for effect, target, c in product("PD", "MNI", "TFI"):
    raw = rule(effect, target, c)
    extra = rule("P" if effect == "D" else "D", target, companion(c,c))
    check(extra not in "PD", "companion must not issue a determinate effect")
    check({agg({raw,extra})} == lift({collapse(raw)}, "b"), "Table 4 companion construction")
    pairs.add((raw,extra))
# Every possible combination of transformed rule outcome pairs under
# one flat deny-overrides rule combiner (regardless of source correlations).
for group in subsets(sorted(pairs)):
    outcome = agg({v for pair in group for v in pair})
    check({outcome} == lift({uif({collapse(v) for v,_ in group})}, "b"), "flat rule set")
# Without stability, different evaluations T and F make the extra rule fire.
check(rule("D","M",companion("T","F"))=="D", "unstable companion witness")

# Separate policy result from the other necessary conditions of a release.
# Independent Boolean summaries of established prerequisites only.
names = ["population_complete", "root_competent", "ancestor_unrevoked",
         "scope_access", "release_constraints"]
true_count, collisions = 0, {}
for outcome, bits in product("DPIN", product([False,True],repeat=len(names))):
    allowed = outcome == "P" and all(bits)
    true_count += int(allowed)
    if outcome == "P" and sum(bits) == len(names)-1:
        collisions[names[bits.index(False)]] = dict(outcome=outcome,release=allowed)
check(true_count == 1 and len(collisions)==len(names), "prerequisite sensitivity")
# Same journal, same knownAt, same validAt, independently retained watermarks.
# Root grant valid at t=0. Revocation effective at t=2 and recorded at t=5.
# Ancestor and descendant have one path, apart from this all checks hold.
journal = [(7,5,0,"grant"), (8,5,2,"revoke")]
def exercise(watermark):
    visible = {e for seq,rec,start,e in journal if seq <= watermark and rec <= 5 and start <= 3}
    return "grant" in visible and "revoke" not in visible
check(exercise(7) and not exercise(8), "watermark loss")

print(json.dumps({
 "source_revision":REVISION,"worker_policy_sha256":POLICY,"catalogue_blob":BLOB,
 "contracts":CLAUSES,
 "reference":"https://docs.oasis-open.org/xacml/3.0/errata01/os/xacml-3.0-core-spec-errata01-os-complete.html",
 "sections":["7.10","7.11","A.3","A.3.5","C.2"],
 "kind":"Finite exhaustive decision subsets and sections. Conditional summary model and one journal witness.",
 "denominators":{"xacml_subsets":len(xs),"uif_subsets":len(us),"sections":3,
                 "section_cases":3*len(us),"paired_uif_subsets":len(us)**2,
                 "rule_cases":18,"flat_pair_subsets":2**len(pairs),"release_summaries":4*2**len(names)},
 "tag_key":{"d":"Indeterminate{D}","p":"Indeterminate{P}","b":"Indeterminate{DP}"},
 "early_collapse_mismatches":mismatches,
 "sections_correct_after_final_collapse":public,"strict_homomorphic_sections":strict,
 "allPermit_equals_denyOverrides_if_only_applicable":True,
 "required_quorum_counterexample":["P","N"],
 "positive_release_summaries":true_count,"missing_prerequisite_witnesses":collisions,
 "same_record_time_5_valid_time_3":{"watermark7":exercise(7),"watermark8":exercise(8)},
 "limitations":[
 "Complete finite inputs summarised by outcome presence. Empty has neutral outcome N. No syntax validity inferred.",
 "Table 4 companion requires a stable pure guard already translated. No verification of guard translation, XML or execution engine.",
 "Comparisons omit advice, obligations, policy-level targets, diagnostics, priority, issuer paths and arbitrary expressions.",
 "Required and applicable populations must be distinguished before eliminating allPermit.",
 "Boolean release factors are an explicit independent abstraction. Integrated reachability and adequacy remain open.",
 "One journal example assumes valid revocation and one authority path. No proof of general delegation or noninterference."
 ]}, sort_keys=True,indent=2))
