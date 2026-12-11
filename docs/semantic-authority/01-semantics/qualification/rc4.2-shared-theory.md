# RC4.2 shared semantic theory — formal core and proof boundary

**Candidate:** `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0`. Author qualification, HOLD. No normative catalogue modification. This is a single shared *finite-profile theory*, not a full translation of C01–C51.

## 1. Common interpretation

Let Σ be a many-sorted signature, with scoped subject identity (N × K × L), revision identity (N × K × L × R), partitions P, valid instants T, recording instants T, journal sequence numbers J, typed values V, principals U, actions A, exact claim instances C, and criteria I. A world supplies the finite base functions and relations. Neither acceptance, assessment pass, coverage, nor disclosure is a candidate-supplied truth value. The current executable signature is deliberately bounded: one logical entity, two revisions, two partitions, one concrete entity type and one Boolean-valued integer feature, one criterion, one claim, one policy and a fixed observer slot. E31 enumerates the explicit product of base-variable domains; E32 refines the exact evidence identity and recording cutoffs using a smaller selected authority profile.

Definitions (all symbols are interpreted in the **same** world):

- (Visible_w(r) ↔ Seq(r) ≤ Watermark(w) ∧ Recorded(r) ≤ KnownAt(w)).
- (Suppressed_w(r) ↔ ∃s. Visible_w(s) ∧ Replaces(s,r) ∧ Boundary(s) ≤ ValidAt(w)). The fixture assumes authorised exact-key replacement; the full theory must derive and verify this precondition.
- (Active_w(r) ↔ Visible_w(r) ∧ Partition(r)=Partition(w) ∧ Start(r)≤ValidAt(w)<End(r) ∧ ¬Suppressed_w(r)). The finite fixture admits at most one active revision. Missing selection is not fallback.
- (Support_w) is completed (0,0) when this fixture's closed selection is empty, (1,0) for active score one, and (0,1) for active score zero. No inference from an incomplete source is licensed.
- (Policy_w) is indeterminate if selection or applicability is unresolved, notApplicable if established inapplicable, otherwise the exact declared effect. (Grant_w(a)) requires the corresponding independently fixed competent grant and permit. E31/E32 only interpret a single policy; the full C47 population and C38 delegation semantics remain open.
- (Expected_w) contains the single exact claim-instance key (claim, criterion, partition, active revision, validAt, knownAt, watermark) when active, otherwise empty. E32 enumerates submitted keys independently of this set. The full C45 instance key requires additional normative fields.
- (EvidenceFit_w(e,r)) requires exact subject, criterion, context, partition, independent observer, verified result, observation time and validity; E32 checks these with finite synthetic records. An observed result contradicting selected score gives conflict, not pass.
- (Coverage_w ↔ Expected_w≠∅ ∧ Submitted_w=Expected_w ∧ Assessment_w=pass), with exact matching assessment key.
- (Accept_w ↔ (∃r.Active_w(r)) ∧ Coverage_w ∧ Grant_w(admit) ∧ TrustedMode_w). The seed and evolution cases are mutually exclusive in the finite profile. This is not full C13 authorization, independent admission evidence, or a complete C17 warrant.
- (ReleaseExistence_w ↔ Grant_w(read) ∧ IndependentlyAuthorizedExistence_w); (ReleasePayload_w ↔ ReleaseExistence_w ∧ IndependentlyAuthorizedPayload_w). Observer outputs are constant withheld unless release is established; complete empty selection may yield absence only when existence is released. This two-facet theory does not subsume the nine-facet closure or full C51.

## 2. Derived obligations

E31 establishes 16 non-vacuous finite implications from the shared interpretation. E32 establishes ten additional implications using exact evidence and independently submitted keys. Neither result assumes the candidate's acceptance flag. In particular:

1. Acceptance implies nonempty exact coverage and matching selected current evidence; in E32 a different exact revision is not sufficient and a contradictory result blocks.
2. An eligible visible replacement permanently suppresses its predecessor from the boundary, even after the replacement expires, under the declared authorised replacement assumption.
3. Unknown or denied policy does not authorise admission. Admission alone does not confer observation permission.
4. On a fixed public frame, worlds agreeing on independently permitted observations have identical outputs, because released outputs depend only on those components and withheld outputs are constant. This is an elementary congruence proof for the two-facet interface, not all information flow.
5. Exact history projection has both inverse laws for the declared history/frame product. Value-only projection does not preserve exact revision identity (explicit r1/r2 collision retained).

E31 challenge X04's predicate actually tests the false claim that the active revision is always r1; the separate lossyProjectionCounterexample is the actual value-only projection collision witness. Do not use X04 alone as a pairwise projection proof. E32 source preserves the E31 parent functions and legacy code; its refinement return precedes the legacy enumeration. Re-execution of E31 is a separate source, not an additional E32 result.

