import Std

/- C18, C27, C31, C40, C48: mathematical results independent of a
   population-size bound. Collection equality is extensional at an
   established element/key equality. The complete recursive UIF
   equality construction and AST interpretation remain separate. -/
namespace UIF.ValueInference

inductive Status where
  | known | absent | unknown | withheld | notApplicable | invalid
  deriving DecidableEq

def rankStatus : Status → Nat
  | .invalid => 3
  | .withheld => 2
  | .unknown | .absent | .notApplicable => 1
  | .known => 0

def reducedRank : List Status → Nat
  | [] => 0
  | h :: t => max (rankStatus h) (reducedRank t)

def fromRank (n : Nat) : Status :=
  if n = 3 then .invalid else if n = 2 then .withheld
  else if n = 1 then .unknown else .known

def strictStatus (xs : List Status) : Status := fromRank (reducedRank xs)

theorem rankBound (xs : List Status) : reducedRank xs ≤ 3 := by
  induction xs with
  | nil => decide
  | cons h t ih =>
    cases h <;> simp only [reducedRank, rankStatus] <;> omega

theorem memberRankBound (xs : List Status) (s : Status) (h : s ∈ xs) :
    rankStatus s ≤ reducedRank xs := by
  induction xs with
  | nil => simp at h
  | cons a t ih =>
    rcases List.mem_cons.mp h with he | ht
    · subst a
      exact Nat.le_max_left _ _
    · exact Nat.le_trans (ih ht) (Nat.le_max_right _ _)

theorem invalidDominates (xs : List Status) (h : Status.invalid ∈ xs) :
    strictStatus xs = .invalid := by
  have lo := memberRankBound xs .invalid h
  have hi := rankBound xs
  have eq : reducedRank xs = 3 := by simp [rankStatus] at lo; omega
  simp [strictStatus, fromRank, eq]

theorem allKnownRank (xs : List Status) (h : ∀ s, s ∈ xs → s = .known) :
    reducedRank xs = 0 := by
  induction xs with
  | nil => rfl
  | cons a t ih =>
    have ha := h a (by simp)
    have ht : ∀ s, s ∈ t → s = .known := by
      intro s hs
      exact h s (by simp [hs])
    simp [reducedRank, ha, rankStatus, ih ht]

theorem knownOnlyWhenAllKnown (xs : List Status) :
    strictStatus xs = .known ↔ ∀ s, s ∈ xs → s = .known := by
  constructor
  · intro h s hs
    have lo := memberRankBound xs s hs
    have hi := rankBound xs
    have zero : reducedRank xs = 0 := by
      by_cases hn : reducedRank xs = 0
      · exact hn
      · have casesN : reducedRank xs = 1 ∨ reducedRank xs = 2 ∨ reducedRank xs = 3 := by omega
        rcases casesN with he | he | he <;> simp [strictStatus, fromRank, he] at h
    rw [zero] at lo
    cases s <;> simp [rankStatus] at lo ⊢
  · intro h
    simp [strictStatus, fromRank, allKnownRank xs h]

structure Support where
  positive : Bool
  negative : Bool
  deriving DecidableEq

def qualifies (s : Support) : Bool := s.positive && !s.negative
def supportNot (s : Support) : Support := ⟨s.negative,s.positive⟩
def supportAnd (a b : Support) : Support := ⟨a.positive && b.positive,a.negative || b.negative⟩
def supportOr (a b : Support) : Support := ⟨a.positive || b.positive,a.negative && b.negative⟩
def knowledgeJoin (a b : Support) : Support := ⟨a.positive || b.positive,a.negative || b.negative⟩
def knowledgeLE (a b : Support) : Prop :=
  (a.positive = true → b.positive = true) ∧ (a.negative = true → b.negative = true)

theorem zeroDoesNotQualify : qualifies ⟨false,false⟩ = false := rfl
theorem conflictDoesNotQualify : qualifies ⟨true,true⟩ = false := rfl
theorem supportNotInvolution (s : Support) : supportNot (supportNot s) = s := by
  cases s
  rfl
theorem joinInflationary (a b : Support) : knowledgeLE a (knowledgeJoin a b) := by
  cases a with
  | mk ap an =>
    cases b with
    | mk bp bn =>
      cases ap <;> cases an <;> cases bp <;> cases bn <;> simp [knowledgeLE, knowledgeJoin]

-- Extensional semantics on arbitrary established semantic element/key domains.
def setEq {A : Type} (xs ys : List A) : Prop := ∀ a, a ∈ xs ↔ a ∈ ys
def countOf {A : Type} [DecidableEq A] (a : A) : List A → Nat
  | [] => 0
  | h :: t => (if a = h then 1 else 0) + countOf a t
def bagEq {A : Type} [DecidableEq A] (xs ys : List A) : Prop :=
  ∀ a, countOf a xs = countOf a ys
def mapEq {K V : Type} (xs ys : List (K × V)) : Prop :=
  ∀ k v, (k,v) ∈ xs ↔ (k,v) ∈ ys

