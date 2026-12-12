import ValueInference

/- Recursive structural interpretation of a selected UIF type grammar.
   Raw values preserve storage order. Meaning uses extensional predicates,
   multiplicity functions and finite map graphs at EVERY nested type.
   Exact domain/predicate identity, decimal/quantity arithmetic, schema
   refinements and reference resolution remain independent obligations. -/
namespace UIF.RecursiveValueMeaning
open UIF.ValueInference

inductive Nonknown where
  | absent | unknown | withheld | invalid | notApplicable
  deriving DecidableEq

structure Ref where
  namespaceId : Nat
  kind : Nat
  logical : Nat
  revision : Nat
  deriving DecidableEq

inductive Ty where
  | integer | boolean | text | octets | reference | support
  | list (element : Ty)
  | set (element : Ty)
  | bag (element : Ty)
  | map (key value : Ty)

def Raw : Ty → Type
  | .integer => Sum Nonknown Int
  | .boolean => Sum Nonknown Bool
  | .text => Sum Nonknown (List Char)
  | .octets => Sum Nonknown (List UInt8)
  | .reference => Sum Nonknown Ref
  | .support => Sum Nonknown Support
  | .list t | .set t | .bag t => Sum Nonknown (List (Raw t))
  | .map k v => Sum Nonknown (List (Raw k × Raw v))

def Meaning : Ty → Type
  | .integer => Sum Nonknown Int
  | .boolean => Sum Nonknown Bool
  | .text => Sum Nonknown (List Char)
  | .octets => Sum Nonknown (List UInt8)
  | .reference => Sum Nonknown Ref
  | .support => Sum Nonknown Support
  | .list t => Sum Nonknown (List (Meaning t))
  | .set t => Sum Nonknown (Meaning t → Prop)
  | .bag t => Sum Nonknown (Meaning t → Nat)
  | .map k v => Sum Nonknown (Meaning k → Meaning v → Prop)

def mapSum {A B : Type} (f : A → B) : Sum Nonknown A → Sum Nonknown B
  | .inl s => .inl s
  | .inr v => .inr (f v)

def setMeaning {A : Type} (xs : List A) : A → Prop := fun x => x ∈ xs

noncomputable def bagMeaning {A : Type} (xs : List A) : A → Nat := by
  classical
  exact fun x => countOf x xs

def mapMeaning {K V : Type} (xs : List (K × V)) : K → V → Prop :=
  fun k v => (k,v) ∈ xs

noncomputable def denote : (t : Ty) → Raw t → Meaning t
  | .integer, x => x
  | .boolean, x => x
  | .text, x => x
  | .octets, x => x
  | .reference, x => x
  | .support, x => x
  | .list t, x => mapSum (fun xs => xs.map (denote t)) x
  | .set t, x => mapSum (fun xs => setMeaning (xs.map (denote t))) x
  | .bag t, x => mapSum (fun xs => bagMeaning (xs.map (denote t))) x
  | .map k v, x => mapSum (fun xs => mapMeaning (xs.map (fun p => (denote k p.1,denote v p.2)))) x

def semanticEq (t : Ty) (x y : Raw t) : Prop := denote t x = denote t y

