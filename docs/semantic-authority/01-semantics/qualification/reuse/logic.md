# Independent review of logic and model correspondence

Scope is the proposed RC4.2 catalogue and the Lean source at 21fd6de9467c75175910588e26101cc3ee13f55c. The findings distinguish checked fragments, hand counterexamples and integration obligations. Source identifiers refer to the research register.

## L1. Eliminate a separate support algebra for completed observations

C18 asks whether a decision has independent positive and negative support. Consider a change with both an approval and a contrary assessment. A positive-only test would qualify it in error. An evaluation still awaiting an assessment must retain that status separately from a completed search finding neither polarity.

The source theory is the four-element Dunn–Belnap matrix in [Truth Values, §2.2](https://plato.stanford.edu/archives/sum2026/entries/truth-values/). The target is ValueInference.Support with structural equality. Map T, B, N and F respectively to 10, 11, 00 and 01. The inverse reads the pair. Each valuation is an arbitrary assignment of values to natural-numbered variables. Formulae are finite trees over negation, conjunction and disjunction. Only completed evaluations are admitted.

Four.lean checks 16 results. leftInv and rightInv witness the bijection. complement, conjunction and disjunction compare the independent truth tables. preservation and reflection apply to all formulae by induction. allValues and anyValue transport arbitrary finite folds including the empty cases. order and accumulation identify the information order and join. These establish an **adopt** candidate for the completed algebra. The external matrix was transcribed by hand. No standards conformance follows.

The ordinary designated set D contains T and B. C18 qualifies precisely when D(x) and not D(neg x), a Boolean test on the matrix. admission proves this derivation. conflictWitness refutes direct designation as the admission test. unsafeRecursion shows qualification lost when T increases to B in the information order. Place that test outside positive recursion per C48. distinguish and losslessRequiresInjection prove that any code from which both polarity observations can be recovered must distinguish all four values. This lower bound depends on observing both bits. It does not establish a need for a UIF-specific primitive or a minimum encoding of all statuses.

The remaining gaps concern independent evidence, temporal visibility, C31 nonknown values, quantifier population and translation of the full rule syntax. SupportFixedPoint.supportFixedPointBound assumes a monotone, inflationary step. Check those premises for each rule translation. Represent independent support via two positive relations in stratified Datalog, with absence evaluated only on a closed lower stratum.

## L2. Identity and multiplicity defeat a direct property translation

For C05 and C06, two bindings with different keys and the same owner, role and participant collapse to one RDF triple. Use the W3C n-ary Note pattern 1 with a relation node plus one node per binding, preserving its own key and optional position. Encode C34 keys as typed tuples with an injective serialization. Decode only after checking owner, role, type, target, position and multiplicity against the exact expected population. Project onto binding keys before counting. RDFS §9 can infer a participant type from a domain assertion. That inference cannot substitute for independently resolved conformance.

OrganisationalRelationBridge.qualifiedRoundTrip supplies the original metadata and tag to recover and uses the binding permutation premise. Its valid theorem concerns recovery with those inputs. Proving lossless standalone serialisation also requires reconstructing the tag and metadata from target fields or identifying trusted external inputs. The inverse on arbitrary admitted target populations remains open.

## L3. Isolate open-world inference from closed validation

A change known to be subject to an OWL minimum of one approver can have a model with an unnamed filler. A data graph with no approver edge fails SHACL minCount 1 when that change is targeted. Conversely, two distinct approver IRIs can denote one individual in OWL, satisfying a maximum of one while SHACL counts two value nodes. Require explicit identity conditions, an independently complete anchor set including zero-edge cases, a declared entailment regime and a validation cut. Neither result settles the other. This is a counterexample to direct substitution of the two cardinality predicates.

## L4. Integration condition and residual risk

For a signature span A ← S → B, choose translations and model reducts. Require satisfaction to commute for every mapped sentence and admissible model as in institution theory, Definition 1. Retain pairs of models whose S-reducts agree under the fixed identity map. Check an amalgam exists for every pair admitted by the integration policy. A shared signature alone is insufficient. Theory A asserting P(a) and theory B asserting its negation are separately satisfiable but have no classical amalgam under a common interpretation. If they represent conflicting reports, encode separate report facts before applying L1.

Use DOL §4.3 and §§10.3.4.2–3 to distinguish a single joint witness, expansion of every old model, and unique expansion. A profile narrowing the admissible population can fail the second property. No proof here establishes that all enterprise semantics compose or that an original language is needed.
