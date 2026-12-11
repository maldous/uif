# A10 — foundational proof obligations and conditional derivations

Scope: mathematical derivations over the abstract RC2 model, not machine-checked proofs of the entire semantic authority. A solver result only proves properties of its formal encoding. No Lean/Isabelle proof checker is available in the current qualification environment. Do not label these proofs machine-checked. See the saved bounded tests for executable counterexamples and witnesses.

## T1 — closed admission rejects omitted mandatory items (general finite sets)

Let P be independently fixed, R its finite required claim set, C(r) the finite mandatory specification set for each r, and X the submitted coverage relation. Admission requires projection of X onto claim IDs equals R, exactly one entry per expected claim; for each r, projection of its entries onto spec IDs equals C(r), exactly one per spec. Each applicable mandatory item must pass with a current valid nonconflicting assessment; non-applicability must be justified; at least one applicable item must pass for each applicable claim and at least one applicable claim must pass at the root.

Assume admission and omission of required r∈R. The equality of projected IDs to R implies r∈projection(X), contradiction. Similarly for c∈C(r). If an item is present but missing a valid pass and has no valid exclusion, the universal qualification conjunct is false. If every item is excluded, the non-vacuity conjunct is false. Therefore neither omission nor all-exclusion establishes admission. This is a general derivation conditional on independently fixed population equality and valid exclusion semantics; it does not prove those predicates are correctly established in a real evaluator.

## T2 — bootstrap privilege cannot authorise evolution (case disjunction)

Define Bootstrap = mode=bootstrap ∧ seedValid ∧ ¬prior ∧ boundedSeedGrant. Define Evolution = mode=evolution ∧ ¬seedUsed ∧ priorAccepted ∧ priorGrantValid ∧ independentAssessment. Mode is a disjoint finite enumeration. If evolution is admitted, Bootstrap is false because mode=evolution. Hence Evolution must hold, including priorAccepted, priorGrantValid and ¬seedUsed. A bootstrap-only grant is not a prior grant under the proposed authority provenance restriction. Without that restriction the formal predicate priorGrantValid is an assumption, not a proof of grant origin. The bounded admission oracle tests bootstrap constraints but does not implement subsequent runtime authority transfer.

## T3 — temporal exclusive ownership can be reduced to affected segments

For a finite collection of nonempty half-open intervals [a,b), let sorted distinct interval endpoints be e0,...,en. Between adjacent endpoints, membership in every interval is constant; at the left endpoint it matches membership over the entire segment [ei,ei+1). Therefore a time-indexed predicate depending only on active interval membership (e.g. at most one distinct exclusive owner and acyclicity) holds throughout the union of intervals iff it holds at every left endpoint. Outside the union there are no active edges. This reduction does not cover continuous time-dependent guards, unbounded intervals, or unspecified revision selection unless these are separately formalised. J35–J37 compare the two formulations on bounded discrete examples.

## T4 — finite ownership DAG iff a strictly increasing rank exists

If rank(v)>rank(u) for every ownership edge u→v, a directed cycle would yield rank(v0)<...<rank(v0), impossible. Conversely every finite directed acyclic graph has a topological ordering: a nonempty DAG has a vertex of indegree zero (otherwise repeatedly follow predecessors until a cycle appears); remove it and induct on vertex count. Assign ranks by this order. This proves the equivalence for a fixed finite graph. Exclusivity of ownership is an additional condition and does not follow from acyclicity. Neither statement proves arbitrary concurrent runtime updates are safe.

## T5 — identity-preserving n-ary projection is injective on the declared fragment

The encoding stores relation ID, exact revision, type, context, validity, attribute values including explicit status, and a distinct role-binding node for every binding, with exact owner, role, participant and position. Assume unique binding IDs, no undeclared fields, and a decoder that checks ownership then reconstructs those exact components. Decoding encoding(x) returns x up to unordered binding-set permutation; consequently if encode(x)=encode(y), applying decode yields x=y modulo that equivalence. P01 checks 48 finite representatives. P02 constructs the even- and odd-parity ternary relations that differ despite identical binary pair projections. The proof is conditional on complete retained fields, not an equivalence theorem for all RC2 records, RDF/OWL, or Phase 2 encodings.

## T6 — inherited invariants and subtype identity (open)

An actual type model must distinguish recursive feature declarations from subtype edges, define equivalence, kind compatibility, inherited identity and invariant conjunction, then establish satisfiability for each intended concrete type. An acyclic subtype graph alone does not imply compatible inherited invariants. No proof established.

## T7 — actual assurance warrants (open)

For every applicable programme claim r, require established assumptions H, a qualified decomposition D over the exact mandatory criterion population, SAT(H∧D) and, for deductive warrants, UNSAT(H∧D∧¬r). For empirical warrants, explicitly state method, scope and limitations rather than claim deductive entailment. The 52 proposed requirement decompositions are checked for existence of their semantic carriers; this does not establish those implications. Proof artifact identity, exact inputs, verifier and validity must be bound to each warrant. No complete set of such proofs exists.

## T8 — mutation preserves all invariants (later formal execution qualification)

Phase 1 requires explicit semantic preconditions and invariants, admissible outcomes and proof obligation. Phase 3 must demonstrate invariant preservation under each executable transformation, concurrent commitment and recovery; no such execution theorem claimed here.
