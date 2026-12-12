import E67RangeRepresentation

/- Scoped finite range selector over an independently fixed source
   population. Selection is established only when every predicate
   evaluation has known Boolean status. Actual catalogue source
   authentication, predicate AST decoding, and arbitrary domain
   conformance remain distinct obligations. -/
namespace UIF.E67RangeSelection
open UIF.E67TypedScalar
open UIF.E67ScalarStatusCorrespondence (status)
open UIF.E67FiniteQuantifiers (strictFold foldKnownIff)
open UIF.E67RangeRepresentation (RangeKind wellformed sameRange)

def isTrue : Value Bool → Bool
  | .known b => b
  | _ => false

theorem isTrueIff (v : Value Bool) : isTrue v = true ↔ v = .known true := by
  cases v with
  | known b => cases b <;> simp [isTrue]
  | invalid => simp [isTrue]
  | withheld => simp [isTrue]
  | unknown => simp [isTrue]
  | absent => simp [isTrue]
  | notApplicable => simp [isTrue]

def selected {α : Type} (xs : List α) (p : α → Value Bool) : Value (List α) :=
  match strictFold (· && ·) true (xs.map p) with
  | .known _ => .known (xs.filter (fun x => isTrue (p x)))
  | .invalid => .invalid
  | .withheld => .withheld
  | .unknown => .unknown
  | .absent => .absent
  | .notApplicable => .notApplicable

theorem selectedStatus {α : Type} (xs : List α) (p : α → Value Bool) :
    status (selected xs p) = status (strictFold (· && ·) true (xs.map p)) := by
  unfold selected
  cases strictFold (· && ·) true (xs.map p) <;> rfl

theorem knownSelectionIff {α : Type} (xs : List α) (p : α → Value Bool) :
    status (selected xs p) = .known ↔
      ∀ a, a ∈ xs → status (p a) = .known := by
  rw [selectedStatus,foldKnownIff]
  constructor
  · intro h a ha
    exact h (p a) (List.mem_map.mpr ⟨a,ha,rfl⟩)
  · intro h v hv
    obtain ⟨a,ha,he⟩ := List.mem_map.mp hv
    rw [← he]
    exact h a ha

theorem knownSelectionExact {α : Type} (xs ys : List α) (p : α → Value Bool)
    (h : selected xs p = .known ys) :
    ys = xs.filter (fun x => isTrue (p x)) := by
  cases hf : strictFold (· && ·) true (xs.map p) with
  | known b => simpa [selected,hf] using h.symm
  | invalid => simp [selected,hf] at h
  | withheld => simp [selected,hf] at h
  | unknown => simp [selected,hf] at h
  | absent => simp [selected,hf] at h
  | notApplicable => simp [selected,hf] at h

theorem selectedMembership {α : Type} (xs ys : List α) (p : α → Value Bool)
    (h : selected xs p = .known ys) (a : α) :
    a ∈ ys ↔ a ∈ xs ∧ p a = .known true := by
  rw [knownSelectionExact xs ys p h]
  simp [List.mem_filter,isTrueIff]

theorem unknownPredicateBlocks {α : Type} (xs : List α) (p : α → Value Bool)
    (a : α) (ha : a ∈ xs) (hn : status (p a) ≠ .known) (ys : List α) :
    selected xs p ≠ .known ys := by
  intro h
  have hk : status (selected xs p) = .known := by rw [h]; rfl
  exact hn ((knownSelectionIff xs p).mp hk a ha)

noncomputable def checkedSelection {α : Type} (kind : RangeKind)
    (expected submitted : List α) (p : α → Value Bool) : Value (List α) := by
  classical
  exact if wellformed kind expected ∧ wellformed kind submitted then
    if sameRange kind submitted expected then selected submitted p else .unknown
  else .invalid

theorem checkedSelectionKnownRequiresClosure {α : Type} (kind : RangeKind)
    (expected submitted ys : List α) (p : α → Value Bool)
    (h : checkedSelection kind expected submitted p = .known ys) :
    wellformed kind expected ∧ wellformed kind submitted ∧
      sameRange kind submitted expected ∧ selected submitted p = .known ys := by
  classical
  by_cases hw : wellformed kind expected ∧ wellformed kind submitted
  · by_cases he : sameRange kind submitted expected
    · exact ⟨hw.1,hw.2,he,by simpa [checkedSelection,hw,he] using h⟩
    · simp [checkedSelection,hw,he] at h
  · simp [checkedSelection,hw] at h

theorem checkedSelectionExactMembership {α : Type} (kind : RangeKind)
    (expected submitted ys : List α) (p : α → Value Bool)
    (h : checkedSelection kind expected submitted p = .known ys) (a : α) :
    a ∈ ys ↔ a ∈ expected ∧ p a = .known true := by
  obtain ⟨he,hs,hr,hp⟩ := checkedSelectionKnownRequiresClosure kind expected submitted ys p h
  have perm := UIF.E67RangeRepresentation.sameQualifiedRangePerm kind submitted expected hs he hr
  rw [selectedMembership submitted ys p hp,perm.mem_iff]

theorem incompleteSourceBlocks {α : Type} (kind : RangeKind)
    (expected submitted : List α) (p : α → Value Bool)
    (h : ¬ sameRange kind submitted expected) (ys : List α) :
    checkedSelection kind expected submitted p ≠ .known ys := by
  intro hk
  exact h (checkedSelectionKnownRequiresClosure kind expected submitted ys p hk).2.2.1

theorem trueFalseSelectionWitness :
    selected ([1,2,3] : List Nat) (fun x => .known (decide (x ≤ 2))) = .known [1,2] := rfl

theorem noPartialSelectionWitness :
    selected ([1,2] : List Nat) (fun x => if x = 1 then .known true else .unknown) = .unknown := rfl

#print axioms isTrueIff
#print axioms selectedStatus
#print axioms knownSelectionIff
#print axioms knownSelectionExact
#print axioms selectedMembership
#print axioms unknownPredicateBlocks
#print axioms checkedSelectionKnownRequiresClosure
#print axioms checkedSelectionExactMembership
#print axioms incompleteSourceBlocks
#print axioms trueFalseSelectionWitness
#print axioms noPartialSelectionWitness
end UIF.E67RangeSelection
