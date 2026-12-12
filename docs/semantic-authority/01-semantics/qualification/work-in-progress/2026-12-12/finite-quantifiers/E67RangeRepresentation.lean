import E67QuantifierPopulation

/- C18/C31/C32 scoped finite collection representation distinctions.
   Equality is on an already established element type; arbitrary
   catalogue ValueDomain predicates and decoding are not assumed proved. -/
namespace UIF.E67RangeRepresentation
open UIF.E67TypedScalar
open UIF.E67FiniteQuantifiers
open UIF.E67QuantifierPopulation

def countsOnUnion {α : Type} [BEq α] (xs ys : List α) : Prop :=
  ∀ a, a ∈ xs ++ ys → xs.count a = ys.count a

theorem countsOnUnionIffPerm {α : Type} [BEq α] [LawfulBEq α]
    (xs ys : List α) : countsOnUnion xs ys ↔ xs.Perm ys := by
  constructor
  · intro h
    apply List.perm_iff_count.mpr
    intro a
    by_cases hm : a ∈ xs ++ ys
    · exact h a hm
    · have hx : a ∉ xs := fun hp => hm (List.mem_append.mpr (Or.inl hp))
      have hy : a ∉ ys := fun hp => hm (List.mem_append.mpr (Or.inr hp))
      rw [List.count_eq_zero_of_not_mem hx,List.count_eq_zero_of_not_mem hy]
  · intro h a _
    exact List.perm_iff_count.mp h a

inductive RangeKind where
  | ordered | set | bag
  deriving DecidableEq

def wellformed {α : Type} (kind : RangeKind) (xs : List α) : Prop :=
  match kind with
  | .ordered => True
  | .bag => True
  | .set => xs.Nodup

def sameRange {α : Type} (kind : RangeKind) (xs ys : List α) : Prop :=
  match kind with
  | .ordered => xs = ys
  | .bag => xs.Perm ys
  | .set => ∀ a, a ∈ xs ↔ a ∈ ys

theorem sameQualifiedRangePerm {α : Type} (kind : RangeKind)
    (xs ys : List α) (hx : wellformed kind xs) (hy : wellformed kind ys)
    (he : sameRange kind xs ys) : xs.Perm ys := by
  cases kind with
  | ordered => exact List.Perm.of_eq he
  | bag => exact he
  | set => exact (List.perm_ext_iff_of_nodup hx hy).mpr he

noncomputable def checkedRange {α β : Type} (kind : RangeKind)
    (op : β → β → β) (unit : β) (expected submitted : List α)
    (p : α → Value β) : Value β := by
  classical
  exact if wellformed kind expected ∧ wellformed kind submitted then
    quantify op unit (decide (sameRange kind submitted expected)) (.known submitted) p
  else .invalid

theorem malformedRangeInvalid {α β : Type} (kind : RangeKind)
    (op : β → β → β) (unit : β) (expected submitted : List α) (p : α → Value β)
    (h : ¬ (wellformed kind expected ∧ wellformed kind submitted)) :
    checkedRange kind op unit expected submitted p = .invalid := by
  classical
  simp [checkedRange,h]

theorem differentRangeUnknown {α β : Type} (kind : RangeKind)
    (op : β → β → β) (unit : β) (expected submitted : List α) (p : α → Value β)
    (hf : wellformed kind expected ∧ wellformed kind submitted)
    (h : ¬ sameRange kind submitted expected) :
    checkedRange kind op unit expected submitted p = .unknown := by
  classical
  simp [checkedRange,hf,h,quantify]

theorem checkedRangeAgrees {α β : Type} (kind : RangeKind)
    (op : β → β → β) (unit : β)
    (hc : ∀ a b, op a b = op b a)
    (ha : ∀ a b c, op (op a b) c = op a (op b c))
    (expected submitted : List α) (p : α → Value β)
    (hf : wellformed kind expected ∧ wellformed kind submitted)
    (he : sameRange kind submitted expected) :
    checkedRange kind op unit expected submitted p =
      quantify op unit true (.known expected) p := by
  classical
  have h : checkedRange kind op unit expected submitted p =
      quantify op unit true (.known submitted) p := by
    simp [checkedRange,hf,he]
  exact h.trans (quantifierPerm op unit hc ha p
    (sameQualifiedRangePerm kind submitted expected hf.2 hf.1 he))

theorem bagHistogramAgrees {α β : Type} [BEq α] [LawfulBEq α]
    (op : β → β → β) (unit : β)
    (hc : ∀ a b, op a b = op b a)
    (ha : ∀ a b c, op (op a b) c = op a (op b c))
    (expected submitted : List α) (p : α → Value β)
    (h : countsOnUnion submitted expected) :
    checkedRange .bag op unit expected submitted p =
      quantify op unit true (.known expected) p :=
  checkedRangeAgrees .bag op unit hc ha expected submitted p ⟨True.intro,True.intro⟩
    ((countsOnUnionIffPerm submitted expected).mp h)

theorem setDuplicatesInvalid :
    checkedRange .set (· && ·) true ([1] : List Nat) [1,1]
      (fun _ => .known true) = .invalid := by
  apply malformedRangeInvalid
  simp [wellformed]

theorem orderedReversalUnknown :
    checkedRange .ordered (· && ·) true ([1,2] : List Nat) [2,1]
      (fun _ => .known true) = .unknown := by
  apply differentRangeUnknown
  · exact ⟨True.intro,True.intro⟩
  · simp [sameRange]

theorem sameDistinctMembersNotBag :
    (∀ a : Nat, a ∈ [1,1,2] ↔ a ∈ [1,2,2]) ∧
    ¬ ([1,1,2] : List Nat).Perm [1,2,2] := by
  constructor
  · intro a
    simp
  · decide

#print axioms countsOnUnionIffPerm
#print axioms sameQualifiedRangePerm
#print axioms malformedRangeInvalid
#print axioms differentRangeUnknown
#print axioms checkedRangeAgrees
#print axioms bagHistogramAgrees
#print axioms setDuplicatesInvalid
#print axioms orderedReversalUnknown
#print axioms sameDistinctMembersNotBag
end UIF.E67RangeRepresentation
