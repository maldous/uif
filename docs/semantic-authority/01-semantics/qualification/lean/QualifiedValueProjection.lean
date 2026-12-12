import RecursiveValueMeaning

/- Projection on the valid domain, rather than all raw syntax.
   Primitive domain predicates and exact reference resolution are separate
   obligations. The grammar is the arbitrary-depth structural grammar
   of RecursiveValueMeaning. -/
namespace UIF.QualifiedValueProjection
open UIF.RecursiveValueMeaning

def wellformed : (t : Ty) → Raw t → Prop
  | .integer, _ => True
  | .boolean, _ => True
  | .text, _ => True
  | .octets, _ => True
  | .reference, _ => True
  | .support, _ => True
  | .list t, x | .bag t, x =>
    match x with
    | .inl _ => True
    | .inr xs => ∀ v, v ∈ xs → wellformed t v
  | .set t, x =>
    match x with
    | .inl _ => True
    | .inr xs => uniqueSet t xs ∧ ∀ v, v ∈ xs → wellformed t v
  | .map k v, x =>
    match x with
    | .inl _ => True
    | .inr xs => uniqueMap k v xs ∧
      ∀ p, p ∈ xs → wellformed k p.1 ∧ wellformed v p.2

def validEq (t : Ty) (x y : Raw t) : Prop :=
  wellformed t x ∧ wellformed t y ∧ establishedEq t x y

theorem validEqSymmetric (t : Ty) (x y : Raw t) (h : validEq t x y) :
    validEq t y x :=
  ⟨h.2.1,h.1,h.2.2.2.1,h.2.2.1,semanticSymm t x y h.2.2.2.2⟩

theorem validEqTransitive (t : Ty) (x y z : Raw t)
    (h : validEq t x y) (h' : validEq t y z) : validEq t x z :=
  ⟨h.1,h'.2.1,h.2.2.1,h'.2.2.2.1,
    semanticTrans t x y z h.2.2.2.2 h'.2.2.2.2⟩

theorem wellformedSetRejectsDuplicates (t : Ty) (x y : Raw t)
    (h : semanticEq t x y) : ¬ wellformed (.set t) (.inr [x,y]) := by
  intro hw
  exact duplicateSemanticSetRejected t x y h hw.1

theorem wellformedMapRejectsDuplicates (k v : Ty) (a b : Raw k) (x y : Raw v)
    (h : semanticEq k a b) : ¬ wellformed (.map k v) (.inr [(a,x),(b,y)]) := by
  intro hw
  exact duplicateSemanticMapKeyRejected k v a b x y h hw.1

def single : Raw (.set .integer) := .inr [.inr 1]
def duplicate : Raw (.set .integer) := .inr [.inr 1,.inr 1]

theorem malformedMayShareMeaning :
    semanticEq (.set .integer) single duplicate := by
  apply (setMeaningExact .integer _ _).mpr
  intro x
  change x ∈ ([denote .integer (.inr 1)] : List (Meaning .integer)) ↔
    x ∈ [denote .integer (.inr 1),denote .integer (.inr 1)]
  simp only [List.mem_cons,List.not_mem_nil,or_false,or_self]

theorem singleWellformed : wellformed (.set .integer) single := by
  change uniqueSet .integer [(.inr 1 : Raw .integer)] ∧
    (∀ v, v ∈ [(.inr 1 : Raw .integer)] → wellformed .integer v)
  refine ⟨⟨?_,?_⟩,?_⟩
  · intro v hv
    have he : v = (.inr 1 : Raw .integer) := List.mem_singleton.mp hv
    subst v
    trivial
  · change ([denote .integer (.inr 1)] : List (Meaning .integer)).Nodup
    simp
  · intro _ _
    trivial

theorem duplicateMalformed : ¬ wellformed (.set .integer) duplicate :=
  wellformedSetRejectsDuplicates .integer _ _ (semanticRefl .integer _)

theorem malformedCannotQualify :
    ¬ validEq (.set .integer) single duplicate :=
  fun h => duplicateMalformed h.2.1

-- The internal semantic projection domain is the IMAGE of wellformed
-- raw values. Arbitrary infinite predicates are not admitted as finite
-- set/map payloads merely because Meaning can denote them.
abbrev QualifiedRaw (t : Ty) := {x : Raw t // wellformed t x}
def QualifiedMeaning (t : Ty) :=
  {m : Meaning t // ∃ x : Raw t, wellformed t x ∧ denote t x = m}

noncomputable def project (t : Ty) (x : QualifiedRaw t) : QualifiedMeaning t :=
  ⟨denote t x.val,⟨x.val,x.property,rfl⟩⟩

noncomputable def inverse (t : Ty) (m : QualifiedMeaning t) : QualifiedRaw t :=
  ⟨Classical.choose m.property,(Classical.choose_spec m.property).1⟩

theorem forwardInverse (t : Ty) (m : QualifiedMeaning t) :
    project t (inverse t m) = m := by
  apply Subtype.ext
  exact (Classical.choose_spec m.property).2

theorem inverseForwardSemantic (t : Ty) (x : QualifiedRaw t) :
    semanticEq t (inverse t (project t x)).val x.val :=
  (Classical.choose_spec (project t x).property).2

theorem projectionExactSemantic (t : Ty) (x y : QualifiedRaw t) :
    project t x = project t y ↔ semanticEq t x.val y.val := by
  constructor
  · intro h
    exact congrArg Subtype.val h
  · intro h
    exact Subtype.ext h

theorem projectionPredicatePreserved (t : Ty) (x : QualifiedRaw t)
    (p : Meaning t → Prop) :
    p (denote t (inverse t (project t x)).val) ↔ p (denote t x.val) :=
  meaningPreservesPredicates t _ _ (inverseForwardSemantic t x) p

def witness : (t : Ty) → Raw t
  | .integer => .inr 0
  | .boolean => .inr false
  | .text => .inr []
  | .octets => .inr []
  | .reference => .inr ⟨0,0,0,0⟩
  | .support => .inr ⟨false,false⟩
  | .list _ => .inr []
  | .bag _ => .inr []
  | .set _ => .inr []
  | .map _ _ => .inr []

theorem grammarInhabited (t : Ty) :
    wellformed t (witness t) ∧ deepKnown t (witness t) := by
  cases t <;> simp [witness,wellformed,deepKnown,uniqueSet,uniqueMap]

theorem projectionDomainNonvacuous (t : Ty) : Nonempty (QualifiedMeaning t) :=
  ⟨project t ⟨witness t,(grammarInhabited t).1⟩⟩

#print axioms validEqSymmetric
#print axioms validEqTransitive
#print axioms wellformedSetRejectsDuplicates
#print axioms wellformedMapRejectsDuplicates
#print axioms malformedMayShareMeaning
#print axioms singleWellformed
#print axioms duplicateMalformed
#print axioms malformedCannotQualify
#print axioms forwardInverse
#print axioms inverseForwardSemantic
#print axioms projectionExactSemantic
#print axioms projectionPredicatePreserved
#print axioms grammarInhabited
#print axioms projectionDomainNonvacuous
end UIF.QualifiedValueProjection