## 3. General representation theorem

For every finite nonempty-sorted Σ-structure with total single-valued functions, interpret the internal representation as tagged, symbol-qualified element/ordered relation tuple/function graph/constant rows, with Σ independently pinned. Let E encode those rows and D validate and decode them.

**Theorem (conditional):** D(E(M)) = M modulo order of set-valued tables; E(D(G)) = G modulo row order for every valid G in the image encoding domain. For each well-sorted first-order formula φ and assignment α, satisfaction in M is equivalent to satisfaction in D(E(M)).

**Proof:** Every sort element and symbol interpretation is independently recoverable because row tags and symbol names distinguish each table. Ordered tuple positions preserve argument identity and arity, including nullary truth. Function validation requires every argument tuple exactly once with a correctly sorted result. Constant rows resolve exactly one sort element. Hence both inverses hold by table reconstruction. Structural induction on terms preserves function values and constants; equality and relational atoms agree. Connectives preserve agreement and quantifiers range over identical sort populations. This yields truth preservation and reflection for arbitrary finite well-sorted structures of the pinned signature. E33 executes a selected signature on an E32 witness; it is not a checker-certified proof of the entire catalogue or any external projection.

An internal representation theorem must not be conflated with disclosure: E may contain unreleased facts. Observer projection is intentionally non-injective and has a different theorem (noninterference modulo authorized release).

## 4. Warrant scope and remaining theory

The actual parent warrants require the exact parent predicate under the complete common theory with independently selected assumptions and mandatory decomposition. A witness and a no-counterexample result for a finite profile do not prove an unrestricted parent claim. Related evidence:

| Parent | Scoped result | Remaining gap |
|---|---|---|
| SEM-001 | F01, exact revision tuples distinct | namespace/package/import uniqueness across complete catalogue |
| SEM-005 | F05, closed zero support distinct from false | all typed status/operator/logic and incomplete evaluation semantics |
| SEM-010 | F02–F04, R05–R07 | full retained reference resolution and arbitrary journals |
| MUT-003 / MUT-008 | F08–F09 | independently selected seed/prior authority, exact grant issuance and independent profile proof |
| DEL-005 | R01–R03, R09 | full applicability/evidence/assessment selection, time and proof validity |
| GOV-004 | F06–F07, F12, R01–R04 | full exact claims/control population, justified exclusions, qualified warrants and independent trust |
| WR-004 / WR-005 | F13–F16, R08 | actual cross-scope access and complete nine-facet observation/derived release theory |

No parent warrant is marked complete. R506 policy binding, R507 bag summary, R508 typed observer/release theory, R317 combined satisfiability, and R411 full static interpretation and proof correspondence remain open. The missing formalization is not cured by adding Boolean propositions named after unimplemented clauses. Complete remaining clauses must be defined over typed base relations, their correspondence established, and joint satisfiability checked; only then can all parent predicates be translated and qualified.

## 5. Reproduction and evidence pins

- [rc4.2-shared-theory.mjs](rc4.2-shared-theory.mjs) — blob `d32e355a31495440daa6a5cd94034d9ce07c7f29`
- [rc4.2-shared-theory-results.json](rc4.2-shared-theory-results.json) — blob `b3aebb2e695ba5429cab317f6fb418d0fc2816fd`
- [rc4.2-shared-theory-exact-evidence.mjs](rc4.2-shared-theory-exact-evidence.mjs) — blob `130c29594e71a21872d022a6dbcfc88966efa8d2`
- [rc4.2-shared-theory-exact-evidence-results.json](rc4.2-shared-theory-exact-evidence-results.json) — blob `919a2f8b8f198f5386ee4fb569917d0dd746dfb1`
- [rc4.2-many-sorted-representation.mjs](rc4.2-many-sorted-representation.mjs) — blob `7c0bb52dd90647325e90c9c1d6348b3019de1313`
- [rc4.2-many-sorted-representation-results.json](rc4.2-many-sorted-representation-results.json) — blob `a25cf4d10d6f787734ff1e9a26cc8fe1c41a0f41`

E31: 1,179,648 world assignments; 16/16 finite entailments, 320 admissible worlds, 4 deliberately challenged propositions refuted; E32: 103,680 selected refined assignments, 10/10 finite entailments, 84 admissible assignments; E33: 12/12 representation checks across 203 counted cases. JavaScript isolated execution, exact engine version not exposed. E31/E32 domains differ; counts are not additive unique full models. E33 has a conditional author mathematical proof, not an independently machine-checked theorem. No independent acceptance or Phase 2 authority.

**Disposition: HOLD.**
