# Second review of reuse claims

Independent source comparison against commit `21fd6de9467c75175910588e26101cc3ee13f55c` and proposed catalogue blob `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0`. This review examines what follows from the definitions. Machine execution status is recorded in the replay results.

## Reduction boundaries

| Module and source | Attempted counterexample | Disposition |
|---|---|---|
| Reduction, C42 and C48 | A supplied logical ID differs from the subject ID. Dropping that field before validation makes an invalid input indistinguishable from a valid one. Monotone and non-monotone dependencies both have a false absence bit. | The two redundant coordinates are derivable on the graph of the given equations. Keep the full scoped subject and dependency kind. Validate the raw input first. The 12 statements do not prove universal existence of a valid business transaction or justify changing a signed payload or its digest. |
| Reduction, C20 and C33 | Two declarations reference each other and neither is admitted separately. The pair can be reference-closed while both have invalid authority, or the same pair could represent a prohibited inheritance cycle. | The atomic lemma is an equivalence for a prior closed set, fixed reference relation and additive batch. The two-node example is nonempty. Deletion, changed dependencies, concurrency, permission and proof-graph acyclicity need distinct checks. |
| GovernanceMappings, SACM and C25 | Erasing the counter flag identifies a support with its rebuttal. A table containing a source but no labelled target drops that row on decode. A theory with no model entails any conclusion by universal implication alone. | Restrict the tables to matching key populations, with one target and nonempty typed sources per link. Keep polarity. The countermodel test requires a separate model of the premises. This does not identify the valid premises, prove that the eligibility population is complete or verify a deductive certificate. |
| Four, C18, C31 and C48 | With conflict B, the designated-value test passes while positive-only qualification fails. With neither N, both bits are false even though evaluation may have completed. A failed evaluation has a different status. | Adopt the mathematical algebra as a scoped candidate. Derive the qualification predicate from positive designatedness and absence of negative designatedness. Retain independent completion status. The minimality argument needs both polarity observations. A single pass/fail query can collapse four values. |
| Business, C38 and C47 | One permitting and one inapplicable clause produce different results when an independently required population includes both clauses. | One combiner suffices for two names only under the applicable-rule reading and decision-only observation. Keep both policy declarations observable pending an independently selected business interpretation. No result follows for the priority combiner or a complete external policy language. |

### External source checks

[OMG SACM 2.3](https://www.omg.org/spec/SACM/2.3/PDF), §§11.13 and 11.15, supports a Boolean counter flag, one target, one or more sources and optional reasoning. The evidence-specific constraint requires the exact ArtifactReference type. Claim targets and no reasoning are restrictions of this projection. The proof abstracts away the actual metamodel type check, membership in a package, assertion status and evidence validity. The predicate carrier also allows infinite source sets, so finite exchange requires an additional domain restriction. The graph correspondence alone cannot justify a verdict.

[Truth Values, Summer 2026](https://plato.stanford.edu/archives/sum2026/entries/truth-values/), §§2.2 and 3.1, gives the B4 matrix and its bilattice interpretation. I compared the published table with the two-bit interpretation for all four negations, 16 conjunctions and 16 disjunctions. All 36 entries agreed. The article is a research reference. The strict acceptance rule is a separate profile. Interpreting it as a replacement for designatedness throughout a logic changes consequence. For example, p and its negation can be jointly designated at B with q false. If both premises were required to pass positive-only qualification, they could never pass together. A careless universal-implication test could then accept q vacuously.

## Contract map challenges

The initial map SHA-256 `a7c9adaa09b29db02c1d7aa7a9049e603dbf0ce1b7b541e1ee99a28faf9f81b4` listed all 51 catalogue contracts in order. Its 153 source links resolved by name to 45 distinct labels. The initial research inputs contained two separate Stratified Datalog references from Duke and RWTH Aachen. Keep them independently addressable. A name match proves no clause equivalence.

* **C06** requires a binding occurrence key. Two repeated bindings of one participant in an unordered role can otherwise collapse. Order positions only within each ordered role.
* **C07** requires the machine in the snapshot key and an observation instant for observed states. Two machines on the same subject and dimension can otherwise overwrite one another.
* **C18** requires both support arguments to be named. For (p,n) and (q,m), conjunction yields (p∧q,n∨m).
* **C21** permits declared ancestry to imply extension inclusion. The converse is unproved. Unrelated types with one shared occupant can have equal extensions while no inheritance edge exists.
* **C39** requires an explicit decision on unknown completions that produce incompatible facts. Silently discarding those completions can manufacture a unique pass. For example, a known passing predicate and an unknown failing predicate yield a possible conflict. The conflict branch must remain visible.
* **C45** treats expectedControls as derived navigation. It cannot supply its own independent control population.
* **C50** needs visible, authorised, same-key, strictly later replacements at or after their explicit effective boundary. A replacement posted today with effect tomorrow cannot displace today's result yet.

The independent verdict is limited to the stated fragments. Full business correspondence, universal standards sufficiency and the necessity of original constructs remain unresolved.

## Recheck after correction

At map SHA-256 `06bbfde5cdf9dce75be7d8886ca0836e3d4eb51c2b66da4bf6f6ad4cfcc64cfa`, the seven challenged entries included the missing distinctions or made them explicit hypotheses. A residual C07 qualification condition is to retain the observation instant as a required attribute for observed snapshots. If the instant is instead part of the sole uniqueness key, two different instants can bypass uniqueness on the original seven coordinates. Require uniqueness on the original key.

I independently enumerated C39 by a second method. For each template, index every complete Boolean assignment by a bit mask. Mark each incompatible assignment separately, otherwise evaluate the ordered classifier. For each known-input mask and each subset of it representing established true facts, collect every complete assignment whose intersection with the mask equals the subset. Compare the outcome set before and after deleting incompatible completions. Already conflicting inputs return uncertainty in either version. A distinction occurs exactly when the collection contains an incompatible outcome and a single distinct ordinary label other than uncertainty. The following results match the supplied lifecycle runner.

| Template | Four-state input tuples | Changed results | Changed to passed, healthy or compliant |
|---|---:|---:|---:|
| Qualification | 256 | 20 | 7 |
| Deployment | 1,024 | 73 | 0 |
| Health | 1,024 | 83 | 27 |
| Resource | 4,096 | 182 | 0 |
| Compliance | 1,024 | 73 | 15 |
| Total | 7,424 | 431 | 49 |

These counts concern synthetic assignments without additional domain restrictions. Neither frequencies of real outcomes nor the intended rule can be inferred from the counts. Selecting the completion rule is an explicit Phase 0 question.

## Final remediation and scope

The C07 forward map now explicitly makes observation time an attribute while requiring uniqueness on the seven original coordinates. The first integrated query qualified an evidence relationship through one source. A reviewer supplied a two-source counterexample. Integration.lean now proves separate equivalences for that rule and the all-source variant. The independently authored check_integration.py tests the final pinned Lean source and records the 120 and 40 directional differences. This corrects the scope of the query. Selecting a business rule remains open.

The mapping register also distinguishes direct warrant links from illustrative parent paths. C09 now links the signed evidence graph theorems, C17 and C25 link the non-vacuity criterion, and no direct C45 proof is credited to the signed relationship model. Legacy solver verification rejects missing suites and mismatched source hashes.
