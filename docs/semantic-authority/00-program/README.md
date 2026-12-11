# UIF semantic authority — program and qualification register

**Disposition:** Phase 1 active; acceptance HOLD. **Branch:** `feature/semantic-authority`. **Reporting date:** 11 December 2026.

**Current candidate:** [v1.0-rc4.1](../01-semantics/specification/rc4-catalogue.json), Git blob `96cf63f8cf488f2014f8699e4748f4c480988cea`. Results are pinned to the exact tested artifact, not inherited automatically by later candidates.

## Programme and delivery chain

Phase 1 establishes the normative conceptual authority. Potential later deliverables compose its accepted artifacts rather than introduce silent changes to their meaning. Greenfield bootstrap is author-qualified under explicitly selected external trust; no legacy artifacts, ledgers or receipts are prerequisites. Subsequent evolution requires independently governed acceptance. No implementation, merge or production promotion is authorised by this register.

| Stage | Purpose | Status |
|---|---|---|
| [00-program](README.md) | Requirements, qualification governance and evidence index | Active |
| [01-semantics](../01-semantics/README.md) | Foundational conceptual and mathematical authority | RC4.1 candidate; freeze HOLD |
| [02-schemas](../02-schemas/README.md) | Potential representation and structural qualification | Not commenced |
| [03-execution](../03-execution/README.md) | Potential executable semantic refinement | Not commenced |
| [04-ontology](../04-ontology/README.md) | Potential enterprise domain packages | Conceptual direction |
| [05-bootstrap](../05-bootstrap/README.md) | Potential white-room reconstruction | Requirements defined |
| [06-realisation](../06-realisation/README.md) | Potential recursive realisation | Architectural direction |

## Regular reporting contract

Every phase report uses the same six fields: **status and exact candidate; composed inputs and outputs; claims and criteria; evidence and scope; ancillary support/configuration/metadata; outstanding obligations and disposition.** Update on every material qualification run, finding, candidate revision or admission decision; preserve superseded results. No autonomous reporting schedule is implied.

Evidence kinds: P mathematical proof (state whether machine-checked), B bounded exhaustive/model-check evidence, T executed test, S structural check, R author review, O observed operational evidence, N not executed. Record result, exact inputs, proof scope/bounds, assumptions, counterexamples and provenance. A solver result proves only the encoded proposition under its assumptions. Structural coverage is not logical entailment; a bounded witness is not an unbounded proof. Do not combine these into an unsupported assurance percentage.

## Stage reports

### 00-program — governance

- **Status/candidate:** active; this document is an evidence index, not an acceptance receipt.
- **Inputs/outputs:** 52 known requirements (SEM-001–010, MUT-001–008, WR-001–010, DEL-001–008, GOV-001–008, OPS-001–008); programme delivery chain, qualification policy and decision register.
- **Claims:** PRG-01 known requirements indexed and traceable; PRG-02 evidence scope explicit; PRG-03 later artifacts compose accepted semantics; PRG-04 bootstrap independent of legacy artifacts.
- **Evidence:** S/R — [requirement decompositions](../01-semantics/qualification/a08-requirement-warrants.json), 52/52 proposed decompositions, 265/265 RC2 carrier checks; not 52 logical proofs.
- **Ancillary support:** stable requirement IDs, dependency mapping, scope, evidence kinds, reporting format, exact candidate pins, acceptance policy.
- **Open/disposition:** actual scoped requirement warrants outstanding; no programme-wide acceptance.

### 01-semantics — foundations

- **Status/candidate:** v1.0-rc4.1; 97 families, 656 fields, 58 structures, 203 nested components, 367 direct reference policies, 50 contracts. Not frozen.
- **Inputs/outputs:** programme requirements; conceptual type, identity, value, reference, temporal, inference, mutation, authority and assurance semantics; abstract structures and interpretation profiles; proof obligations and qualification evidence.
- **Claims:** A01–A12 below; nonvacuous joint satisfiability, adequate ontology, full assurance population, logically sufficient warrants, critical theorems, preservation of meaning.
- **Evidence:** § Evidence ledger; RC4 67/67 tests, 16443 counted cases, 4096 joint mutation combinations, 1 accepted; RC4.1 eight structural checks; E13–E25 bounded execution, corrective adversarial qualification, comprehensive test-class scope, selected SAT proofs and proposed successor. RC4 evidence applies to blob `3f2d11345f056703858093314b61af9ac8f0c319` only.
- **Ancillary support:** normative catalogue, structure register, operator signatures, lifecycle classifiers, justification rules, reference policies, mathematical model inputs, witness and counterexample data, review scripts, toolchain assumptions, interpretation parameters and revision metadata. Node.js is a qualification runner, not a required semantic implementation language.
- **Open/disposition:** R301–R316 and R401–R410 corrective contracts incorporated; E13 finite regression passed, E14 direct incidence satisfiable, E15 identifies three prior-oracle coverage gaps; E17 corrects those regressions in an extended bounded oracle. E16 records initial alternate histories; E18–E21 add further fragments and repair observed C45/C46/C47/C50 gaps and GOV-007 mapping. Full requalification incomplete. E22–E25 add R501–R505 corrective successor proposal and expanded qualification scope; RC4.1 remains pinned as the prior qualification target. R317/R411 full many-sorted theory, actual 52 scoped warrants, critical machine-checked proof obligations and whole-model equivalence outstanding. HOLD.

