# Phase 0 and Phase 1 proof checkpoint • 14 December 2026

**Suspended at the owner's request.** D22 is the last jointly replayed result. No automatic continuation. Phase 0 requirements handoff is complete for the approved inventory. Phase 1 freeze, both standards qualifications and independent acceptance remain on hold. No change to the canonical candidate or official ledger.

## Resume here

* [D22 replay and boundaries](D22/README.md) covers 53 parent mappings, 51 scoped contract fragments, 232 governing links and 15 supporting links. [Source mapping](D22/crosswalk.csv) and [17 findings](D22/actions.csv) identify the approved claim, failure case and residual review. The static premises and selected proof profile are explicit in [Spine](D22/Spine.lean) and [Refinement](D22/Refinement.lean).
* D22 includes 69 kernel-checked named results, including lemmas and controls. All 4,096 bounded comparisons of five outputs matched Z3. C41 definitions were satisfiable and the counterexample was unsatisfiable. The separate project runner verified 27 outputs and rejected three receipt mutations. No full normative coverage or enterprise attestation follows from these checks.
* [D22/prior.zip](D22/prior.zip) preserves the exact D21 archive including all earlier replay inputs recursively. The default replay rebuilds D16 through D22 and checks earlier pins. The SHA-256 of the portable D22 archive is `1c9559ce1a30fd432393c4090f18cf5674a52567eda97e84942329048dabf3b7`. Its source is unpacked here. Use D22/pack.py in a clean copy to package it.
* This isolated archival branch starts at develop `86eb5569a7378fd5192e9d7a81d58f6b9e0c2be8`. The proof targets the pinned standards snapshot `e781ec596395a9ac737df79540db9d01366762a2` and RC4.2 Git blob `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0` carried in the inputs. There is no integration of the divergent feature branches. Verify the issue, repository scope and exclusive claim before work on the shared target.
* When resumed, first reconcile the canonical candidate and independent custody. Complete the [D23 work in progress](D23/README.md) for the approved observation boundary. Resolve the remaining R317 and R411 clauses and translations using this same case. Keep A12 independent.

With the [pinned tools and separate solver versions](D22/README.md#replay) installed, run from this directory

```bash
sha256sum -c SHA256SUMS
cd D22
bash replay.sh --verify
bash replay.sh
bash replay-standards.sh
```

The D23 drafts are intentionally outside these commands.
