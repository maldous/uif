import Std

/- Phase 0 governance model, restricted author-side formalisation.
   Pin fields are abstract identities, not cryptographic checks.
   The required population, allowed reviewers and verification relation are
   independently supplied assumptions; the model does not authenticate them. -/
namespace UIF.Phase0

inductive Path {α : Type} (edge : α → α → Prop) : α → α → Prop where
  | single {a b} : edge a b → Path edge a b
  | step {a b c} : edge a b → Path edge b c → Path edge a c

theorem pathDecreases {α : Type} {edge : α → α → Prop}
    (rank : α → Nat) (decrease : ∀ a b, edge a b → rank b < rank a)
    {a b : α} (h : Path edge a b) : rank b < rank a := by
  induction h with
  | single he => exact decrease _ _ he
  | step he _ ih => exact Nat.lt_trans ih (decrease _ _ he)

-- PRG-05: a ranked, strictly decreasing justification graph has no positive-length cycle.
theorem noCircularJustification {α : Type} {edge : α → α → Prop}
    (rank : α → Nat) (decrease : ∀ a b, edge a b → rank b < rank a)
    (a : α) : ¬ Path edge a a := by
  intro h
  exact (Nat.lt_irrefl (rank a)) (pathDecreases rank decrease h)

structure Pin where
  candidate : Nat
  theory : Nat
  interpretation : Nat
  profile : Nat
  deriving DecidableEq

inductive Verdict where
  | proved | disproved | unresolved
  deriving DecidableEq

structure Receipt where
  claim : Nat
  pin : Pin
  verdict : Verdict
  reviewer : Nat
  deriving DecidableEq

structure Profile where
  pin : Pin
  required : List Nat
  reviewers : List Nat
  author : Nat

structure Submission where
  pin : Pin
  receipts : List Receipt

structure Fits (p : Profile) (verify : Receipt → Prop) (r : Receipt) : Prop where
  pinExact : r.pin = p.pin
  positive : r.verdict = Verdict.proved
  allowed : r.reviewer ∈ p.reviewers
  independent : r.reviewer ≠ p.author
  verified : verify r

structure Accepted (p : Profile) (verify : Receipt → Prop) (s : Submission) : Prop where
  pinExact : s.pin = p.pin
  nonempty : p.required ≠ []
  requiredUnique : p.required.Nodup
  receiptUnique : s.receipts.Nodup
  population : ∀ k, k ∈ p.required ↔ ∃ r, r ∈ s.receipts ∧ r.claim = k
  perClaim : ∀ r, r ∈ s.receipts → ∀ t, t ∈ s.receipts → r.claim = t.claim → r = t
  qualified : ∀ r, r ∈ s.receipts → Fits p verify r

-- PRG-06: candidate author cannot act as qualifying reviewer in this evolution profile.
theorem noSelfReviewer {p : Profile} {verify : Receipt → Prop} {s : Submission}
    (h : Accepted p verify s) (r : Receipt) (hr : r ∈ s.receipts) :
    r.reviewer ≠ p.author ∧ r.reviewer ∈ p.reviewers :=
  ⟨(h.qualified r hr).independent, (h.qualified r hr).allowed⟩

-- PRG-07: exact, nonempty required population, each member with qualifying receipt.
theorem completeCoverage {p : Profile} {verify : Receipt → Prop} {s : Submission}
    (h : Accepted p verify s) :
    p.required ≠ [] ∧
    (∀ k, k ∈ p.required → ∃ r, r ∈ s.receipts ∧ r.claim = k ∧ Fits p verify r) := by
  refine ⟨h.nonempty, ?_⟩
  intro k hk
  obtain ⟨r, hr, hc⟩ := (h.population k).mp hk
  exact ⟨r, hr, hc, h.qualified r hr⟩

-- PRG-08: receipt and submission share the independently supplied exact binding.
theorem exactEvidenceBinding {p : Profile} {verify : Receipt → Prop} {s : Submission}
    (h : Accepted p verify s) (r : Receipt) (hr : r ∈ s.receipts) : r.pin = s.pin :=
  (h.qualified r hr).pinExact.trans h.pinExact.symm