### 02-schemas — potential representation

- **Status/candidate:** not commenced; no accepted schema.
- **Inputs/outputs:** accepted Phase 1 type, identity, field, reference and equality contracts; potential machine-readable schemas, canonical encoding, versioned extension and migration contracts, valid/invalid fixtures.
- **Claims:** SCH-01 complete representation; SCH-02 equality-preserving canonical encoding; SCH-03 exact reference and extension resolution; SCH-04 rejection of malformed variants; SCH-05 qualified round-trip/migration equivalence.
- **Evidence:** N — no schema implementation or conformance run. Phase 1 JSON catalogue is not a validation schema.
- **Ancillary support:** potential dialect and validator versions, encoding/Unicode/numeric profiles, manifests and locks, schema mappings, fixture data, exact input digests and test outputs.
- **Open/disposition:** await accepted foundation; prove representation correctness and structural conformance.

### 03-execution — potential semantic refinement

- **Status/candidate:** not commenced; no evaluator.
- **Inputs/outputs:** accepted semantic and representation contracts; potential typed evaluator, inference, mutation/commit and reconciliation engines.
- **Claims:** EXE-01 denotational refinement; EXE-02 finite scoped sound inference; EXE-03 invariant preservation and authority; EXE-04 atomicity, idempotency, fencing and recovery; EXE-05 evidence-backed outcome qualification.
- **Evidence:** N — Phase 1 finite review oracles are not a runtime, concurrent execution proof or integration test.
- **Ancillary support:** potential transition models, proof/checker versions, bounds, fairness assumptions, policy/configuration pins, deterministic seeds, fixture and event traces, fault/recovery inputs and output receipts.
- **Open/disposition:** qualify actual executable refinement and operational safety against the accepted semantics.

### 04-ontology — potential enterprise packages

- **Status/candidate:** conceptual direction only.
- **Inputs/outputs:** accepted foundational type, role, relationship, context and assurance contracts; potential business, application, data, infrastructure, operations and governance domain packages and qualified standards mappings.
- **Claims:** ONT-01 vocabulary/import closure; ONT-02 identity, rigidity, unity and dependence correctness; ONT-03 concrete type satisfiability; ONT-04 competency questions; ONT-05 meaning-preserving mappings; ONT-06 domain assurance coverage.
- **Evidence:** N/R — 96-family Phase 1 identity/dependence review is not an enterprise ontology or DL reasoner qualification.
- **Ancillary support:** potential namespace/identity mappings, package manifests, selected standards editions/clauses, reasoning profiles, datasets, competency question/answer fixtures, disjointness and completeness declarations, countermodels.
- **Open/disposition:** qualify actual domain packages; no standards compliance claim.

### 05-bootstrap — potential white-room reconstruction

- **Status/candidate:** requirements defined; no clean-host witness.
- **Inputs/outputs:** accepted baseline, seed, dependencies, environment/fidelity, resource, evidence and recovery semantics; potential pinned reconstruction manifest, isolated representative environment, qualification and teardown.
- **Claims:** BOO-01 clean reconstruction from pinned inputs only; BOO-02 no undeclared or prohibited deployment/data dependency; BOO-03 exact material and resource identity; BOO-04 fidelity and operational acceptance; BOO-05 evidence retained after teardown; BOO-06 trusted recovery.
- **Evidence:** N — symbolic dependency closure is not clean-host execution.
- **Ancillary support:** potential OS/toolchain/adapter pins, lockfiles, image and artifact digests, entrypoint and infrastructure configuration, synthetic data provenance, resource/fidelity profiles, scoped secret references (not secret contents), observations and logs.
- **Open/disposition:** demonstrate actual reconstruction, isolation, recovery and retention.

### 06-realisation — potential recursive realisation

- **Status/candidate:** architectural direction only.
- **Inputs/outputs:** accepted upstream semantic, representation, execution, domain and bootstrap artifacts; potential self-description, migration, independently governed successor qualification and recovery.
- **Claims:** REA-01 self-description; REA-02 reconstruct successor from accepted inputs; REA-03 candidate cannot establish own authority; REA-04 migration preserves or qualifies semantic changes; REA-05 recursive delivery and trusted recovery.
- **Evidence:** N — abstract bootstrap/evolution separation is not actual successor replacement or self-hosted operation.
- **Ancillary support:** potential prior/candidate pins, trust selections, migration/compatibility manifests, qualification artifacts, acceptance receipts, recovery manifests, event history and reproducible comparison data.
- **Open/disposition:** qualify real successor admission and operation; no automatic promotion.