def mapUnique {K V : Type} (xs : List (K × V)) : Prop :=
  ∀ k v w, (k,v) ∈ xs → (k,w) ∈ xs → v = w

theorem setPermutation {A : Type} {xs ys : List A} (h : xs.Perm ys) : setEq xs ys :=
  fun _a => h.mem_iff

theorem bagPermutation {A : Type} [DecidableEq A] {xs ys : List A}
    (h : xs.Perm ys) : bagEq xs ys := by
  intro a
  induction h with
  | nil => rfl
  | cons x h ih => simp [countOf, ih]
  | swap x y l => simp [countOf, Nat.add_left_comm]
  | trans h₁ h₂ ih₁ ih₂ => exact ih₁.trans ih₂

theorem mapPermutation {K V : Type} {xs ys : List (K × V)} (h : xs.Perm ys) : mapEq xs ys :=
  fun _k _v => h.mem_iff

theorem mapUniquePreserved {K V : Type} {xs ys : List (K × V)}
    (heq : mapEq xs ys) (hu : mapUnique xs) : mapUnique ys := by
  intro k v w hv hw
  exact hu k v w ((heq k v).mpr hv) ((heq k w).mpr hw)

theorem bagMultiplicityDistinct : ¬ bagEq [1,1] ([1] : List Nat) := by
  intro h
  have he := h 1
  simp [countOf] at he

-- General finite-height monotone inflationary immediate-consequence iteration.
-- A concrete ground-atom/support-bit rank must be shown to satisfy height.
def iterate {A : Type} (step : A → A) (start : A) : Nat → A
  | 0 => start
  | n+1 => step (iterate step start n)

theorem fixedPersists {A : Type} (step : A → A) (start : A)
    (n : Nat) (fixed : step (iterate step start n) = iterate step start n) :
    step (iterate step start (n+1)) = iterate step start (n+1) := by
  simp only [iterate, fixed]

theorem rankAtNonfixed {A : Type} (step : A → A) (start : A)
    (rank : A → Nat) (increase : ∀ x, step x ≠ x → rank x < rank (step x))
    (n : Nat) (notFixed : step (iterate step start n) ≠ iterate step start n) :
    n ≤ rank (iterate step start n) := by
  induction n with
  | zero => exact Nat.zero_le _
  | succ n ih =>
    have prev : step (iterate step start n) ≠ iterate step start n := by
      intro hf
      exact notFixed (fixedPersists step start n hf)
    have lo := ih prev
    have inc := increase (iterate step start n) prev
    change n+1 ≤ rank (step (iterate step start n))
    omega

theorem finiteHeightFixed {A : Type} (step : A → A) (start : A)
    (rank : A → Nat) (height : Nat) (bounded : ∀ x, rank x ≤ height)
    (increase : ∀ x, step x ≠ x → rank x < rank (step x)) :
    step (iterate step start height) = iterate step start height := by
  classical
  by_cases hf : step (iterate step start height) = iterate step start height
  · exact hf
  · have lo := rankAtNonfixed step start rank increase height hf
    have inc := increase (iterate step start height) hf
    have hi := bounded (step (iterate step start height))
    omega

theorem iterateBelowFixed {A : Type} (step : A → A) (start : A)
    (le : A → A → Prop) (monotone : ∀ a b, le a b → le (step a) (step b))
    (fixed : A) (hf : step fixed = fixed) (bottom : le start fixed) (n : Nat) :
    le (iterate step start n) fixed := by
  induction n with
  | zero => exact bottom
  | succ n ih =>
    have h := monotone _ _ ih
    rw [hf] at h
    exact h

theorem finiteHeightLeastFixed {A : Type} (step : A → A) (start : A)
    (le : A → A → Prop) (monotone : ∀ a b, le a b → le (step a) (step b))
    (bottom : ∀ x, le start x) (rank : A → Nat) (height : Nat)
    (bounded : ∀ x, rank x ≤ height)
    (increase : ∀ x, step x ≠ x → rank x < rank (step x)) :
    step (iterate step start height) = iterate step start height ∧
    ∀ x, step x = x → le (iterate step start height) x :=
  ⟨finiteHeightFixed step start rank height bounded increase,
    fun x hx => iterateBelowFixed step start le monotone x hx (bottom x) height⟩

#print axioms rankBound
#print axioms memberRankBound
#print axioms invalidDominates
#print axioms allKnownRank
#print axioms knownOnlyWhenAllKnown
#print axioms zeroDoesNotQualify
#print axioms conflictDoesNotQualify
#print axioms supportNotInvolution
#print axioms joinInflationary
#print axioms setPermutation
#print axioms bagPermutation
#print axioms mapPermutation
#print axioms mapUniquePreserved
#print axioms bagMultiplicityDistinct
#print axioms fixedPersists
#print axioms rankAtNonfixed
#print axioms finiteHeightFixed
#print axioms iterateBelowFixed
#print axioms finiteHeightLeastFixed

end UIF.ValueInference
