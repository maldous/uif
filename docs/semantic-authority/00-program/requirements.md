# Phase 0 requirements baseline

**Disposition:** 52 RC4.2 candidate requirements inventoried and traced, plus the explicitly approved Phase 0 disclosure requirement below. This does not qualify or admit RC4.2, its warrants or any schema. It does not establish that the catalogue can represent every future domain.

## Scope and source

The register describes required capabilities rather than choosing a surface language, schema, proof engine, provider or runtime. The claims and negative cases are grounded in the existing candidate; the ordinary-language scenarios below are illustrative, not new normative requirements. For each requirement, the Phase 1 handoff identifies a starting point for formalisation, not an exhaustive set of premises.

- [RC4.2 candidate catalogue](../01-semantics/specification/rc4.2-proposed-catalogue.json), blob `5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0`: requirement identifiers, labels and broad contract reachability.
- [RC4.2 warrant disposition](../01-semantics/qualification/rc4.2-obligation-disposition.json), blob `f1a7cbd3db26bcc013b075a338d8406b60b0574e`: source claims, counterexamples and proposed governing contracts.
- [E67 coverage register](../01-semantics/qualification/e67-normative-coverage-register.json), blob `b6d900bd389ca69b4d10a629bc059f6110375ef5`: separate Phase 1 warrant status. An open warrant does not mean the requirement is absent.

## P0-DISC-001: Observer-scoped disclosure

**Phase 0 requirement, approved 12 December 2026.** UIF must distinguish what is true internally from what each observer is authorised to learn for the action and scope in question. Across human and machine views, information that the observer is not authorised to learn must not change what they can observe or infer. This includes existence, identity, content, status, counts, provenance, relationships, metadata and derived results. An unknown, missing, conflicting or incomplete permission does not authorise release. A withheld result is not evidence of absence.

A specifically and independently authorised release may reveal the exact fact or aggregate covered by that permission. It does not by itself release underlying records, identities, unrelated metadata or other results. The combined visible outputs still must not disclose additional withheld facts.

