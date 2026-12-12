import Std

/- General proof of the recursive exact-population lemma used by GOV-001.
   The SMT Keys constructors correspond to [] and (::).
   Equality is exact key equality. The proof works for arbitrary finite
   lists and arbitrary key types with decidable equality, not only two keys. -/
namespace UIF.RequirementWarrants

def memberKey {K : Type} [DecidableEq K] (k : K) : List K → Bool
  | [] => false
  | h :: t => (decide (k = h)) || memberKey k t

def keyMask {K : Type} [DecidableEq K] : List K → K → Bool
  | [] => fun _ => false
  | h :: t => fun k => if k = h then true else keyMask t k

theorem maskMember {K : Type} [DecidableEq K] (ks : List K) (k : K) :
    keyMask ks k = memberKey k ks := by
  induction ks with
  | nil => rfl
  | cons h t ih =>
    by_cases he : k = h
    · simp [keyMask, memberKey, he]
    · simp [keyMask, memberKey, he, ih]

theorem exactPopulationCoverage {K : Type} [DecidableEq K]
    (trusted submitted : List K) (required offered : K → Bool) (k : K)
    (hReq : required = keyMask trusted)
    (hOff : offered = keyMask submitted)
    (hEqual : keyMask trusted = keyMask submitted)
    (hMember : memberKey k trusted = true) :
    required = offered ∧ required k = true ∧ offered k = true := by
  have hPop : required = offered := hReq.trans (hEqual.trans hOff.symm)
  have hRequired : required k = true := by
    rw [hReq, maskMember]
    exact hMember
  exact ⟨hPop, hRequired, by rw [← hPop]; exact hRequired⟩

theorem omittedRequiredCannotCover {K : Type} [DecidableEq K]
    (trusted submitted : List K) (k : K)
    (ht : memberKey k trusted = true) (hs : memberKey k submitted = false) :
    keyMask trusted ≠ keyMask submitted := by
  intro h
  have he := congrFun h k
  rw [maskMember, maskMember, ht, hs] at he
  contradiction

theorem populationWitness :
    ∃ (trusted submitted : List Nat) (required offered : Nat → Bool) (k : Nat),
      required = keyMask trusted ∧ offered = keyMask submitted ∧
      keyMask trusted = keyMask submitted ∧ memberKey k trusted = true ∧
      required k = true ∧ offered k = true := by
  refine ⟨[7], [7], keyMask [7], keyMask [7], 7, rfl, rfl, rfl, ?_, ?_, ?_⟩
  · decide
  · decide
  · decide

-- A general transitive dependency closure theorem for independently selected
-- direct mandatory dependency relations. This replaces the earlier two-node
-- witness only for the stated graph abstraction, not actual deployment evidence.
inductive Reach {K : Type} (edge : K → K → Prop) : K → K → Prop where
  | single {a b} : edge a b → Reach edge a b
  | step {a b c} : edge a b → Reach edge b c → Reach edge a c

def Closed {K : Type} (edge : K → K → Prop) (included : K → Prop) : Prop :=
  ∀ a b, included a → edge a b → included b

theorem transitiveClosurePreserved {K : Type} {edge : K → K → Prop}
    {included : K → Prop} (closed : Closed edge included)
    {a b : K} (path : Reach edge a b) (present : included a) : included b := by
  induction path with
  | single h => exact closed _ _ present h
  | step h _ ih => exact ih (closed _ _ present h)

theorem missingTransitiveDependencyRejected {K : Type} {edge : K → K → Prop}
    {included : K → Prop} {a b : K} (path : Reach edge a b)
    (present : included a) (missing : ¬ included b) : ¬ Closed edge included :=
  fun h => missing (transitiveClosurePreserved h path present)

-- Shared ownership semantics: union of field/role ownership edges is supplied
-- independently; per-field functionality is not sufficient for union uniqueness.
def Owns {K F : Type} (edge : F → K → K → Prop) (owner child : K) : Prop :=
  ∃ f, edge f owner child

def OwnershipOK {K F : Type} (edge : F → K → K → Prop)
    (owned : K → Prop) (rank : K → Nat) : Prop :=
  (∀ child, owned child → ∃ owner, Owns edge owner child ∧
    ∀ other, Owns edge other child → other = owner) ∧
  (∀ owner child, Owns edge owner child → owned child ∧ rank owner < rank child)

theorem crossFieldOwnersEqual {K F : Type} {edge : F → K → K → Prop}
    {owned : K → Prop} {rank : K → Nat} (h : OwnershipOK edge owned rank)
    {owner other child : K} {f g : F} (hf : edge f owner child)
    (hg : edge g other child) : owner = other := by
  have hc : owned child := (h.2 owner child ⟨f,hf⟩).1
  obtain ⟨o, _, unique⟩ := h.1 child hc
  exact (unique owner ⟨f,hf⟩).trans (unique other ⟨g,hg⟩).symm

theorem ownershipPathRank {K F : Type} {edge : F → K → K → Prop}
    {owned : K → Prop} {rank : K → Nat} (h : OwnershipOK edge owned rank)
    {a b : K} (path : Reach (Owns edge) a b) : rank a < rank b := by
  induction path with
  | single he => exact (h.2 _ _ he).2
  | step he _ ih => exact Nat.lt_trans (h.2 _ _ he).2 ih

theorem ownershipUnionAcyclic {K F : Type} {edge : F → K → K → Prop}
    {owned : K → Prop} {rank : K → Nat} (h : OwnershipOK edge owned rank)
    (a : K) : ¬ Reach (Owns edge) a a :=
  fun p => Nat.lt_irrefl (rank a) (ownershipPathRank h p)

#print axioms maskMember
#print axioms exactPopulationCoverage
#print axioms omittedRequiredCannotCover
#print axioms populationWitness
#print axioms transitiveClosurePreserved
#print axioms missingTransitiveDependencyRejected
#print axioms crossFieldOwnersEqual
#print axioms ownershipPathRank
#print axioms ownershipUnionAcyclic
end UIF.RequirementWarrants
