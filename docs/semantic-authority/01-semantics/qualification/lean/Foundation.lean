import Std

/- RC4.2 proof profile. The constructors below describe a restricted finite
   recursive value syntax, not all catalogue ValueDomain predicates.
   References use abstract exact identity components, not a resolver. -/
namespace UIF.Foundation

inductive Nonknown where
  | unknown | absent | withheld | invalid | inapplicable

inductive Value where
  | integer (n : Int)
  | boolean (b : Bool)
  | reference (ns kind logical revision : Nat)
  | nonknown (status : Nonknown)
  | nil
  | cons (head tail : Value)
  | list (items : Value)
  | bag (items : Value)
  | set (items : Value)
  | mapNil
  | mapCons (key payload tail : Value)
  | map (items : Value)

inductive Tree where
  | i (n : Int)
  | b (value : Bool)
  | r (ns kind logical revision : Nat)
  | tag (status : Nonknown)
  | endSeq
  | nextSeq (head tail : Tree)
  | l (items : Tree)
  | g (items : Tree)
  | s (items : Tree)
  | endMap
  | nextMap (key payload tail : Tree)
  | m (items : Tree)

def encode : Value → Tree
  | .integer n => .i n
  | .boolean b => .b b
  | .reference n k l r => .r n k l r
  | .nonknown s => .tag s
  | .nil => .endSeq
  | .cons h t => .nextSeq (encode h) (encode t)
  | .list v => .l (encode v)
  | .bag v => .g (encode v)
  | .set v => .s (encode v)
  | .mapNil => .endMap
  | .mapCons k v t => .nextMap (encode k) (encode v) (encode t)
  | .map v => .m (encode v)

def decode : Tree → Value
  | .i n => .integer n
  | .b b => .boolean b
  | .r n k l r => .reference n k l r
  | .tag s => .nonknown s
  | .endSeq => .nil
  | .nextSeq h t => .cons (decode h) (decode t)
  | .l v => .list (decode v)
  | .g v => .bag (decode v)
  | .s v => .set (decode v)
  | .endMap => .mapNil
  | .nextMap k v t => .mapCons (decode k) (decode v) (decode t)
  | .m v => .map (decode v)

-- All finite terms, with no depth or length cutoff.
theorem decodeEncode (v : Value) : decode (encode v) = v := by
  induction v <;> simp [encode, decode, *]

theorem encodeDecode (t : Tree) : encode (decode t) = t := by
  induction t <;> simp [encode, decode, *]

theorem encodeInjective {a b : Value} (h : encode a = encode b) : a = b := by
  have hd := congrArg decode h
  simpa only [decodeEncode] using hd

-- Any declared semantic relation is preserved under its transported interpretation.
-- This does not prove that a concrete external implementation uses that relation.
def treeRelation (R : Value → Value → Prop) (a b : Tree) : Prop :=
  R (decode a) (decode b)

theorem relationPreservation (R : Value → Value → Prop) (a b : Value) :
    treeRelation R (encode a) (encode b) ↔ R a b := by
  simp only [treeRelation, decodeEncode]

theorem predicatePreservation (P : Value → Prop) (a : Value) :
    P (decode (encode a)) ↔ P a := by rw [decodeEncode]

inductive Ty where
  | integer | boolean | reference
  | list (element : Ty)
  | set (element : Ty)
  | bag (element : Ty)
  | map (key payload : Ty)

-- A deliberately selected homogeneous structural type profile.
-- Set/map equality, uniqueness and user-defined domain predicates are separate obligations.
mutual
  inductive Conforms : Ty → Value → Prop where
    | integer (n : Int) : Conforms .integer (.integer n)
    | boolean (b : Bool) : Conforms .boolean (.boolean b)
    | reference (n k l r : Nat) : Conforms .reference (.reference n k l r)
    | list {t : Ty} {v : Value} : SequenceConforms t v → Conforms (.list t) (.list v)
    | set {t : Ty} {v : Value} : SequenceConforms t v → Conforms (.set t) (.set v)
    | bag {t : Ty} {v : Value} : SequenceConforms t v → Conforms (.bag t) (.bag v)
    | map {k t : Ty} {v : Value} : MapConforms k t v → Conforms (.map k t) (.map v)
  inductive SequenceConforms : Ty → Value → Prop where
    | nil (t : Ty) : SequenceConforms t .nil
    | cons {t : Ty} {h tail : Value} : Conforms t h → SequenceConforms t tail →
        SequenceConforms t (.cons h tail)
  inductive MapConforms : Ty → Ty → Value → Prop where
    | nil (k t : Ty) : MapConforms k t .mapNil
    | cons {k t : Ty} {key value tail : Value} : Conforms k key → Conforms t value →
        MapConforms k t tail → MapConforms k t (.mapCons key value tail)