theorem semanticRefl (t : Ty) (x : Raw t) : semanticEq t x x := rfl
theorem semanticSymm (t : Ty) (x y : Raw t) (h : semanticEq t x y) : semanticEq t y x := h.symm
theorem semanticTrans (t : Ty) (x y z : Raw t) (h : semanticEq t x y)
    (h' : semanticEq t y z) : semanticEq t x z := h.trans h'

theorem setMeaningExt {A : Type} (xs ys : List A)
    (h : ∀ x, x ∈ xs ↔ x ∈ ys) : setMeaning xs = setMeaning ys := by
  funext x
  exact propext (h x)

theorem bagMeaningExt {A : Type} (xs ys : List A)
    (h : xs.Perm ys) : bagMeaning xs = bagMeaning ys := by
  classical
  funext x
  exact bagPermutation h x

theorem mapMeaningExt {K V : Type} (xs ys : List (K × V))
    (h : ∀ k v, (k,v) ∈ xs ↔ (k,v) ∈ ys) : mapMeaning xs = mapMeaning ys := by
  funext k v
  exact propext (h k v)

theorem listMeaningExact (t : Ty) (xs ys : List (Raw t)) :
    semanticEq (.list t) (.inr xs) (.inr ys) ↔ xs.map (denote t) = ys.map (denote t) := by
  change Sum.inr (xs.map (denote t)) = Sum.inr (ys.map (denote t)) ↔ _
  exact ⟨Sum.inr.inj, congrArg Sum.inr⟩

theorem setMeaningExact (t : Ty) (xs ys : List (Raw t)) :
    semanticEq (.set t) (.inr xs) (.inr ys) ↔
      ∀ x, x ∈ xs.map (denote t) ↔ x ∈ ys.map (denote t) := by
  change Sum.inr (setMeaning (xs.map (denote t))) =
    Sum.inr (setMeaning (ys.map (denote t))) ↔ _
  constructor
  · intro h x
    have e := Sum.inr.inj h
    exact Iff.of_eq (congrFun e x)
  · intro h
    exact congrArg Sum.inr (setMeaningExt _ _ h)

theorem bagMeaningExact (t : Ty) (xs ys : List (Raw t)) :
    semanticEq (.bag t) (.inr xs) (.inr ys) ↔
      ∀ x, bagMeaning (xs.map (denote t)) x = bagMeaning (ys.map (denote t)) x := by
  change Sum.inr (bagMeaning (xs.map (denote t))) =
    Sum.inr (bagMeaning (ys.map (denote t))) ↔ _
  constructor
  · intro h x
    exact congrFun (Sum.inr.inj h) x
  · intro h
    exact congrArg Sum.inr (funext h)

theorem mapMeaningExact (k v : Ty) (xs ys : List (Raw k × Raw v)) :
    semanticEq (.map k v) (.inr xs) (.inr ys) ↔
      ∀ a b, (a,b) ∈ xs.map (fun p => (denote k p.1,denote v p.2)) ↔
             (a,b) ∈ ys.map (fun p => (denote k p.1,denote v p.2)) := by
  change Sum.inr (mapMeaning (xs.map (fun p => (denote k p.1,denote v p.2)))) =
    Sum.inr (mapMeaning (ys.map (fun p => (denote k p.1,denote v p.2)))) ↔ _
  constructor
  · intro h a b
    exact Iff.of_eq (congrFun (congrFun (Sum.inr.inj h) a) b)
  · intro h
    exact congrArg Sum.inr (mapMeaningExt _ _ h)

theorem setOrderIrrelevant (t : Ty) (xs ys : List (Raw t)) (h : xs.Perm ys) :
    semanticEq (.set t) (.inr xs) (.inr ys) := by
  apply (setMeaningExact t xs ys).mpr
  intro x
  exact (h.map (denote t)).mem_iff

theorem bagOrderIrrelevant (t : Ty) (xs ys : List (Raw t)) (h : xs.Perm ys) :
    semanticEq (.bag t) (.inr xs) (.inr ys) := by
  apply (bagMeaningExact t xs ys).mpr
  intro x
  exact congrFun (bagMeaningExt _ _ (h.map (denote t))) x

theorem mapOrderIrrelevant (k v : Ty) (xs ys : List (Raw k × Raw v))
    (h : xs.Perm ys) : semanticEq (.map k v) (.inr xs) (.inr ys) := by
  apply (mapMeaningExact k v xs ys).mpr
  intro a b
  exact (h.map (fun p => (denote k p.1,denote v p.2))).mem_iff

-- Deep knownness for the declared grammar; set elements and map keys
-- require established equality, not just a matching nonknown tag.
def deepKnown : (t : Ty) → Raw t → Prop
  | .integer, x => match x with | .inl _ => False | .inr _ => True
  | .boolean, x => match x with | .inl _ => False | .inr _ => True
  | .text, x => match x with | .inl _ => False | .inr _ => True
  | .octets, x => match x with | .inl _ => False | .inr _ => True
  | .reference, x => match x with | .inl _ => False | .inr _ => True
  | .support, x => match x with | .inl _ => False | .inr _ => True
  | .list t, x | .set t, x | .bag t, x =>
    match x with
    | .inl _ => False
    | .inr xs => ∀ a, a ∈ xs → deepKnown t a
  | .map k v, x =>
    match x with
    | .inl _ => False
    | .inr xs => ∀ a, a ∈ xs → deepKnown k a.1 ∧ deepKnown v a.2

def establishedEq (t : Ty) (x y : Raw t) : Prop :=
  deepKnown t x ∧ deepKnown t y ∧ semanticEq t x y

def uniqueSet (t : Ty) (xs : List (Raw t)) : Prop :=
  (∀ x, x ∈ xs → deepKnown t x) ∧ (xs.map (denote t)).Nodup

def uniqueMap (k v : Ty) (xs : List (Raw k × Raw v)) : Prop :=
  (∀ x, x ∈ xs → deepKnown k x.1) ∧ (xs.map (fun p => denote k p.1)).Nodup

theorem duplicateSemanticSetRejected (t : Ty) (x y : Raw t)
    (h : semanticEq t x y) : ¬ uniqueSet t [x,y] := by
  intro u
  have nd := u.2
  change denote t x = denote t y at h
  simp [h] at nd

theorem duplicateSemanticMapKeyRejected (k v : Ty) (a b : Raw k) (x y : Raw v)
    (h : semanticEq k a b) : ¬ uniqueMap k v [(a,x),(b,y)] := by
  intro u
  have nd := u.2
  change denote k a = denote k b at h
  simp [h] at nd

theorem unknownNotEstablished : ¬ establishedEq .integer (.inl .unknown) (.inl .unknown) :=
  fun h => h.1

-- Non-vacuous nested witness: equivalent differently ordered sets cannot be
-- used as two distinct map keys. This is not constructor equality.
def keyAB : Raw (.set .integer) := .inr [.inr 1,.inr 2]
def keyBA : Raw (.set .integer) := .inr [.inr 2,.inr 1]

theorem nestedKeysEqual : semanticEq (.set .integer) keyAB keyBA := by
  apply setOrderIrrelevant
  exact List.Perm.swap _ _ []

theorem nestedDuplicateRejected :
    ¬ uniqueMap (.set .integer) .boolean [(keyAB,.inr true),(keyBA,.inr false)] :=
  duplicateSemanticMapKeyRejected _ _ _ _ _ _ nestedKeysEqual

-- Structural projection into semantic meaning identifies all and only equal
-- denotations. A concrete external representation needs its own decoder.
def denotePredicate (t : Ty) (P : Meaning t → Prop) (x : Raw t) : Prop := P (denote t x)

theorem meaningPreservesPredicates (t : Ty) (x y : Raw t)
    (h : semanticEq t x y) (P : Meaning t → Prop) :
    denotePredicate t P x ↔ denotePredicate t P y := by
  change P (denote t x) ↔ P (denote t y)
  change denote t x = denote t y at h
  rw [h]

#print axioms semanticRefl
#print axioms semanticSymm
#print axioms semanticTrans
#print axioms setMeaningExt
#print axioms bagMeaningExt
#print axioms mapMeaningExt
#print axioms listMeaningExact
#print axioms setMeaningExact
#print axioms bagMeaningExact
#print axioms mapMeaningExact
#print axioms setOrderIrrelevant
#print axioms bagOrderIrrelevant
#print axioms mapOrderIrrelevant
#print axioms duplicateSemanticSetRejected
#print axioms duplicateSemanticMapKeyRejected
#print axioms unknownNotEstablished
#print axioms nestedKeysEqual
#print axioms nestedDuplicateRejected
#print axioms meaningPreservesPredicates
end UIF.RecursiveValueMeaning
