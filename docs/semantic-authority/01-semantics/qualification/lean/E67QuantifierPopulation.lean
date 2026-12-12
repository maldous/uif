import E67FiniteQuantifiers

/- C18/C31 scoped unordered finite range correspondence, preserving
   multiplicity. Independent expected range remains an input; the
   completeness flag is derived from actual submitted membership and
   multiplicity via List.Perm, not candidate assertion. Ordered list
   semantics and arbitrary catalogue collection decoding are separate. -/
namespace UIF.E67QuantifierPopulation
open UIF.E67TypedScalar
open UIF.E67FiniteQuantifiers
open UIF.ValueInference (Support supportAnd supportOr)

theorem strictTwoComm {α : Type} (op : α → α → α)
    (hc : ∀ a b, op a b = op b a) (a b : Value α) :
    strictTwo op a b = strictTwo op b a := by
  cases a <;> cases b <;> simp [strictTwo,hc]

theorem strictTwoAssoc {α : Type} (op : α → α → α)
    (ha : ∀ a b c, op (op a b) c = op a (op b c))
    (a b c : Value α) :
    strictTwo op (strictTwo op a b) c = strictTwo op a (strictTwo op b c) := by
  cases a <;> cases b <;> cases c <;> simp [strictTwo,ha]

theorem strictFoldPerm {α : Type} (op : α → α → α) (unit : α)
    (hc : ∀ a b, op a b = op b a)
    (ha : ∀ a b c, op (op a b) c = op a (op b c))
    {xs ys : List (Value α)} (h : xs.Perm ys) :
    strictFold op unit xs = strictFold op unit ys := by
  induction h with
  | nil => rfl
  | cons a _ ih => simp [strictFold,ih]
  | swap a b rest =>
    simp only [strictFold]
    rw [← strictTwoAssoc op ha, strictTwoComm op hc b a, strictTwoAssoc op ha]
  | trans _ _ h1 h2 => exact h1.trans h2

theorem quantifierPerm {α β : Type} (op : β → β → β) (unit : β)
    (hc : ∀ a b, op a b = op b a)
    (ha : ∀ a b c, op (op a b) c = op a (op b c))
    (p : α → Value β) {xs ys : List α} (h : xs.Perm ys) :
    quantify op unit true (.known xs) p = quantify op unit true (.known ys) p := by
  exact strictFoldPerm op unit hc ha (h.map p)

noncomputable def checkedUnordered {α β : Type}
    (op : β → β → β) (unit : β) (expected submitted : List α)
    (predicate : α → Value β) : Value β := by
  classical
  exact quantify op unit (decide (submitted.Perm expected)) (.known submitted) predicate

theorem mismatchedRangeBlocks {α β : Type} (op : β → β → β) (unit : β)
    (expected submitted : List α) (p : α → Value β)
    (h : ¬ submitted.Perm expected) :
    checkedUnordered op unit expected submitted p = .unknown := by
  classical
  simp [checkedUnordered,h,quantify]

theorem exactRangeAgrees {α β : Type} (op : β → β → β) (unit : β)
    (hc : ∀ a b, op a b = op b a)
    (ha : ∀ a b c, op (op a b) c = op a (op b c))
    (expected submitted : List α) (p : α → Value β)
    (h : submitted.Perm expected) :
    checkedUnordered op unit expected submitted p =
      quantify op unit true (.known expected) p := by
  classical
  have he : checkedUnordered op unit expected submitted p =
      quantify op unit true (.known submitted) p := by
    simp [checkedUnordered,h]
  exact he.trans (quantifierPerm op unit hc ha p h)

theorem omittedMemberBlocks {α β : Type} (op : β → β → β) (unit : β)
    (expected submitted : List α) (p : α → Value β) (x : α)
    (he : x ∈ expected) (hs : x ∉ submitted) :
    checkedUnordered op unit expected submitted p = .unknown :=
  mismatchedRangeBlocks op unit expected submitted p
    (fun h => hs (h.mem_iff.mpr he))

