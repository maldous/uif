import QualifiedValueProjection
import E67RangeRepresentation

/- C03/C31/C32 scoped recursively refined domain semantics for the
   existing arbitrary-depth Raw/Meaning grammar. Each node has a separate
   exact revision identifier and predicate on semantic meaning.
   Nonknown dispositions have no value payload and do not establish the
   predicate. This is not catalogue predicate AST decoding, reference
   resolution, complete primitive semantics or domain-identity projection. -/
namespace UIF.E67RecursiveDomain
open UIF.RecursiveValueMeaning
open UIF.QualifiedValueProjection (wellformed)

structure Local (t : Ty) where
  revision : Nat
  predicate : Meaning t → Prop

def Domain : Ty → Type
  | .integer => Local .integer
  | .boolean => Local .boolean
  | .text => Local .text
  | .octets => Local .octets
  | .reference => Local .reference
  | .support => Local .support
  | .list t => Local (.list t) × Domain t
  | .set t => Local (.set t) × Domain t
  | .bag t => Local (.bag t) × Domain t
  | .map k v => Local (.map k v) × Domain k × Domain v

def nodeSpec : (t : Ty) → Domain t → Local t
  | .integer,d => d
  | .boolean,d => d
  | .text,d => d
  | .octets,d => d
  | .reference,d => d
  | .support,d => d
  | .list _,d => d.1
  | .set _,d => d.1
  | .bag _,d => d.1
  | .map _ _,d => d.1

def rootKnown : (t : Ty) → Raw t → Prop
  | .integer,x => match x with | .inl _ => False | .inr _ => True
  | .boolean,x => match x with | .inl _ => False | .inr _ => True
  | .text,x => match x with | .inl _ => False | .inr _ => True
  | .octets,x => match x with | .inl _ => False | .inr _ => True
  | .reference,x => match x with | .inl _ => False | .inr _ => True
  | .support,x => match x with | .inl _ => False | .inr _ => True
  | .list _,x => match x with | .inl _ => False | .inr _ => True
  | .set _,x => match x with | .inl _ => False | .inr _ => True
  | .bag _,x => match x with | .inl _ => False | .inr _ => True
  | .map _ _,x => match x with | .inl _ => False | .inr _ => True

def localFits (t : Ty) (d : Local t) (x : Raw t) : Prop :=
  rootKnown t x → d.predicate (denote t x)

def fits : (t : Ty) → Domain t → Raw t → Prop
  | .integer,d,x => localFits .integer d x
  | .boolean,d,x => localFits .boolean d x
  | .text,d,x => localFits .text d x
  | .octets,d,x => localFits .octets d x
  | .reference,d,x => localFits .reference d x
  | .support,d,x => localFits .support d x
  | .list t,d,x => localFits (.list t) d.1 x ∧
    (match x with | .inl _ => True | .inr xs => ∀ a, a ∈ xs → fits t d.2 a)
  | .set t,d,x => localFits (.set t) d.1 x ∧
    (match x with | .inl _ => True | .inr xs => ∀ a, a ∈ xs → fits t d.2 a)
  | .bag t,d,x => localFits (.bag t) d.1 x ∧
    (match x with | .inl _ => True | .inr xs => ∀ a, a ∈ xs → fits t d.2 a)
  | .map k v,d,x => localFits (.map k v) d.1 x ∧
    (match x with
    | .inl _ => True
    | .inr xs => ∀ p, p ∈ xs → fits k d.2.1 p.1 ∧ fits v d.2.2 p.2)

def qualifies (t : Ty) (d : Domain t) (x : Raw t) : Prop :=
  wellformed t x ∧ fits t d x

def establishes (t : Ty) (d : Domain t) (x : Raw t) : Prop :=
  qualifies t d x ∧ rootKnown t x

theorem rootRequired (t : Ty) (d : Domain t) (x : Raw t)
    (h : fits t d x) : localFits t (nodeSpec t d) x := by
  cases t <;> simp only [fits,nodeSpec] at h ⊢
  all_goals first | exact h | exact h.1

theorem knownPredicateRequired (t : Ty) (d : Domain t) (x : Raw t)
    (h : establishes t d x) : (nodeSpec t d).predicate (denote t x) :=
  rootRequired t d x h.1.2 h.2

theorem nonknownCannotEstablish (t : Ty) (d : Domain t) (x : Raw t)
    (h : ¬ rootKnown t x) : ¬ establishes t d x := fun he => h he.2

theorem listChild (t : Ty) (d : Domain (.list t)) (xs : List (Raw t))
    (h : qualifies (.list t) d (.inr xs)) (a : Raw t) (ha : a ∈ xs) :
    qualifies t d.2 a :=
  ⟨h.1 a ha,h.2.2 a ha⟩