## Evidence ledger — Phase 1

| ID | Artifact and pin | Actual evidence | Limitation |
|---|---|---|---|
| E01 | [RC2 catalogue](../01-semantics/specification/rc2-catalogue.json) | S — conceptual register | Historical source |
| E02 | [Mathematical audit](../01-semantics/qualification/mathematical-audit-rc1.html) | B — 299 local reference witnesses | Individual multiplicities, not global satisfiability |
| E03 | [Maximum assurance](../01-semantics/qualification/maximum-assurance.html) | B/R — 484-node, 1,347-edge joint incidence skeleton | Structural projection |
| E04 | [A01–A12 source](../01-semantics/qualification/a01-a12-review.mjs), [results](../01-semantics/qualification/a01-a12-results.json) | T/B — 41/41, 256 temporal graphs, 48 projection cases | Bounded fragment |
| E05 | [Ontological review](../01-semantics/qualification/a05-ontological-review.json) | R — 96 family profiles | Not formal OntoClean/DL qualification |
| E06 | [Requirement warrants](../01-semantics/qualification/a08-requirement-warrants.json) | S/R — 52 decompositions, 265 carrier checks | Actual warrants open |
| E07 | [Foundational proofs](../01-semantics/qualification/a10-foundational-proofs.md) | P — five conditional author derivations | Not machine-checked whole-theory proofs |
| E08 | [RC3 static source](../01-semantics/qualification/rc3-static-review.mjs), [results](../01-semantics/qualification/rc3-static-results.json); blob `a21a24abcce53f22d4f1b1544925cfa503cbdcff` | B/T — 125/125 | Finite abstractions |
| E09 | [RC3 adversarial source](../01-semantics/qualification/rc3-adversarial-review.mjs), [results](../01-semantics/qualification/rc3-adversarial-results.json); blob `1ccf435c172fa8fad6e9f47795d5e851d8a40b31` | B/S — 57/58, 96,683 counted assignments | Original V02 failure retained; 17 findings |
| E10 | [Value reconciliation](../01-semantics/qualification/rc3-value-oracle-reconciliation.json) | B — 3/3 targeted checks, 2,254 combinations | Stale oracle mapping; not full rerun |
| E11 | [RC4 finite source](../01-semantics/qualification/rc4-finite-review.mjs), [results](../01-semantics/qualification/rc4-finite-results.json); source blob `3f2d11345f056703858093314b61af9ac8f0c319`, result blob `fe1853c872e2c9ba5941965e2cea2abf8532948e` | B/T/S — 67/67, 16443 counted cases, 4096 selected joint combinations, one accepted, 7424 classifier inputs | Linked finite projection, not full theory |
| E12 | [RC4.1 catalogue](../01-semantics/specification/rc4-catalogue.json); blob `96cf63f8cf488f2014f8699e4748f4c480988cea` | S/R — eight structural checks; ten post-review refinements | Current candidate; mathematical requalification not yet complete |
| E13 | [RC4.1 finite results](../01-semantics/qualification/rc4.1-finite-results.json), result blob `5e343c3abeefba2b9398898afdf330d283398411`; original runner blob `07f5c44d2304fc227d4a2a64a09e7fca8fe105d0` | B/T/S — 67/67, 16,483 counted cases; 4,096 selected joint combinations, one accepted; 7,424 lifecycle inputs | Exact RC4.1 re-execution of prior bounded oracle, not coverage of C41–C50 or full theory |
| E14 | [Incidence solver](../01-semantics/qualification/rc4.1-incidence-solver.mjs), blob `c7185e8ab15c0a70b4d5f8b4064207eee415eaea`; [results](../01-semantics/qualification/rc4.1-incidence-results.json), blob `7f6b0481ddaf1973fa883d18238e55ef14362d02` | B/P — 97 family sorts nonempty, 100 nodes including opaque TypedReference, 253 edges, 367 relations checked; all 253 mandatory edge deletions and 100 node deletions rejected; incidence round-trip and conditional inverse derivation | Simple direct-reference incidence only; not 97 semantically valid concrete types, nested occurrences or full ontology |
| E15 | [Adversarial probes](../01-semantics/qualification/rc4.1-oracle-adversarial.mjs), blob `98f4ce6a085807b4268a8005f5297ed8cd3b23e6`; [results](../01-semantics/qualification/rc4.1-oracle-adversarial-results.json), blob `05500891556e35aba7ad1db553523f44a8e69080` | T/B — 3 stale-oracle gaps (C41 stable representation, C44 watermark, C48 nonmonotone dependencies); one negative control passed | Original result's negative control is labelled C49, but actually concerns C47 policy selection; no authenticity test. Normative RC4.1 not disproved. |
| E16 | [Initial extension findings](../01-semantics/qualification/rc4.1-extension-initial-findings.json), blob `676082873f8e9e3cf5f7c12f664920e3a023e620` | R/T — first harness aborted; next run 32/34, six additional internally consistent alternate histories | Contemporaneous summary; original runner/raw result not retained. No reproducible full run claimed. |
| E17 | [Semantic extension source](../01-semantics/qualification/rc4.1-semantic-extension.mjs), blob `b836ab3199da33a201554712b67fa7145cf535ec`; [results](../01-semantics/qualification/rc4.1-semantic-extension-results.json), blob `caa6436465749b67f37bd446354972a86bc887b3` | B/T/P — 37/37, 1,351 counted test cases including two checks over the same 512 assignments; seven consistent, one admitted against independent target; original C41/C44/C48 regressions corrected in new bounded oracle | Integer features, finite journal and propositional support fragment only; no complete theory, digest verification, actual trust attestation or machine-checked proof. |
| E18 | [rc4.1-additional-fragments.mjs](../01-semantics/qualification/rc4.1-additional-fragments.mjs), blob `008bc537a9b91e931149ea2e180502a1c674ef3c`; [rc4.1-additional-fragments-results.json](../01-semantics/qualification/rc4.1-additional-fragments-results.json), blob `cc89a83fa0967ff0a1e30db41e00eb73233554f4` | B/T — 31/31, 2,694 counted cases, 1,024 joint assignments | Selected fragments; E19 finds limitations; C49 synthetic observation only |
| E19 | [rc4.1-additional-adversarial.mjs](../01-semantics/qualification/rc4.1-additional-adversarial.mjs), blob `c451837ad49ed2ef9073679b7a995cd993e762a2`; [rc4.1-additional-adversarial-results.json](../01-semantics/qualification/rc4.1-additional-adversarial-results.json), blob `dbf1c144415963c6d9f43ce0cf28b6fa37464c98` | T/R — four oracle gaps C45/C46/C47/C50 | Not normative contradictions |
| E20 | [rc4.1-adversarial-repair.mjs](../01-semantics/qualification/rc4.1-adversarial-repair.mjs), blob `e9415576d90f0a7a6c148964a94a8864b2fc7eb1`; [rc4.1-adversarial-repair-results.json](../01-semantics/qualification/rc4.1-adversarial-repair-results.json), blob `f5158583ff66773c045b4848044f8506900841cb` | B/T/S — 12/12, 207 counted cases; 51/52 historic carrier mappings | GOV-007 drift; parent warrants open |
| E21 | [rc4.1-adversarial-closure.mjs](../01-semantics/qualification/rc4.1-adversarial-closure.mjs), blob `f1528cb386daa0db328aaad7ea3222b5bf01af41`; [rc4.1-adversarial-closure-results.json](../01-semantics/qualification/rc4.1-adversarial-closure-results.json), blob `258e24ae880344645769171ce91c0f0689bb71f9` | B/T/S — 18/18, 1,677 counted cases; 52/52 carrier requirements, 265/265 fields; C38 priority correction | Bounded predicates and structural evidence only; parent warrants open |
| E22 | [rc4.1-test-class-expansion.mjs](../01-semantics/qualification/rc4.1-test-class-expansion.mjs), blob `6a562077beb4515b52077f8a266359a3c8db5999`; [rc4.1-test-class-expansion-results.json](../01-semantics/qualification/rc4.1-test-class-expansion-results.json), blob `11d1b8a9189037e94721686a9ab111fbf5ef96be` | B/T/R — 11/11, 812 counted cases; R501–R503 identified | Selected algebraic/status/policy and proposed disclosure fragment; no full security qualification |
| E23 | [rc4.1-comprehensive-qualification-matrix.json](../01-semantics/qualification/rc4.1-comprehensive-qualification-matrix.json), blob `043b8ac3abadaedd258b0b7c625b422f9d12ca85` | S/R — 30 classes × 50 RC4.1 contracts = 1,500 review obligations; nine external standards references | Applicability and discharge open; public standard reference review, not clause conformance |
| E24 | [rc4_2_proposed_observer_sat.py](../01-semantics/qualification/rc4_2_proposed_observer_sat.py), blob `63b44a66fdba7f736afb69b887c3138823f093ee`; [rc4_2_proposed_observer_sat_results.json](../01-semantics/qualification/rc4_2_proposed_observer_sat_results.json), blob `836f501540d649bf267794619a237dbb616758ac` | P/B — actual SymPy 1.14.0 DPLL2, Python 3.13.5; nine SAT-premise/UNSAT-counterexample results | Propositional encoding of proposed observer/support/authority properties, not full theory or mechanised translation correctness; raw local Git hashes match persisted blobs |
| E25 | [Proposed successor](../01-semantics/specification/rc4.2-proposed-catalogue.json), blob `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0`; [rc4.2-proposed-regression-results.json](../01-semantics/qualification/rc4.2-proposed-regression-results.json), blob `4150c34ae5ad6c1b4ae632f2846a2567a91df2b2`; [rc4.2-proposed-structural-review.mjs](../01-semantics/qualification/rc4.2-proposed-structural-review.mjs), blob `cccf32096c164b7c663c7545ed52889b05e6a75d`; [rc4.2-proposed-qualification-matrix.json](../01-semantics/qualification/rc4.2-proposed-qualification-matrix.json), blob `33374455407a31264253d67e82d47644318e858b` | B/T/S — 67/67 legacy rerun, 16,491 counted cases; 8/8 structural checks; 30 × 51 = 1,530 review obligations | Proposed successor only; C51 full semantics, all class obligations, full theory and standards qualification open |
| E26 | [rc4.2-integrated-fragments.mjs](../01-semantics/qualification/rc4.2-integrated-fragments.mjs), blob `b07c4a53b61e4434850d1f761bac38bc8c82fc59`; [rc4.2-integrated-fragments-results.json](../01-semantics/qualification/rc4.2-integrated-fragments-results.json), blob `24be7487906483437e5a96dd0f1c3259285d4839` | B/T/P — 18/18, 271,979 counted cases; five concrete fixture types; 651 generated values; finite observation equivalence | E27 exposes and repairs Unicode gaps; R506–R508 open; not full theory |
| E27 | [rc4.2-integrated-fragments-unicode.mjs](../01-semantics/qualification/rc4.2-integrated-fragments-unicode.mjs), blob `016b6cacd6b2c821331bfad39e3249747dda136a`; [rc4.2-unicode-adversarial.mjs](../01-semantics/qualification/rc4.2-unicode-adversarial.mjs), blob `768f2bd1741448b54723d95884c6ab9c4dac72e7`; [rc4.2-integrated-fragments-unicode-results.json](../01-semantics/qualification/rc4.2-integrated-fragments-unicode-results.json), blob `c0d5cd703ac81c3073da46872dfbbbbc9e44c95b` | B/T/P — 21/21, 271,982 counted cases; two failing original Unicode probes preserved and repaired | Bounded value grammar, finite fixture ontology and observations; no unrestricted whole-model equivalence; not an independent assessor |
| E28 | [rc4.2-disclosure-closure.mjs](../01-semantics/qualification/rc4.2-disclosure-closure.mjs), blob `b711fe5f42f3c26e12cb6ae78f040738a8c6dc96`; [rc4.2-disclosure-closure-results.json](../01-semantics/qualification/rc4.2-disclosure-closure-results.json), blob `02e52f94b517379f7f73152c6c31915026695385` | B/T/P — 5/5, 344,578 counted cases; 512 facet masks, 129 states; independent subset oracle for greatest dependency-closed release set | Fixed synthetic dependency graph and independent authority assumption, not actual information-entailment or full C51 proof |
| E29 | [rc4.2-reexecuted-fragment-results.json](../01-semantics/qualification/rc4.2-reexecuted-fragment-results.json), blob `1e67ac90c4d472b0c93533808c3ccfa3e14fcb96` | B/T/S — unchanged E14/E17/E18/E21 functions re-executed against exact RC4.2: direct incidence witness, 37/37, 31/31, 18/18; 52/52 carrier requirements and 265/265 fields | Pinned original functions, scope limitations and E19 findings retained; not inherited evidence or full parent warrants |
| E30 | [rc4.2-obligation-disposition.json](../01-semantics/qualification/rc4.2-obligation-disposition.json), blob `f1a7cbd3db26bcc013b075a338d8406b60b0574e` | S/R — 51 formalization targets, 1,530 individual class dispositions (72 partial, 1,458 open, zero fully discharged); 52 parent proof obligations, three W3C clause crosswalks | No full formal translation, complete warrants, conformance, justified exclusions or independent review claimed |
| E31 | [rc4.2-shared-theory.mjs](../01-semantics/qualification/rc4.2-shared-theory.mjs), blob `d32e355a31495440daa6a5cd94034d9ce07c7f29`; [rc4.2-shared-theory-results.json](../01-semantics/qualification/rc4.2-shared-theory-results.json), blob `b3aebb2e695ba5429cab317f6fb418d0fc2816fd` | B/T/P — shared finite many-sorted profile, 1,179,648 worlds, 16/16 non-vacuous entailments, 320 admitted; 1,177,334 observer comparisons and 1,179,576 projection comparisons with zero mismatch | Explicit restricted signature; evidence represented by independent Boolean assumptions, one claim and policy. X04 label overstates its predicate; separate collision witness valid. |
| E32 | [rc4.2-shared-theory-exact-evidence.mjs](../01-semantics/qualification/rc4.2-shared-theory-exact-evidence.mjs), blob `130c29594e71a21872d022a6dbcfc88966efa8d2`; [rc4.2-shared-theory-exact-evidence-results.json](../01-semantics/qualification/rc4.2-shared-theory-exact-evidence-results.json), blob `919a2f8b8f198f5386ee4fb569917d0dd746dfb1` | B/T/P — shared theory refined with exact evidence and submitted key binding; 103,680 selected assignments, 10/10 non-vacuous implications, 84 admitted; 103,536 observer comparisons, no mismatch | Selected eight authority cases and read denied; no full theory; original evidence/coverage abstractions corrected only in refined profile |
| E33 | [rc4.2-many-sorted-representation.mjs](../01-semantics/qualification/rc4.2-many-sorted-representation.mjs), blob `7c0bb52dd90647325e90c9c1d6348b3019de1313`; [rc4.2-many-sorted-representation-results.json](../01-semantics/qualification/rc4.2-many-sorted-representation-results.json), blob `a25cf4d10d6f787734ff1e9a26cc8fe1c41a0f41` | B/T/P — finite many-sorted representation theorem, 12/12 checks, 203 counted cases; first-order satisfaction preserved and reflected by encode/decode conditional on exact structure | Author derivation, not checker-certified proof of translation or actual whole UIF projection; internal unrestricted representation not disclosure |
| E34 | [rc4.2-shared-theory.md](../01-semantics/qualification/rc4.2-shared-theory.md), blob `6011b0e3c6bf94a1aa630265bf221a5f0a575e8c` | R/P — explicit common semantic definitions, conditional derivations, parent-warrant scope and exact evidence pins | Full C01–C51 interpretation, all parent warrants, full C51 and independent review open |
| E35 | [Z3 SMT-LIB theory](../01-semantics/qualification/z3/shared.smt2), blob `995ee17921fd23fdd66283778065b57b464b77e5`; [native binding](../01-semantics/qualification/z3/z3_native.py), blob `07e7e17e01205fffd387b660f191358efb7a9b9b`; [runner](../01-semantics/qualification/z3/qualify.py), blob `6f3676766cea8126488dc8af50a625bf233d83e1`; [execution summary](../01-semantics/qualification/z3/execution-summary.json), blob `1094b982c72a4917f643689b2132bca2855472bd` | P/B — actual Z3 4.13.3.0, base SAT, 18/18 SAT-premise/UNSAT-counterexample queries, three false conjectures refuted | Restricted shared profile with symbolic integer time, two revisions/policies/partitions, one criterion/claim key and two disclosure facets. No independent proof certificate or full translation. Raw local result hash pinned; downloadable bundle retains witnesses and countermodels. |

