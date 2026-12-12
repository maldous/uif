import Governance

/- Adversarial refinement of Phase 0. The independently selected trusted
   snapshot and verification relation remain explicit assumptions. No assertion
   that abstract identifiers authenticate bytes or establish external trust. -/
namespace UIF.Phase0.Review
open UIF.Phase0

def otherProfile : Profile := { demoProfile with required := [8] }

-- A profile identifier is not a proof of equality of profile contents.
theorem profilePinDoesNotDeterminePopulation :
    demoProfile.pin = otherProfile.pin ∧ demoProfile.required ≠ otherProfile.required := by
  exact ⟨rfl, by decide⟩

structure ClaimBinding where
  claim : Nat
  subject : Nat
  context : Nat
  premise : Nat
  conclusion : Nat
  proofArtifact : Nat
  deriving DecidableEq

structure BoundReceipt where
  receipt : Receipt
  binding : ClaimBinding
  deriving DecidableEq

structure TrustedSnapshot where
  profile : Profile
  expected : Nat → ClaimBinding
  requiredEdge : Nat → Nat → Prop
  node : Nat → Prop
  grounded : Nat → Prop

structure Candidate where
  profile : Profile
  submission : Submission
  bindings : List BoundReceipt
  suppliedEdge : Nat → Nat → Prop
  rank : Nat → Nat

-- verifyBound is independently supplied; its implementation/authentication is open.
structure Qualified (t : TrustedSnapshot) (verifyBound : BoundReceipt → Prop)
    (s : Candidate) : Prop where
  profileExact : s.profile = t.profile
  base : Accepted t.profile (fun r => ∃ b, b ∈ s.bindings ∧ b.receipt = r ∧
    b.binding = t.expected r.claim ∧ verifyBound b) s.submission
  bindingPopulation : ∀ b, b ∈ s.bindings → b.receipt ∈ s.submission.receipts
  bindingUnique : s.bindings.Nodup
  bindingPerClaim : ∀ b, b ∈ s.bindings → ∀ c, c ∈ s.bindings →
    b.receipt.claim = c.receipt.claim → b = c
  expectedClaim : ∀ k, k ∈ t.profile.required → (t.expected k).claim = k
  claimNode : ∀ k, k ∈ t.profile.required → t.node k
  graphExact : ∀ a b, s.suppliedEdge a b ↔ t.requiredEdge a b
  graphClosed : ∀ a b, t.requiredEdge a b → t.node a ∧ t.node b
  graphRank : ∀ a b, t.requiredEdge a b → s.rank b < s.rank a
  leavesGrounded : ∀ a, t.node a → (∀ b, ¬ t.requiredEdge a b) → t.grounded a

theorem substitutedProfileRejected {t : TrustedSnapshot} {verify : BoundReceipt → Prop}
    {s : Candidate} (h : s.profile ≠ t.profile) : ¬ Qualified t verify s :=
  fun q => h q.profileExact

theorem exactStatementRequired {t : TrustedSnapshot} {verify : BoundReceipt → Prop}
    {s : Candidate} (h : Qualified t verify s) (r : Receipt)
    (hr : r ∈ s.submission.receipts) :
    ∃ b, b ∈ s.bindings ∧ b.receipt = r ∧ b.binding = t.expected r.claim ∧ verify b :=
  (h.base.qualified r hr).verified

theorem wrongStatementRejected {t : TrustedSnapshot} {verify : BoundReceipt → Prop}
    {s : Candidate} (b : BoundReceipt) (hb : b ∈ s.bindings)
    (bad : b.binding ≠ t.expected b.receipt.claim) : ¬ Qualified t verify s := by
  intro h
  obtain ⟨c, hc, hcr, hcb, _⟩ :=
    exactStatementRequired h b.receipt (h.bindingPopulation b hb)
  have same : b = c := h.bindingPerClaim b hb c hc (congrArg Receipt.claim hcr).symm
  exact bad (calc
    b.binding = c.binding := congrArg BoundReceipt.binding same
    _ = t.expected b.receipt.claim := hcb)

theorem missingDependencyRejected {t : TrustedSnapshot} {verify : BoundReceipt → Prop}
    {s : Candidate} {a b : Nat} (needed : t.requiredEdge a b)
    (missing : ¬ s.suppliedEdge a b) : ¬ Qualified t verify s :=
  fun h => missing ((h.graphExact a b).mpr needed)