theorem setChild (t : Ty) (d : Domain (.set t)) (xs : List (Raw t))
    (h : qualifies (.set t) d (.inr xs)) (a : Raw t) (ha : a ∈ xs) :
    qualifies t d.2 a :=
  ⟨h.1.2 a ha,h.2.2 a ha⟩

theorem bagChild (t : Ty) (d : Domain (.bag t)) (xs : List (Raw t))
    (h : qualifies (.bag t) d (.inr xs)) (a : Raw t) (ha : a ∈ xs) :
    qualifies t d.2 a :=
  ⟨h.1 a ha,h.2.2 a ha⟩

theorem mapChildren (k v : Ty) (d : Domain (.map k v))
    (xs : List (Raw k × Raw v)) (h : qualifies (.map k v) d (.inr xs))
    (p : Raw k × Raw v) (hp : p ∈ xs) :
    qualifies k d.2.1 p.1 ∧ qualifies v d.2.2 p.2 :=
  ⟨⟨(h.1.2 p hp).1,(h.2.2 p hp).1⟩,
   ⟨(h.1.2 p hp).2,(h.2.2 p hp).2⟩⟩

theorem badListChildRejects (t : Ty) (d : Domain (.list t))
    (xs : List (Raw t)) (a : Raw t) (ha : a ∈ xs)
    (hn : ¬ qualifies t d.2 a) : ¬ qualifies (.list t) d (.inr xs) :=
  fun h => hn (listChild t d xs h a ha)

theorem duplicateSetRejects (t : Ty) (d : Domain (.set t)) (a b : Raw t)
    (he : semanticEq t a b) : ¬ qualifies (.set t) d (.inr [a,b]) :=
  fun h => UIF.QualifiedValueProjection.wellformedSetRejectsDuplicates t a b he h.1

theorem duplicateMapRejects (k v : Ty) (d : Domain (.map k v))
    (a b : Raw k) (x y : Raw v) (he : semanticEq k a b) :
    ¬ qualifies (.map k v) d (.inr [(a,x),(b,y)]) :=
  fun h => UIF.QualifiedValueProjection.wellformedMapRejectsDuplicates k v a b x y he h.1

def bounded (revision : Nat) (lo hi : Int) : Domain .integer :=
  ⟨revision,fun m => match m with | .inr n => lo ≤ n ∧ n ≤ hi | .inl _ => False⟩

def nested : Domain (.list (.list .integer)) :=
  (⟨3,fun _ => True⟩,(⟨2,fun _ => True⟩,bounded 1 0 10))

theorem boundedKnownIff (revision : Nat) (lo hi n : Int) :
    establishes .integer (bounded revision lo hi) (.inr n) ↔ lo ≤ n ∧ n ≤ hi := by
  simp [establishes,qualifies,wellformed,fits,localFits,rootKnown,bounded,denote]

theorem boundedInconsistentNoKnown (revision : Nat) (lo hi : Int) (h : hi < lo) (n : Int) :
    ¬ establishes .integer (bounded revision lo hi) (.inr n) := by
  intro he
  have hb := (boundedKnownIff revision lo hi n).mp he
  omega

theorem nestedWitness :
    establishes (.list (.list .integer)) nested (.inr [.inr [.inr 4]]) := by
  refine ⟨⟨?_,?_⟩,trivial⟩
  · intro a ha
    have he := List.mem_singleton.mp ha
    subst a
    intro b _
    trivial
  · refine ⟨fun _ => trivial,?_⟩
    intro a ha
    have he := List.mem_singleton.mp ha
    subst a
    refine ⟨fun _ => trivial,?_⟩
    intro b hb
    have he := List.mem_singleton.mp hb
    subst b
    exact ((boundedKnownIff 1 0 10 4).mpr (by decide)).1.2

theorem nestedBadValueRejects :
    ¬ qualifies (.list (.list .integer)) nested (.inr [.inr [.inr 11]]) := by
  intro h
  have h1 := listChild (.list .integer) nested _ h (.inr [.inr 11]) (List.mem_singleton.mpr rfl)
  have h2 := listChild .integer nested.2 _ h1 (.inr 11) (List.mem_singleton.mpr rfl)
  have h3 : establishes .integer (bounded 1 0 10) (.inr 11) := ⟨h2,trivial⟩
  have hb := (boundedKnownIff 1 0 10 11).mp h3
  omega

#print axioms rootRequired
#print axioms knownPredicateRequired
#print axioms nonknownCannotEstablish
#print axioms listChild
#print axioms setChild
#print axioms bagChild
#print axioms mapChildren
#print axioms badListChildRejects
#print axioms duplicateSetRejects
#print axioms duplicateMapRejects
#print axioms boundedKnownIff
#print axioms boundedInconsistentNoKnown
#print axioms nestedWitness
#print axioms nestedBadValueRejects
end UIF.E67RecursiveDomain