Reproduce E11 by extracting the exact catalogue blob via Git and invoking `node ../01-semantics/qualification/rc4-finite-review.mjs <pinned-catalogue-file>` from this directory (Node.js 18+ as declared by the script). A new candidate requires a new evidence run. Record actual tool/version/environment when known; do not fabricate missing execution metadata.

## A01–A12 current gate register

| Gate | Property | Disposition |
|---|---|---|
| A01 | Vocabulary and type closure | Structural pass; current semantic requalification open |
| A02 | References including nested paths | E21 bounded typed paths including map key/value; full typed traversal open |
| A03 | Nonempty joint reference structure | E14 current direct incidence witness; nested and semantic validity open |
| A04 | Combined semantic satisfiability | E13 bounded joint RC4.1 fragment passed; E14 direct incidence SAT; full theory open |
| A05 | Ontological correctness | Corrections incorporated; complete type axioms/witnesses open |
| A06 | Logical consistency | E17 finite knowledge-monotonicity/stratification checks passed; full inference theory open |
| A07 | Assurance completeness | E21 bounded exact instance and applicability checks; full justification graph and assurance open |
| A08 | Requirement-specific warrants | E21 52/52 reconciled carrier mappings, 265/265 fields; parent warrants open |
| A09 | Adversarial qualification | E13/E14 selected mutations rejected; E15 gaps corrected in E17 finite fragment; six consistent alternative histories retained; full adversarial qualification open |
| A10 | Foundational theorems | E24 nine selected propositional SAT/UNSAT obligations; full theory and translation correctness open |
| A11 | Projection equivalence | E14 direct incidence round-trip and conditional inverse derivation; whole-model preservation open |
| A12 | Initial adversarial author acceptance | HOLD — RC4.1 not frozen; RC4.2 proposed only; expanded class reviews and parent warrants open |

