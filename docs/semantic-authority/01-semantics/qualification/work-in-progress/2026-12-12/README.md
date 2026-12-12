# UIF Phase 1: source-only work-in-progress checkpoint

This checkpoint preserves detached mathematical work separately from the active Phase 1 catalogue and qualification ledger. Files retain earlier internal names where changing them would alter source hashes or proof imports. Under the current programme, this is **Phase 1 proof work**, not Phase 0 requirements or Phase 2 schema. These are not accepted warrants, a new CI gate, or production changes.

| Source group | What is preserved |
|---|---|
| `joined-decision` | Exact synthetic joint decision, closed observation population, and counterexamples to evidence or premise substitution. |
| `shared-denotation` | Scoped common expression interpretation and decoded field correspondence fixtures. |
| `protected-journal-composition` | Three-journal composition and exact compatible middle-view witnesses. |
| `scoped-requirement-warrants` | Scoped SEM-002 and SEM-003 candidates and their exact qualification dependencies. |
| `finite-quantifiers` | Scoped finite quantified model, source-bound query generator, and certificate verification entry point. |

The [source manifest](source-manifest.json) records SHA-256, import order and entry modules for five isolated groups. It captures source only: no keys, production records, local paths, build objects, or temporary logs. Some pieces had fresh kernel replay in their original isolated builds; this checkpoint does not extend the scope of those results. The three new C51 legs (catalogue-derived authority, joint releases, and view correspondence) are in progress, not incorporated or qualified by this source snapshot.

For an offline reproduction, use the checked manifest with Lean 4.36.0: build one group at a time in a fresh output directory, in the listed import order; then use `leanchecker --fresh` for its listed entry modules. The active [disclosure handoff](../../disclosure-transcript-handoff.md) tracks the newly completed transcript result and the remaining C51 proof.