theorem extraneousDependencyRejected {t : TrustedSnapshot} {verify : BoundReceipt → Prop}
    {s : Candidate} {a b : Nat} (extra : s.suppliedEdge a b)
    (notNeeded : ¬ t.requiredEdge a b) : ¬ Qualified t verify s :=
  fun h => notNeeded ((h.graphExact a b).mp extra)

theorem qualifiedGraphAcyclic {t : TrustedSnapshot} {verify : BoundReceipt → Prop}
    {s : Candidate} (h : Qualified t verify s) (a : Nat) :
    ¬ Path s.suppliedEdge a a :=
  noCircularJustification s.rank
    (fun x y he => h.graphRank x y ((h.graphExact x y).mp he)) a

theorem ungroundedLeafRejected {t : TrustedSnapshot} {verify : BoundReceipt → Prop}
    {s : Candidate} {a : Nat} (node : t.node a)
    (leaf : ∀ b, ¬ t.requiredEdge a b) (ungrounded : ¬ t.grounded a) :
    ¬ Qualified t verify s := fun h => ungrounded (h.leavesGrounded a node leaf)

-- A separate, explicitly selected bootstrap/evolution gate. Seed authority
-- never substitutes for a prior accepted authority in evolution.
inductive Mode where
  | seed | evolution
  deriving DecidableEq

structure TrustFacts where
  mode : Mode
  seedSelected : Prop
  priorAccepted : Prop
  competent : Prop
  independent : Prop
  seedNondelegable : Prop

def TrustOK (t : TrustFacts) : Prop :=
  t.competent ∧ match t.mode with
    | .seed => t.seedSelected ∧ ¬ t.priorAccepted ∧ t.seedNondelegable
    | .evolution => t.priorAccepted ∧ ¬ t.seedSelected ∧ t.independent

theorem evolutionRequiresPrior (t : TrustFacts) (h : TrustOK t)
    (hm : t.mode = .evolution) : t.priorAccepted ∧ ¬ t.seedSelected ∧ t.independent := by
  simpa [TrustOK, hm] using h.2

theorem bootstrapCannotDelegate (t : TrustFacts) (h : TrustOK t)
    (hm : t.mode = .seed) : t.seedSelected ∧ ¬ t.priorAccepted ∧ t.seedNondelegable := by
  simpa [TrustOK, hm] using h.2

-- Witness of the strengthened trust gate (not a full Qualified witness).
theorem trustGateNonvacuous :
    ∃ t : TrustFacts, TrustOK t ∧ t.mode = .evolution := by
  let t : TrustFacts := ⟨.evolution, False, True, True, True, False⟩
  exact ⟨t, ⟨True.intro, True.intro, fun h => h, True.intro⟩, rfl⟩

-- The current strengthened receipt model is an evolution model only.
-- Initial seed admission needs a distinct receipt policy, not an exception to this gate.
def GovernedEvolution (t : TrustedSnapshot) (trust : TrustFacts)
    (verify : BoundReceipt → Prop) (s : Candidate) : Prop :=
  Qualified t verify s ∧ TrustOK trust ∧ trust.mode = .evolution

theorem governedRequiresIndependentPrior {t : TrustedSnapshot} {trust : TrustFacts}
    {verify : BoundReceipt → Prop} {s : Candidate}
    (h : GovernedEvolution t trust verify s) :
    trust.priorAccepted ∧ ¬ trust.seedSelected ∧ trust.independent :=
  evolutionRequiresPrior trust h.2.1 h.2.2

theorem governedClaimIsGraphNode {t : TrustedSnapshot} {trust : TrustFacts}
    {verify : BoundReceipt → Prop} {s : Candidate}
    (h : GovernedEvolution t trust verify s) (k : Nat)
    (hk : k ∈ t.profile.required) : t.node k :=
  h.1.claimNode k hk

#print axioms governedRequiresIndependentPrior
#print axioms governedClaimIsGraphNode
#print axioms profilePinDoesNotDeterminePopulation
#print axioms substitutedProfileRejected
#print axioms exactStatementRequired
#print axioms wrongStatementRejected
#print axioms missingDependencyRejected
#print axioms extraneousDependencyRejected
#print axioms qualifiedGraphAcyclic
#print axioms ungroundedLeafRejected
#print axioms evolutionRequiresPrior
#print axioms bootstrapCannotDelegate
#print axioms trustGateNonvacuous
end UIF.Phase0.Review