## Ancillary artifact inventory and reproducibility policy

| Artifact class | Language-neutral required content | Current location / status |
|---|---|---|
| Normative catalogue | Canonical identities, definitions, fields, references, enum meanings, structures, constraints, operator signatures | RC4.1 catalogue |
| Interpretation/configuration | Meta axioms, value/domain/equality parameters, unit/time profile, finite frame, policy and classifier definitions | Catalogue structures and contracts; concrete configuration not implemented |
| Model/fixture data | Exact finite witness, independently fixed population, assumptions, bounds, counterexamples and mutations | Qualification result JSON and review sources |
| Proof obligation and warrants | Claim, exact premises, conclusion, method, scope, proof artifacts and result | A08/A10 files; complete warrants open |
| Source/version metadata | Git blob, commit, revision, upstream pins, artifact digests | Evidence ledger and source references |
| Qualification invocation | Runner, tool edition, arguments, input path/digest, environment, actual results | Review scripts; actual toolchain/environment pins not uniformly recorded; improve in next run |
| Provenance and acceptance | Author/verifier, recorded time, applicable view, authority, independence, limitations and disposition | Conceptual contracts; no accepted Phase 1 receipt |
| Later stage configuration | Language-independent semantic parameters plus selected toolchain-specific configuration, locks and manifests | Planned only |

