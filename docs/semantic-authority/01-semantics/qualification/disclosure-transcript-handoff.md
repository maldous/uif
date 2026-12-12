# Phase 1 disclosure: combined and adaptive views

**Origin:** [P0-DISC-001](../../00-program/requirements.md#p0-disc-001-observer-scoped-disclosure), Phase 0 requirement revision `6770aac1` (requirements blob `bdc24c6898c68fd5939ec5029662cbf9c94f3acc`). [Scope scenarios D01–D03](../../00-program/scope-review.md) provide the business tests and the NDR-112/NDR-128 trace. The exact semantic target is C51 in [RC4.2](../specification/rc4.2-proposed-catalogue.json), blob `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0`.

## Verified model slice

Eight Lean statements passed strict compilation, axiom allowlist review and fresh kernel replay.

[DisclosureTranscript.lean](lean/DisclosureTranscript.lean) builds on the existing fixed-interface denotation and joint information theorem. It generalises the observation to any finite public round budget and any strategy whose decisions to switch views, select slots or stop are functions only of already-published history. Given the same trusted observation rules, the same exact authorised releases and equal authorised information, the whole transcript is equal. Any fact determined from that transcript is therefore determined by the authorised information. An example runs both views and does not distinguish the presence of a withheld case.

The synthetic negative control demonstrates why separate reviews are insufficient: neither of two views determines a hidden Boolean alone; their pair always determines it. Equal fits to the two separate individual tests are not evidence of a safe combination.

| Phase 0 case | Phase 1 result at this revision | Remaining work |
|---|---|---|
| D01: withheld existence | Checked for a two-view synthetic fixture; general theorem holds under its common authority and observation assumptions. | Establish those assumptions from the catalogue and the independent admissible-state population, including errors and metadata. |
| D02: exact aggregate release | Existing exact release equality is an assumption of the transcript theorem. | Prove the intended scope of each aggregate release, including interactions among separately approved releases and no implied release of underlying records. |
| D03: human and machine views | Channel switches and public-history-dependent queries are modelled; a joint counterexample rules out reviewing each view alone. | Prove the actual views and their query inventories refine the shared observation model, without reading hidden facts outside it. |

Phase 1 acceptance remains open. This slice does not instantiate the entire catalogue or prove how authorisation, scope and admissible states are independently determined. It does not establish time/resource/transport side-channel guarantees or any Phase 2 encoding. For the critical path, bind the observer, exact release, effective cut and admissible population independently of the candidate, then prove that the concrete view and query-selection rules refine this evidence. Retain a negative control for filters, errors or output length that depend on hidden state.

## Reproduction

Run from a clean temporary working directory with Lean 4.36.0 and the three source files listed below. Set `LEAN_PATH` to that directory (plus the standard toolchain library through Lean), build in this order with `lean -DwarningAsError=true -o <module>.olean <module>.lean`, then run `leanchecker --fresh DisclosureTranscript`.

- `DisclosureDenotation.lean`, source blob `2c09df8fdacfab820376cced248bb99014ef9f3a`
- `DisclosureInformation.lean`, source blob `e44ee8f2daedae58e486b88e41ba9efefcce3710`
- `DisclosureTranscript.lean`, source and proof receipts recorded in [the execution record](lean/disclosure-transcript-execution.json)
