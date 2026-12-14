# UIF Phase 0 and Phase 1 • D22

**One common witness and one conditional theorem now cover all 53 parent mappings and 51 contract fragments.** This is evidence for R317 and R411. Full normative entailment and independent acceptance remain open. The approved Phase 0 inventory handoff is complete. The Phase 1 freeze and both standards qualifications remain on HOLD.

[Approved requirements, falsifiers and Lean mappings](crosswalk.csv) · [Contract text and exact boundaries](catalogue.csv) · [17 findings with minimum action and separability](actions.csv) · [Test ledger](evidence.csv) · [69 named results](roots.tsv) · [Project receipt](standards.log) · [D21 and earlier sources](prior.zip)

## Result and boundaries

[Spine](Spine.lean) binds an independently held file to a submitted offer with the same criterion index. The selected file must occur in the held population and its offer must occur in the submitted population. The common background supplies the original typed business model, five other contract families and their shared snapshot, grant and request. The approval gate supplies the exercise, raw evidence and sealed history. Spine.reconstitute derives the record facts, assurance, temporal validity and coverage. It overwrites any supplied assurance and temporal models with the assembled records. No positive verdict for either family is an input. Common.Valid and the five static families are still premises.

[Crosswalk](Crosswalk.lean) maps the 46 additional parent requirements to [semantics](RefineSem.lean), [mutation](RefineMut.lean), [reconstruction](RefineRoom.lean), [delivery](RefineDel.lean), [governance](RefineGov.lean) and [operations](RefineOps.lean). The [seven D21 implications](scope.csv) remain attached to the same decision. The mapping is regenerated from pinned rows. Lean checks the exact ordering against Catalogue.parents. The 52 original requirements plus P0-DISC-001 retain 232 governing and 15 supporting links. Supporting links never substitute for governing links.

[Refinement.combined](Refinement.lean) constructs a qualifying case and rules out any case satisfying the stated premises while violating the scoped result. For each parent it supplies the earlier business predicate, its governing contract fragments and its indexed refinement. The same case yields a requirement and a control with current approval. For every demand the executable effective test agrees with a passed assessment and positive census. A verified evidence identifier is tracked to the assessment history and a reachable reference in the typed graph. The background is required separately. Running the executable gate alone cannot certify arbitrary static inputs.

### What actually blocks acceptance

* **R317 and R411.** The common witness removes the need to assume separately passing assurance and temporal models. Compare each remaining exact clause with the Boundary column of catalogue.csv and the applicable parent scope, establish translations for the required projections and qualify the source premises. The mapping of English requirements to Lean remains a review decision. The current result proves scoped implications. It does not count as 53 full discharges. For instance the reconstruction model uses two leases and two adapter variants, and the approval witness uses two active criteria for one claim. A full model of every permitted cardinality and interpretation has not been established.
* **P0-R10 and R508 share one check.** Confirm the independently selected authority and alternatives, and the binding of approved visible outcome text. Readback recovers the existing approvalToProceed field exactly under authority. A positive result at the same cut entails the scoped proof in the presence of the static background. Restricted readers and compliance observers do not see the changed approval bit when the other authorised outputs stay fixed. The confidential roster example distinguishes internal decisions with the same signatures. No approved public output breach has been established. No speculative product has been added to the gate.
* **P0-R12, R506 and R507.** The four detached wording edits in D17 can be reviewed independently against the candidate. The inventory has all three owner choices closed. No formal duties have been moved to Phase 0.
* **No additional gate for the controls.** Refinement.alreadyExcluded proves an absent delivery admission violates existing promotion rules even where a narrower exercise passes. Refinement.independent exhibits a common model with conflicting review targets. Refinement.qualified proves the existing migration still has to pin both editions, be lossless and requalified, and name the assessor. Requiring all review records to agree is a stronger profile choice. Duplicate-grant, orphan-edge and other strengthened checks are review evidence for this profile. They are not new business requirements.
* **Independent review.** The 51 contracts, 35 operators and 52 original requirements retain three definitive reuse dispositions among 2,234 entries and 13 held decisions. The 1,530 test cells at the pin have 72 partial and 1,458 open without assigned evidence. No official promotions. Authoritative registers, completeness, authentic observations, independent approvals, proof verification and the exact implementation bindings are not supplied by these synthetic witnesses. Greenfield qualification does not require production history.

## Replay

Use Linux x86-64, Bash, GNU coreutils, Git, diff, unzip, Python 3.12.3, Lean 4.36.0 with leanexport and leanchecker from 611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9, and Z3 CLI 4.13.3 from z3-solver 4.13.3.0. CLI SHA-256 is 1cc0766515f49af2b79d2243685f496814b0feb9ceab28744cfecdbf7c5f5d9c. In the extracted directory run

```bash
python3 -m pip install --target .solver z3-solver==4.13.3.0
export PATH="$PWD/.solver/bin:$PATH"
bash replay.sh --verify
bash replay.sh
```

The integrity check regenerates tables and Lean dispatch. The default replay strictly compiles D16 through D22, checks earlier pins and compares generated receipts. Optional --chain for older execution is outside this run. D22 exports 69 named theorems, lemmas and controls plus seven primitive declarations for leanchecker --from-export. [Axiom audit](axioms.log) permits only propext, Quot.sound and Classical.choice. The [solver](solver.py) tests 4,096 combinations of the twelve [input changes](Emit.lean) with five comparisons each. Admission passes in 512, the six profile checks jointly pass in 64, both pass in eight, the maker has access in 1,024 and can read a positive answer in two. Eight further projections yield three SAT and five UNSAT. C41 definitions are SAT and the counterexample is UNSAT. These are bounded executable comparisons. Some mutations violate the static premises.

The separate project entry point calls docs/semantic-authority/01-semantics/qualification/reuse/run.sh on the pinned snapshot and compares the 27 outputs and three receipt mutation checks. Install its separate Python API while keeping the 4.13.3 CLI and native solver first.

```bash
python3 -m venv .checks
.checks/bin/python -m pip install pyshacl==0.30.1 rdflib==7.2.1 owlrl==7.1.4 z3-solver==5.5.0.0
export PATH="$PWD/.solver/bin:$PWD/.checks/bin:$PATH"
bash replay-standards.sh
```

The D21 SHA-256 is 2e64fb582a6cbc9b78497b548781f1dbe2bd7f30516864d661ab1e8c16feef37. Pinned maldous/uif develop 86eb5569a7378fd5192e9d7a81d58f6b9e0c2be8, feature/semantic-reuse-qualification e781ec596395a9ac737df79540db9d01366762a2, RC4.2 Git blob 5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0. Historical 581110904a6729b3fbabad79397a3d2408fe5a6d is supported by its receipt and content pins. Its Git object was unavailable. An exact Linear issue binding this work to maldous/uif, repository scope and a current exclusive writer claim is unverified. No shared or production changes. A12 acceptance remains independent.