Use a stable evidence ID and immutable exact source pin for each new result. Store machine-readable evidence in the owning phase directory and link here; preserve raw outputs and failed runs. Tools, languages and formats are replaceable qualified projections, not normative semantics. Configuration must be sufficient to reproduce the declared qualification scope. Missing ancillary artifacts are reported as missing, not inferred from a test pass.

## Next qualification and reporting

Extend E17 beyond the bounded C41/C44/C48 fragment; explicitly qualify remaining C42–C50 semantics (including C44/C48 full scope), establish a jointly satisfiable full static theory with non-vacuous concrete-type witnesses, qualify actual foundational requirement warrants and whole-model semantic projection equivalence. Update this register after each material result. R317/R411 remain open. No Phase 2 or subsequent implementation has begun.

### Reproduction notes for E13–E15

All three runs used exact candidate blob `96cf63f8cf488f2014f8699e4748f4c480988cea` in isolated JavaScript execution; exact engine version not exposed. E13 invoked the original unchanged qualification function without its Node filesystem/CLI wrapper. E14 used the persisted solver function; reproduce with `node ../01-semantics/qualification/rc4.1-incidence-solver.mjs <pinned-catalogue-file>`. E15 used targeted calls injected into the pinned previous qualification function; reproduce with `node ../01-semantics/qualification/rc4.1-oracle-adversarial.mjs <pinned-runner-file> <pinned-catalogue-file>`. These are author-side results, not independent acceptance receipts. R317/R411 and A12 remain HOLD. No Phase 2 implementation, merge or promotion authorised.