end

-- Non-vacuity for all finite structural types of this grammar, not arbitrary constrained types.
theorem structuralInhabitant (t : Ty) : ∃ v, Conforms t v := by
  cases t with
  | integer => exact ⟨.integer 0, Conforms.integer 0⟩
  | boolean => exact ⟨.boolean false, Conforms.boolean false⟩
  | reference => exact ⟨.reference 0 0 0 0, Conforms.reference 0 0 0 0⟩
  | list t => exact ⟨.list .nil, Conforms.list (SequenceConforms.nil t)⟩
  | set t => exact ⟨.set .nil, Conforms.set (SequenceConforms.nil t)⟩
  | bag t => exact ⟨.bag .nil, Conforms.bag (SequenceConforms.nil t)⟩
  | map k t => exact ⟨.map .mapNil, Conforms.map (MapConforms.nil k t)⟩

theorem conformanceRoundTrip {t : Ty} {v : Value} (h : Conforms t v) :
    Conforms t (decode (encode v)) := by
  rw [decodeEncode]
  exact h

inductive Facet where
  | existence | identity | payload | status | cardinality | provenance | digest | relationship | derivedResult
  deriving DecidableEq

abbrev Mask := Facet → Bool
abbrev State := Facet → Int

-- Fixed conservative dependency profile matching the earlier finite release model.
-- Dependencies are stipulated for this profile, not inferred for arbitrary expressions.
def closure (m : Mask) (f : Facet) : Bool :=
  m f && (match f with
    | .existence | .derivedResult => true
    | .identity | .payload | .status => m .existence
    | .cardinality | .digest => m .existence && m .payload
    | .provenance | .relationship => m .existence && m .identity)

theorem closureSubset (m : Mask) (f : Facet) (h : closure m f = true) :
    m f = true := by
  cases hf : m f <;> simp [closure, hf] at h ⊢

theorem closureIdempotent (m : Mask) (f : Facet) :
    closure (closure m) f = closure m f := by
  cases he : m .existence <;> cases hi : m .identity <;>
    cases hp : m .payload <;> cases f <;> simp [closure, he, hi, hp]

structure Gate where
  competent : Bool
  complete : Bool
  scope : Bool
  obligations : Bool
  permit : Bool

def release (g : Gate) (m : Mask) (f : Facet) : Bool :=
  (g.competent && g.complete && g.scope && g.obligations && g.permit) && closure m f

theorem denialWithholds (g : Gate) (m : Mask) (f : Facet)
    (h : g.permit = false) : release g m f = false := by
  simp [release, h]

theorem incompleteWithholds (g : Gate) (m : Mask) (f : Facet)
    (h : g.complete = false) : release g m f = false := by
  simp [release, h]

inductive Observation where
  | withheld
  | observed (value : Int)

def observe (g : Gate) (m : Mask) (s : State) (f : Facet) : Observation :=
  if release g m f then .observed (s f) else .withheld

def LowEq (g : Gate) (m : Mask) (x y : State) : Prop :=
  ∀ f, release g m f = true → x f = y f

-- Unbounded facet values and all masks; a single independently fixed public slot.
theorem observerNoninterference (g : Gate) (m : Mask) (x y : State)
    (h : LowEq g m x y) (f : Facet) :
    observe g m x f = observe g m y f := by
  by_cases hr : release g m f = true
  · simp [observe, hr, h f hr]
  · simp [observe, hr]

-- Example derived result whose inputs are both independently released.
theorem derivedSumPreserved (g : Gate) (m : Mask) (x y : State)
    (h : LowEq g m x y)
    (hp : release g m .payload = true) (hc : release g m .cardinality = true) :
    x .payload + x .cardinality = y .payload + y .cardinality := by
  rw [h .payload hp, h .cardinality hc]

#print axioms decodeEncode
#print axioms encodeDecode
#print axioms encodeInjective
#print axioms relationPreservation
#print axioms predicatePreservation
#print axioms structuralInhabitant
#print axioms conformanceRoundTrip
#print axioms closureSubset
#print axioms closureIdempotent
#print axioms denialWithholds
#print axioms incompleteWithholds
#print axioms observerNoninterference
#print axioms derivedSumPreserved

end UIF.Foundation