-- PRG-09: unresolved or disproved receipt prevents acceptance.
theorem unresolvedBlocks {p : Profile} {verify : Receipt → Prop} {s : Submission}
    (r : Receipt) (hr : r ∈ s.receipts) (hn : r.verdict ≠ Verdict.proved) :
    ¬ Accepted p verify s := by
  intro h
  exact hn (h.qualified r hr).positive

theorem missingRequirementBlocks {p : Profile} {verify : Receipt → Prop} {s : Submission}
    (k : Nat) (hk : k ∈ p.required)
    (hm : ¬ ∃ r, r ∈ s.receipts ∧ r.claim = k) : ¬ Accepted p verify s := by
  intro h
  exact hm ((h.population k).mp hk)

-- PRG-10: compositional meaning preservation conditional on each lossless refinement.
theorem composedRoundTrip {A B C : Type}
    (e₁ : A → B) (d₁ : B → A) (e₂ : B → C) (d₂ : C → B)
    (h₁ : ∀ a, d₁ (e₁ a) = a) (h₂ : ∀ b, d₂ (e₂ b) = b)
    (a : A) : d₁ (d₂ (e₂ (e₁ a))) = a := by
  rw [h₂, h₁]

theorem composedPredicatePreservation {A B C : Type}
    (e₁ : A → B) (d₁ : B → A) (e₂ : B → C) (d₂ : C → B)
    (h₁ : ∀ a, d₁ (e₁ a) = a) (h₂ : ∀ b, d₂ (e₂ b) = b)
    (P : A → Prop) (a : A) :
    P (d₁ (d₂ (e₂ (e₁ a)))) ↔ P a := by
  rw [composedRoundTrip e₁ d₁ e₂ d₂ h₁ h₂ a]

-- PRG-11: an explicit nonempty admission witness.
def demoPin : Pin := ⟨1, 2, 3, 4⟩
def demoProfile : Profile := ⟨demoPin, [7], [9], 8⟩
def demoReceipt : Receipt := ⟨7, demoPin, Verdict.proved, 9⟩
def demoSubmission : Submission := ⟨demoPin, [demoReceipt]⟩
def demoVerify (r : Receipt) : Prop := r = demoReceipt

theorem nonvacuousWitness : Accepted demoProfile demoVerify demoSubmission := by
  constructor
  · rfl
  · decide
  · decide
  · decide
  · intro k
    constructor
    · intro hk
      have he : k = 7 := by simpa [demoProfile] using hk
      subst k
      exact ⟨demoReceipt, by simp [demoSubmission], rfl⟩
    · intro h
      obtain ⟨r, hr, hc⟩ := h
      have he : r = demoReceipt := by simpa [demoSubmission] using hr
      subst r
      simpa [demoProfile, demoReceipt] using hc.symm
  · intro r hr t ht _
    have h₁ : r = demoReceipt := by simpa [demoSubmission] using hr
    have h₂ : t = demoReceipt := by simpa [demoSubmission] using ht
    exact h₁.trans h₂.symm
  · intro r hr
    have he : r = demoReceipt := by simpa [demoSubmission] using hr
    subst r
    constructor
    · rfl
    · rfl
    · decide
    · decide
    · rfl

-- PRG-12: changed interpretation/candidate/profile requires new matching submission.
theorem changedPinRequiresRequalification {old new : Profile}
    {verifyOld verifyNew : Receipt → Prop} {s : Submission}
    (hchange : new.pin ≠ old.pin) (h : Accepted old verifyOld s) :
    ¬ Accepted new verifyNew s := by
  intro hn
  exact hchange (hn.pinExact.symm.trans h.pinExact)

#print axioms pathDecreases
#print axioms noCircularJustification
#print axioms noSelfReviewer
#print axioms completeCoverage
#print axioms exactEvidenceBinding
#print axioms unresolvedBlocks
#print axioms missingRequirementBlocks
#print axioms composedRoundTrip
#print axioms composedPredicatePreservation
#print axioms nonvacuousWitness
#print axioms changedPinRequiresRequalification
end UIF.Phase0