### Reproduction notes for E16–E17

E17 executed the persisted qualify function in isolated JavaScript against catalogue blob `96cf63f8cf488f2014f8699e4748f4c480988cea`; exact engine version unavailable. Reproduce via `node ../01-semantics/qualification/rc4.1-semantic-extension.mjs <pinned-catalogue-file>`. The 1,351 counted cases include repeated accounting over the same 512 assignment domain; not 1,351 unique model assignments. The selected journal, immutable feature payloads and target input are independently fixed synthetic fixtures, not external operational observations. E17 is a replacement fragment oracle, not a modification of the historical E13/E15 runners. Full model, actual 52 warrants, concrete-type population, whole-model equivalence and independent admission remain open. R317/R411/A12 HOLD.

### Reproduction notes for E18–E21

All runs use the pinned RC4.1 catalogue. E18 and E21 source and result files are listed above; E19 requires the E18 runner and catalogue; E20/E21 additionally use exact prior A08 warrants blob `ddd4d70b3347b00471e359a6dbc081065c78e13d`. Isolated JavaScript execution, engine version unavailable. E21 supersedes affected bounded predicates, not the normative catalogue. No full acceptance claim.

## Comprehensive qualification and proposed successor

The [RC4.1 class matrix](../01-semantics/qualification/rc4.1-comprehensive-qualification-matrix.json) registers 30 review classes across all 50 contracts. The [RC4.2 proposed matrix](../01-semantics/qualification/rc4.2-proposed-qualification-matrix.json) includes C51, giving 1,530 review obligations. These are classifications requiring applicability review and scoped discharge, not completed tests. Full acceptance requires explicit independently justified exclusions, non-vacuous joint semantic witnesses, all actual parent warrants, whole-model projection equivalence, closed normative findings, and reproducible evidence. Standards references establish scope for comparison only; full normative clause texts and applicable conformance evidence are required before a conformance claim. Phase 1 defensive security and disclosure qualification is mathematical; live authorised penetration, runtime side-channel, operational stress and deployment tests belong to later refinement.

R501–R505 are incorporated in the separate proposed RC4.2 successor (51 contracts, 59 structures, 59 primitives, 410 enumeration members; unchanged 97 record families and 656 fields). C51 defines an abstract observer-scoped disclosure relation, exact DisclosureFrame and nine disclosure facets. R501 priority, R502 support knownness, R504 digest identity and R505 stale feature/quantifier wording are corrected in that proposal. R503 complete observer equivalence remains unproved. RC4.1 catalogue blob remains unchanged and no candidate is accepted or frozen. The proposed successor must be explicitly selected for full requalification; earlier evidence is retained by exact pin, not inherited automatically.