**Business checks:** With no relevant release permission, adding a confidential record must not change the observer's visible count, status or result. If the exact count is authorised, the count may change, but the record's identity and other unauthorised details must remain withheld. See [cases D01–D03](scope-review.md#phase-0-scope-review-distinctions-uif-must-preserve).

**Phase 1 handoff:** Formalise and prove the observation boundary, exact authorised releases, and preservation across derived results and human and machine views under C51. The organisational links are NDR-112 and NDR-128. Proof status: open. This requirement selects no schema, language or runtime mechanism and makes no claim about implementation channels.

## Requirements and falsifiers

### SEM: Meaning and identity

Preserve distinctions so different readers draw the same conclusion from the same information.

| ID and intent | Required capability | What must not count as success | Phase 1 starting points |
|---|---|---|---|
| **SEM-001** Canonical identity | Every record revision has stable logical identity, exact edition and declaring namespace; locators never substitute for identity. | Two distinct revisions of the same logical subject must not collapse; one logical identity cannot be independently assigned two meanings. | C01, C02 |
| **SEM-002** Typed/cardinal attributes | Feature domains, applicability and both bounds are expressible; reference values identify their exact permitted type. | An absent mandatory attribute or out-of-domain value is rejected, not coerced. | C03, C04, C05 |
| **SEM-003** N-ary roles | Relation identity, role identity, participant type and order are preserved jointly. | Distinct populations of ternary relations must remain distinguishable even if all three labelled pair projections are identical. | C05, C06, C20 |
| **SEM-004** Definitions/assertions/observations | Definition, assertion and observation are separately typed; provenance and contextual pinning prevent conflation. | A claim about a subject cannot by itself redefine the subject or constitute a measured observation. | C01, C06, C15 |
| **SEM-005** Unknown/false/conflict/inapplicable | Absence, unknown, false, conflict, invalidity and inapplicability remain distinct; only supported and uncontradicted truth can qualify. | No evidence does not become false; conflicting support does not qualify. | C03, C18 |
| **SEM-006** Versioned extensions | Package imports pin exact editions and compatibility/extension boundaries are explicit. | An extension may not change a prior term's meaning without qualified migration. | C01, C14, C16 |
| **SEM-007** Deterministic compilation | Inputs, interpretation and package editions can be pinned; deterministic compilation requires same canonical output for equivalent inputs. | Equivalent input permutations must not change canonical identity; differing pinned inputs must be distinguished. | C01, C02, C12 |
| **SEM-008** Deterministic inference | Rules have typed interpretation, finite input/completeness scope, stratum and budget; inference is not mutation. | An incomplete dataset cannot justify negation by absence; cyclic unsupported conclusions must not qualify. | C08, C18 |
| **SEM-009** Completeness | Completeness is a scoped, time-bound attestation with explicit coverage and evidence. | Omitting a known conflicting assessment cannot turn a closed population into a pass. | C08, C17 |
| **SEM-010** Historical reconstruction | Exact revision membership and context survive later changes or retirement. | A historical reference cannot resolve silently to the latest revision. | C02, C15, C20 |

### MUT: Change and commitment

Change may be proposed, authorised, committed and observed; those are not interchangeable facts.

| ID and intent | Required capability | What must not count as success | Phase 1 starting points |
|---|---|---|---|
| **MUT-001** Defined transformations | A transformation declares subject type, source, target, action and intended effect independently of a particular execution. | An undefined transformation cannot authorise a write. | C08, C10 |
| **MUT-002** Preconditions/outcomes/invariants | Preconditions, invariants and outcomes are explicit; state dimension membership constrains transitions. | A transition to a state in another dimension or a change violating an invariant cannot commit. | C07, C10, C19 |
| **MUT-003** Independent authority after bootstrap | After bootstrap an admission must bind prior authority, exact profile, independent assessor and trust root; seed scope is bounded. | A candidate grant or broadening of a seed grant cannot confer admission authority. | C08, C13, C17 |
| **MUT-004** Reject stale/conflicting/unauthorised writes | Mutation has expected baseline, protected read sets/predicates, write intent, fencing and exact authority. | Concurrent stale or unauthorised write sets cannot both be admitted where they conflict. | C10, C11 |
| **MUT-005** Authoritative receipts | Receipt identifies attempt, commit disposition, before/after baseline, admitted revisions and detached integrity. | A rejected or unsettled operation cannot manufacture a successful commit receipt. | C02, C10 |
| **MUT-006** External execution separation | Semantic commitment and external effect outcome are distinct and independently recorded. | An unknown external effect cannot be equated with a successful semantic commit. | C10 |
| **MUT-007** Recovery/compensation | Recovery retains original operation/attempt, bounded retry policy, compensation link and known accepted baseline. | Uncertain effect cannot be retried as if absent; compensation does not erase original outcome. | C10, C13 |
| **MUT-008** Prohibit self-approval | No candidate chooses its own profile, trust root or authority; bootstrap exception is fixed outside the candidate. | Candidate-selected profile or delegated bootstrap authority is rejected. | C13, C17 |

### WR: Independent reconstruction

An isolated reconstruction must be explainable from its own declared inputs without inheriting deployed state.

| ID and intent | Required capability | What must not count as success | Phase 1 starting points |
|---|---|---|---|
| **WR-001** Clean host | A reconstruction pins baseline, environment profile, entrypoint and complete input set. | A required tool or configuration absent from the closed input set blocks acceptance. | C12, C13 |
| **WR-002** No prior deployment dependency | Transitive mandatory artifact dependencies must be covered without undeclared deployed state. | A hidden pre-existing deployment dependency cannot count as a complete bootstrap. | C12 |
| **WR-003** Pinned dependencies | Artifacts have immutable digest and exact dependency references; locators are not authority. | Changed content at same locator is not the same pinned artifact. | C02, C12, C20 |
| **WR-004** Default isolation | Environment and scope have explicit isolation and applicable cross-scope access contracts. | Scope overlap or containment alone does not permit access. | C04, C12, C20 |
| **WR-005** No production secrets/unapproved data | Data policies and authority express approved data use without storing raw secret values. | A synthetic environment cannot be qualified with disallowed production data or secret contents. | C08, C12 |
| **WR-006** Multiple adapters | Adapter capabilities and implementation mappings are explicit and provider-neutral. | A second conforming implementation must not require redefining the kernel. | C12, C16 |
| **WR-007** Fidelity evidence | Fidelity requires exact profile, preserved properties, deviations and applicable evidence. | A label or integrity alone cannot qualify fidelity. | C09, C12, C17 |
| **WR-008** Disposable zero standby | Lease and capacity contract allows finite allocation and teardown without assuming a permanent worker. | Overlapping allocations beyond capacity or unbounded resource retention do not qualify. | C11, C12 |
| **WR-009** Evidence retained at teardown | Teardown and historical retention are independently represented; evidence remains exact and verifiable. | Deleting an artifact must not silently leave a retained reference unresolved. | C09, C12, C20 |
| **WR-010** Reconstruct UIF itself | UIF's own baseline can be the subject of reconstruction, acceptance and recovery without prior deployment. | A candidate cannot rely on its own unadmitted execution authority to bootstrap itself. | C02, C12, C13 |

### DEL: Delivery and evidence reuse

Work, the source it addresses and the evidence it generates must remain linked without double counting.

| ID and intent | Required capability | What must not count as success | Phase 1 starting points |
|---|---|---|---|
| **DEL-001** Derive obligations | A derived obligation retains typed origin, target, baseline and stable key. | Duplicate or untraceable work cannot satisfy distinct normative obligations. | C08, C09, C14 |
| **DEL-002** Measurable criteria | Criteria are typed predicates, owned by obligation and optionally exact reusable specification; procedure and applicability pinned. | A missing or incorrectly instantiated mandatory criterion prevents qualification. | C09, C17 |
| **DEL-003** Stable external issue mapping | Stable external projection key is scoped by exact target system and source revision; external ID may be initially absent. | Two unrelated sources cannot resolve to one external work identity by collision. | C14 |
| **DEL-004** No duplicates | Logical operation idempotency and projection uniqueness retain input identity. | Same operation key with changed input is a conflict, not replay success. | C10, C14 |
| **DEL-005** Credit accepted evidence | Evidence reuse requires exact applicable context, baseline, criterion, time, integrity and qualified determination. | A stale or conflicting result cannot be credited merely because its work item is closed. | C09, C17, C18 |
| **DEL-006** Exact branch baseline | Delivery baseline selects exact source editions and artifacts independently of mutable branch names. | Branch head movement cannot change the subject of previous qualification. | C02, C12, C14 |
| **DEL-007** Independent promotion after bootstrap | Promotion is a new exact candidate admission under trusted prior authority, except the initial seed case. | Successful work without valid admission cannot promote candidate authority. | C13, C17 |
| **DEL-008** Harness integration | Execution harness has declared capability, transformation, logical operation and observation contracts; no provider grants inherent authority. | A harness capability does not grant permission to mutate or publish. | C10, C12, C16 |

### GOV: Governance and assurance

A favourable outcome must rest on applicable evidence and independent authority, not on a candidate’s own claim.

| ID and intent | Required capability | What must not count as success | Phase 1 starting points |
|---|---|---|---|
| **GOV-001** First-class assurance | Assurance controls, requirements, specifications and admission claims are first-class typed subjects. | An applicable control cannot be omitted because no evidence was submitted. | C09, C16, C17 |
| **GOV-002** Control mapping | Control-origin relationship preserves traceable obligations and qualification specifications. | An unrelated criterion cannot substitute for a control's required condition. | C09, C17 |
| **GOV-003** Evidence provenance | Evidence has provenance, executor, exact baseline, digest, validity and independent verification. | An artifact signature alone does not prove the evidence fits the required claim. | C02, C09, C15 |
| **GOV-004** Assessed satisfaction | Admission requires independently fixed claims, nonempty applicable criteria, effective assessments, justified warrant and complete coverage. | Missing, expired, conflicting or circular support cannot qualify. | C09, C13, C17, C18 |
| **GOV-005** Impact invalidation | Migration or changed baseline requires applicability review and requalification of affected criteria; old evidence retained. | A new baseline cannot silently inherit evidence qualified only for an old baseline. | C09, C14, C15, C18 |
| **GOV-006** Authorised isolated replica | Isolated qualification replica has explicit isolation, scoped authority and fidelity preservation/deviation conditions. | An isolated replica with inadequate representation or absent authority cannot qualify. | C08, C12 |
| **GOV-007** Applicability/residual risk | Non-applicability and exception are distinct; exclusion needs evidence and authority, residual failure remains recorded. | Applicable failure cannot be relabelled non-applicable to make an admission pass. | C09, C17, C18 |
| **GOV-008** Same promotion lifecycle | Governance artifacts are subject to the same baseline and acceptance mechanism as other realisations. | A governance package cannot approve itself merely because it defines an admission policy. | C13, C16, C17 |

### OPS: Observation and operations

Tell what happened from what was intended, and bound responses by authority, time and resources.

| ID and intent | Required capability | What must not count as success | Phase 1 starting points |
|---|---|---|---|
| **OPS-001** Independent observation | Observations pin measured property, subject, observer, context, time and baseline; independence can be required. | A desired state or inferred claim cannot replace an independently required observation. | C09, C15 |
| **OPS-002** Drift vs capability gap | A gap distinguishes missing information, drift and missing capability and ties them to expected predicates and observations. | Unknown observed state cannot be classified as established drift or missing capability. | C07, C12, C15, C16 |
| **OPS-003** Scoped remediation | Remediation is an authorised transformation responding to a scoped obligation and bounded by conditions. | An out-of-scope change cannot be admitted even when the outcome is desirable. | C08, C10, C20 |
| **OPS-004** Bounded exceptions | Exceptions have explicit subject, authority, rationale and validity; closure does not erase noncompliance. | Expired or out-of-scope exception cannot stand in for a valid pass. | C09, C15, C17 |
| **OPS-005** Recoverable trust | Trust anchor is independently selected and recovery pins accepted baseline, manifest and qualification criteria. | Restoration from corrupted or unqualified inputs must not establish trusted authority. | C02, C13 |
| **OPS-006** Adapter capability | Provider/adapter capability explicitly declares input/output and conditions, with implementation binding and mapped properties. | A provider that cannot preserve required properties cannot be considered interchangeable. | C12, C16 |
| **OPS-007** Delegated operator governance | Delegation pins parent and child grant, actor, validity, subset restrictions and revocation. | A nondelegable or revoked grant cannot authorise a derived grant. | C08, C13, C20 |
| **OPS-008** Cost/capacity/lifetime policy | Resource policies can express capacity and lifetime, with explicit units and scoped lease quantities; economic budgets require explicit value domain and contract. | Overcapacity or expired lifetime must fail; cost budget needs a qualified measurement and constraint, not a provider label. | C03, C11, C12 |

## Cross-requirement scenarios

- **A funding change has two dates.** A team approves a change on Friday, effective next month. A report as known on Thursday must not show the approval, and the effective-date report must not treat approval time as effective time. Preserve the exact funding edition and the authority to approve it. Links: SEM-001, SEM-010, MUT-004, GOV-003.
- **One delivery spans several business roles.** A work order connects a requestor, an accountable approver and a supplier. Two sets with the same pairwise summaries can still represent different assignments; retain the full relationship and exact scope. Links: SEM-003, DEL-001, GOV-002.
- **A supplier reply is lost.** A recorded commitment does not prove the supplier made the change. Retrying without reconciling the original could duplicate the effect; a later compensation does not erase it. Links: MUT-005–007, DEL-004, OPS-001.
- **A qualified result is reused on a changed baseline.** A closed work item and a valid signature are insufficient. Check that the exact claim, scope, applicability and time still match; retain the original evidence when its credit no longer applies. Links: DEL-005–007, GOV-003–005.
- **An isolated rebuild is torn down.** A clean rebuild cannot rely on an undeclared earlier install, and teardown must not make required evidence unreachable. A supplier change alone neither proves nor disproves capability equivalence. Links: WR-001–003, WR-006, WR-009, OPS-006.

## RC4.2 trace gaps

The warrant disposition’s explicit contract lists stop at C20. The 31 later contracts below have no explicit parent link in those lists. These candidate links indicate where Phase 1 should reconcile traceability; they are not accepted mappings or proof of coverage. The 52 source requirements and their pins are unchanged; the two interpretive wording clarifications above are called out below.

| Unlinked Phase 1 contract | Candidate Phase 0 parent(s) |
|---|---|
| C21: Type ontology, identity and admissible instantiation | SEM-002, SEM-003 |
| C22: Closed control population and exact criterion instantiation | DEL-002, GOV-001, GOV-004 |
| C23: Contextual lifecycle subjects | MUT-002, SEM-010 |
| C24: Assessment replacement and no resurrection | SEM-010, GOV-004, GOV-005 |
| C25: Qualified warrant proof binding | GOV-003, GOV-004 |
| C26: Identity, symmetric association and observational occurrence | SEM-001, SEM-003, OPS-001 |
| C27: Interpretation closure and semantic projection | SEM-006, SEM-007, DEL-003 |
| C28: Nested structural semantics and instantiation closure | SEM-002, SEM-003 |
| C29: Operator and proof obligation closure | SEM-007, SEM-008, GOV-004 |
| C30: Closed declarative evaluation environment and rule binding | SEM-008, SEM-009 |
| C31: Total typed operator carriers and statuses | SEM-002, SEM-005, SEM-008 |
| C32: Feature identity, multiplicity and inheritance | SEM-001, SEM-002 |
| C33: Selection deltas and commitment | MUT-004, MUT-005, DEL-006 |
| C34: Partition-qualified identity and selection | SEM-001, SEM-010, WR-004 |
| C35: Well-founded metamathematics and units | SEM-002, SEM-008, OPS-008 |
| C36: Recursive reference traversal and well-founded assurance | SEM-002, SEM-008, GOV-004 |
| C37: Subject-qualified coverage and proof binding | DEL-002, GOV-002, GOV-004 |
| C38: Bitemporal selection, policy and authority chains | SEM-010, MUT-003, OPS-007 |
| C39: Total lifecycle classification | MUT-002, GOV-007 |
| C40: Finite stratified denotational inference | SEM-005, SEM-008, SEM-009 |
| C41: Stable feature declaration identity and occurrence representation | SEM-001, SEM-002, SEM-003 |
| C42: Exact write targets and replay response | MUT-004, MUT-005, DEL-004 |
| C43: Explicit dimensional and affine quantity interpretation | SEM-002, OPS-008 |
| C44: Bitemporal journal watermark and complete overlay manifest | SEM-009, SEM-010, GOV-003 |
| C45: Exact assurance-instance responsibility and exclusion | GOV-001, GOV-002, GOV-004, GOV-007 |
| C46: Typed nested occurrence paths and assurance dependency inventory | SEM-002, GOV-003, GOV-004 |
| C47: Complete policy selection and composition | SEM-009, MUT-003, GOV-004 |
| C48: Knowledge monotonicity and safe stratification | SEM-005, SEM-008, SEM-009 |
| C49: Bound authenticity and observed verification | GOV-003, OPS-001, OPS-005 |
| C50: Closed determination populations and historical replacement | SEM-009, SEM-010, GOV-004 |
| C51: Observer-scoped disclosure and semantic noninterference | [P0-DISC-001](#p0-disc-001-observer-scoped-disclosure) is the explicit Phase 0 requirement. WR-004, WR-005 and GOV-003 are related, but not sufficient substitutes. |

## Open Phase 0 scope decisions and handoff

The [scope review](scope-review.md) gives paired business counterexamples and the explicit C51 handoff for NDR-112 and NDR-128.

- **Organisational representability:** the [128 discovery rows](../01-semantics/qualification/organisational-discovery/discovery-register.json) remain provisional. For Phase 0 use their requirement intent and candidate disposition; do not count them as additional accepted baseline requirements or require historical records as inputs to the greenfield bootstrap. Assess whether each is existing scope, a domain-package candidate, or a genuinely uncovered foundational capability. The existing 30 adversarial scenarios name 54 of the 128 rows; the other 74 are not shown to have named adversarial coverage. Formal witness and entailment are Phase 1 work.
- **Human-facing projections:** Human-readable explanation is in scope. Decide whether it needs a separate view, whether a seven-layer presentation is optional, and which concepts must be recoverable without loss for an authorised reader. A filtered view may intentionally hide details; it must not be labelled lossless or used to infer that hidden records are absent. Keep broad representability separate from audience-specific disclosure.
- **Cost versus capacity:** OPS-008 distinguishes capacity/lifetime from economic budget. Where budget matters, establish the intended unit, scope, inclusions and treatment of missing cost measurements before treating a scoped capacity proof as coverage.
- **Case language:** SEM-003’s older falsifier says “distinct ternary tuples.” The intended counterexample concerns two different populations with equal pairwise projections, not two individual labelled tuples. SEM-005 explicitly requires false to remain distinct from absent/unknown. These clarifications describe requirement intent; they do not change pinned source artifacts.
- **Decision record:** Organisational scope, human-facing projection details and cost interpretation remain open programme-owner scope decisions. Disclosure intent is approved; its formal proof remains open in Phase 1. The candidate crosswalk is a Phase 1 traceability task. Do not report requirements acceptance until the programme has recorded the applicable scope dispositions. This is a status distinction, not a new deployment gate.
- **Handoff:** Phase 1 owns the exact interpretations, complete warrants, non-vacuity, composition and formal countermodels. Phase 0 retains the business-level falsifiers. Phase 2 owns representation and validation, including round-trip and rejection of malformed variants. Neither a chart of linked requirements nor a local proof establishes overall acceptance.