theorem extraMemberBlocks {α β : Type} (op : β → β → β) (unit : β)
    (expected submitted : List α) (p : α → Value β) (x : α)
    (he : x ∉ expected) (hs : x ∈ submitted) :
    checkedUnordered op unit expected submitted p = .unknown :=
  mismatchedRangeBlocks op unit expected submitted p
    (fun h => he (h.mem_iff.mp hs))

theorem wrongMultiplicityBlocks {α β : Type} (op : β → β → β) (unit : β)
    (expected submitted : List α) (p : α → Value β)
    (h : submitted.length ≠ expected.length) :
    checkedUnordered op unit expected submitted p = .unknown :=
  mismatchedRangeBlocks op unit expected submitted p (fun hp => h hp.length_eq)

theorem boolForallOrder {α : Type} (expected submitted : List α) (p : α → Value Bool)
    (h : submitted.Perm expected) :
    checkedUnordered (· && ·) true expected submitted p =
      forallValue true (.known expected) p :=
  exactRangeAgrees _ _ Bool.and_comm Bool.and_assoc expected submitted p h

theorem boolExistsOrder {α : Type} (expected submitted : List α) (p : α → Value Bool)
    (h : submitted.Perm expected) :
    checkedUnordered (· || ·) false expected submitted p =
      existsValue true (.known expected) p :=
  exactRangeAgrees _ _ Bool.or_comm Bool.or_assoc expected submitted p h

theorem supportAndComm (a b : Support) : supportAnd a b = supportAnd b a := by
  cases a with
  | mk ap an =>
    cases b with
    | mk bp bn => simp [supportAnd,Bool.and_comm,Bool.or_comm]

theorem supportAndAssoc (a b c : Support) :
    supportAnd (supportAnd a b) c = supportAnd a (supportAnd b c) := by
  cases a with
  | mk ap an =>
    cases b with
    | mk bp bn =>
      cases c with
      | mk cp cn => simp [supportAnd,Bool.and_assoc,Bool.or_assoc]

theorem supportOrComm (a b : Support) : supportOr a b = supportOr b a := by
  cases a with
  | mk ap an =>
    cases b with
    | mk bp bn => simp [supportOr,Bool.and_comm,Bool.or_comm]

theorem supportOrAssoc (a b c : Support) :
    supportOr (supportOr a b) c = supportOr a (supportOr b c) := by
  cases a with
  | mk ap an =>
    cases b with
    | mk bp bn =>
      cases c with
      | mk cp cn => simp [supportOr,Bool.and_assoc,Bool.or_assoc]

theorem supportForallOrder {α : Type} (expected submitted : List α) (p : α → Value Support)
    (h : submitted.Perm expected) :
    checkedUnordered supportAnd ⟨true,false⟩ expected submitted p =
      supportForallValue true (.known expected) p :=
  exactRangeAgrees _ _ supportAndComm supportAndAssoc expected submitted p h

theorem supportExistsOrder {α : Type} (expected submitted : List α) (p : α → Value Support)
    (h : submitted.Perm expected) :
    checkedUnordered supportOr ⟨false,true⟩ expected submitted p =
      supportExistsValue true (.known expected) p :=
  exactRangeAgrees _ _ supportOrComm supportOrAssoc expected submitted p h

#print axioms strictTwoComm
#print axioms strictTwoAssoc
#print axioms strictFoldPerm
#print axioms quantifierPerm
#print axioms mismatchedRangeBlocks
#print axioms exactRangeAgrees
#print axioms omittedMemberBlocks
#print axioms extraMemberBlocks
#print axioms wrongMultiplicityBlocks
#print axioms boolForallOrder
#print axioms boolExistsOrder
#print axioms supportAndComm
#print axioms supportAndAssoc
#print axioms supportOrComm
#print axioms supportOrAssoc
#print axioms supportForallOrder
#print axioms supportExistsOrder
end UIF.E67QuantifierPopulation
