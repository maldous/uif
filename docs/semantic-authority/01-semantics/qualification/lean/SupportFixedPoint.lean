import ValueInference

/- Concrete C40 finite support lattice. One support pair per fixed ground atom.
   The actual normative rule-language translation and stratification must still
   establish that the supplied immediate consequence function is inflationary
   and monotone; this module proves the 2N bound for that mathematical profile. -/
namespace UIF.SupportFixedPoint
open UIF.ValueInference

def weight (s : Support) : Nat :=
  (if s.positive then 1 else 0) + (if s.negative then 1 else 0)

theorem weightBound (s : Support) : weight s ≤ 2 := by
  cases s with
  | mk p n => cases p <;> cases n <;> decide

theorem weightMonotone (a b : Support) (h : knowledgeLE a b) :
    weight a ≤ weight b := by
  cases a with
  | mk ap an =>
    cases b with
    | mk bp bn =>
      cases ap <;> cases an <;> cases bp <;> cases bn <;>
        simp [knowledgeLE, weight] at h ⊢

theorem equalWeightReflects (a b : Support) (h : knowledgeLE a b)
    (hw : weight a = weight b) : a = b := by
  cases a with
  | mk ap an =>
    cases b with
    | mk bp bn =>
      cases ap <;> cases an <;> cases bp <;> cases bn <;>
        simp [knowledgeLE, weight] at h hw ⊢

inductive ListLE : List Support → List Support → Prop where
  | nil : ListLE [] []
  | cons {a b : Support} {xs ys : List Support} :
      knowledgeLE a b → ListLE xs ys → ListLE (a :: xs) (b :: ys)

def listRank : List Support → Nat
  | [] => 0
  | s :: xs => weight s + listRank xs

theorem listRankBound (xs : List Support) : listRank xs ≤ 2 * xs.length := by
  induction xs with
  | nil => decide
  | cons s xs ih =>
    have hw := weightBound s
    simp only [listRank, List.length_cons]
    omega

theorem listRankMonotone {xs ys : List Support} (h : ListLE xs ys) :
    listRank xs ≤ listRank ys := by
  induction h with
  | nil => decide
  | cons h₁ _ ih =>
    have hw := weightMonotone _ _ h₁
    simp only [listRank]
    omega

theorem listRankReflects {xs ys : List Support} (h : ListLE xs ys)
    (hr : listRank xs = listRank ys) : xs = ys := by
  induction h with
  | nil => rfl
  | @cons a b xs ys h₁ ht ih =>
    have ha := weightMonotone a b h₁
    have hb := listRankMonotone ht
    have sum : weight a + listRank xs = weight b + listRank ys := hr
    have he : weight a = weight b := by omega
    have te : listRank xs = listRank ys := by omega
    rw [equalWeightReflects a b h₁ he, ih te]

abbrev State (n : Nat) := {xs : List Support // xs.length = n}

def stateLE {n : Nat} (a b : State n) : Prop := ListLE a.val b.val
def stateRank {n : Nat} (a : State n) : Nat := listRank a.val

theorem stateRankBound {n : Nat} (x : State n) : stateRank x ≤ 2*n := by
  have h := listRankBound x.val
  simpa [stateRank, x.property] using h

theorem stateRankStrict {n : Nat} (a b : State n) (h : stateLE a b)
    (hne : b ≠ a) : stateRank a < stateRank b := by
  have lo := listRankMonotone h
  have ne : listRank a.val ≠ listRank b.val := by
    intro he
    have same := listRankReflects h he
    exact hne (Subtype.ext same.symm)
  unfold stateRank
  omega

def bottom (n : Nat) : State n :=
  ⟨List.replicate n ⟨false,false⟩, by simp⟩

theorem bottomList (xs : List Support) :
    ListLE (List.replicate xs.length ⟨false,false⟩) xs := by
  induction xs with
  | nil => exact ListLE.nil
  | cons a xs ih =>
    simp only [List.length_cons,List.replicate_succ]
    exact ListLE.cons (by simp [knowledgeLE]) ih

theorem bottomLeast {n : Nat} (x : State n) : stateLE (bottom n) x := by
  have h := bottomList x.val
  simpa [stateLE, bottom, x.property] using h

-- Unbounded in N, with a proved finite-height bound of 2N strict support bits.
theorem supportFixedPointBound (n : Nat) (step : State n → State n)
    (inflationary : ∀ x, stateLE x (step x))
    (monotone : ∀ a b, stateLE a b → stateLE (step a) (step b)) :
    step (iterate step (bottom n) (2*n)) = iterate step (bottom n) (2*n) ∧
    ∀ x, step x = x → stateLE (iterate step (bottom n) (2*n)) x :=
  finiteHeightLeastFixed step (bottom n) stateLE monotone bottomLeast stateRank (2*n)
    stateRankBound (fun x hn => stateRankStrict x (step x) (inflationary x) hn)

theorem fixedPointNonvacuous (n : Nat) :
    ∃ x : State n, stateRank x ≤ 2*n :=
  ⟨bottom n,stateRankBound (bottom n)⟩

#print axioms weightBound
#print axioms weightMonotone
#print axioms equalWeightReflects
#print axioms listRankBound
#print axioms listRankMonotone
#print axioms listRankReflects
#print axioms stateRankBound
#print axioms stateRankStrict
#print axioms bottomList
#print axioms bottomLeast
#print axioms supportFixedPointBound
#print axioms fixedPointNonvacuous
end UIF.SupportFixedPoint