Reproduce E24 using the persisted Python source with SymPy 1.14.0; E25 uses the prior finite Node runner and separate structural review source against the proposed candidate. E22/E25 were executed in isolated JavaScript; exact engine version unavailable. No phase 2 work, merge or production promotion authorised. R317/R411/A12 remain HOLD.

## RC4.2 qualification progression — 12 December 2026

The exact proposed RC4.2 blob `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0` is the active author qualification target, as directed by the user's continuation of all eight obligations. RC4.1 remains retained by its prior pin. No normative content changed. E26–E30 add actual bounded executions, corrected Unicode projection, finite disclosure dependency closure, exact successor re-execution, and individual review dispositions. Counts are counted cases, not independent proofs or unique global model assignments. E26 is superseded for Unicode handling by E27; earlier evidence remains immutable.

Outstanding author findings: R506 PolicyDecision binding metadata includes derived outcomes on PolicyRule.decision despite the declared permit/deny restriction (proposed reconciliation: identify permit/deny as declared effects, notApplicable/indeterminate only as derived decision values; review all other bindings). R507 ValueDomain.collection summary omits bag (proposed reconciliation: list, set, bag or map as dictated by ValueSort; absent for noncollection sorts). R508 requires explicit typed observation and release-dependency semantics, full information entailment/derived release interpretation and trusted scope binding. E28 provides a conditional finite conservative release-closure interpretation, not resolution of R508. These are author findings, not yet normative corrections or independently accepted dispositions.

E30 has individual dispositions, not individual completed qualifications. 72 entries have related scoped evidence; 1,458 lack assigned sufficient evidence; all 1,530 remain open for final discharge. W3C OWL 2 Direct Semantics §2.3.1 and §3, SHACL §3.4–3.6, and PROV-DM/PROV-CONSTRAINTS have partial clause correspondence; full mapped conformance remains open. Other standards require full normative texts and applicable clause review. No external independent acceptance receipt was obtained. All 52 parent warrants remain open despite carrier checks. The concrete type fixtures do not prove all concrete TypeDefinitions satisfiable; E27 projection is a selected recursive value algebra, not whole-model semantic projection. Full 51-contract theory, joint satisfiability, all warrants, projection, disclosure, class obligations, standards and independent review remain acceptance blockers. R317/R411/A12 HOLD; no freeze, merge or Phase 2.

## Shared theory qualification — 12 December 2026

E31–E34 are a substantive integration of a selected finite profile over common scoped identities, history selection, support, assessment, coverage, authority, acceptance, internal projection and observer outputs. E32 refines exact evidence and independently enumerates submitted instance keys, rather than generating candidate coverage from trusted expected keys. E33 establishes a conditional general finite many-sorted representation lemma: both inverse laws on its declared representation domain, with first-order satisfaction preserved and reflected by induction on terms/formulas. E34 records precise shared definitions, proof boundary and warrant scope. No aggregate count constitutes unique full catalogue models; no author proof is called independently machine-checked. E31 source and E32 source independently executable against pinned catalogue; E33 uses the exact E32 result witness. Exact normative catalogue unchanged. R506–R508, R317/R411 and all 52 parent warrants remain open. Whole catalogue interpretation, projection and information-flow correspondence remain unproved; 1,530 class review obligations not fully discharged. No independent assessor acceptance. Phase 1 HOLD, no freeze, merge or later phase.

## Native Z3 qualification — 12 December 2026

E35 uses the installed native Debian libz3-4 4.13.3-1 through a Python 3.13.5 ctypes binding. Download of z3-solver from PyPI failed due to DNS/network restriction; the actual native solver executed the SMT-LIB theory. Reproduce from the qualification/z3 directory using `python qualify.py` on a compatible installed Z3 native library. All three source blobs were read back and matched the locally executed source Git hashes. Raw execution results JSON SHA-256 `bdf91c7d1243f65807c259aa3a66270e381c8034caf29610983ac714c156b872` retained locally in the delivered bundle; summary committed, not raw JSON. Base SAT and all 18 obligations have satisfiable premises and UNSAT counterexample queries; X01–X03 have actual SAT countermodels. Solver version and exact query definitions recorded. Symbolic integer time is unbounded but revision population, validity endpoints, score domain, assurance and observer interface are restricted. Evidence fit and replacement authorization still depend on fixed synthetic assumptions; exact evidence recording eligibility, full grant chain, arbitrary journal/population closure and full nine-facet disclosure interpretation require further formalization. E35 is not an independently checked proof certificate or a full C01–C51 translation. No parent warrant automatically discharged. Phase 1 HOLD; R317/R411 and R506–R508 remain open; no freeze, merge or Phase 2 authority.
