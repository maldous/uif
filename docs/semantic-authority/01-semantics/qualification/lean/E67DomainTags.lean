import E67RecursiveDomain

/- C03/C31/C32: exact recursively supplied domain tag tree for the
   selected structural value grammar. The expected tree is constructed
   from the declared domain and raw shape, independently of supplied tags.
   Natural revision tokens stand for exact independently resolved identities.
   This is not a proof of catalogue decoding or trust in that resolution. -/
namespace UIF.E67DomainTags
open UIF.RecursiveValueMeaning
open UIF.E67RecursiveDomain

inductive Tags where
  | node : Nat → List Tags → Tags

def root : Tags → Nat
  | .node n _ => n

def children : Tags → List Tags
  | .node _ xs => xs

def expected : (t : Ty) → Domain t → Raw t → Tags
  | .integer,d,_ => .node d.revision []
  | .boolean,d,_ => .node d.revision []
  | .text,d,_ => .node d.revision []
  | .octets,d,_ => .node d.revision []
  | .reference,d,_ => .node d.revision []
  | .support,d,_ => .node d.revision []
  | .list t,d,x => .node d.1.revision
    (match x with | .inl _ => [] | .inr xs => xs.map (expected t d.2))
  | .set t,d,x => .node d.1.revision
    (match x with | .inl _ => [] | .inr xs => xs.map (expected t d.2))
  | .bag t,d,x => .node d.1.revision
    (match x with | .inl _ => [] | .inr xs => xs.map (expected t d.2))
  | .map k v,d,x => .node d.1.revision
    (match x with
    | .inl _ => []
    | .inr xs => xs.flatMap (fun p => [expected k d.2.1 p.1,expected v d.2.2 p.2]))

def exactTags (t : Ty) (d : Domain t) (x : Raw t) (submitted : Tags) : Prop :=
  submitted = expected t d x

def qualified (t : Ty) (d : Domain t) (x : Raw t) (submitted : Tags) : Prop :=
  exactTags t d x submitted ∧ qualifies t d x

theorem expectedRoot (t : Ty) (d : Domain t) (x : Raw t) :
    root (expected t d x) = (nodeSpec t d).revision := by
  cases t <;> rfl

theorem rootIdentityRequired (t : Ty) (d : Domain t) (x : Raw t) (s : Tags)
    (h : qualified t d x s) :
    root s = (nodeSpec t d).revision := by
  rw [h.1]
  exact expectedRoot t d x

theorem wrongRootRejected (t : Ty) (d : Domain t) (x : Raw t) (s : Tags)
    (h : root s ≠ (nodeSpec t d).revision) : ¬ qualified t d x s :=
  fun hq => h (rootIdentityRequired t d x s hq)

theorem exactListChildren (t : Ty) (d : Domain (.list t)) (xs : List (Raw t))
    (s : Tags) (h : qualified (.list t) d (.inr xs) s) :
    children s = xs.map (expected t d.2) := by
  rw [h.1]
  rfl

theorem exactSetChildren (t : Ty) (d : Domain (.set t)) (xs : List (Raw t))
    (s : Tags) (h : qualified (.set t) d (.inr xs) s) :
    children s = xs.map (expected t d.2) := by
  rw [h.1]
  rfl

theorem exactBagChildren (t : Ty) (d : Domain (.bag t)) (xs : List (Raw t))
    (s : Tags) (h : qualified (.bag t) d (.inr xs) s) :
    children s = xs.map (expected t d.2) := by
  rw [h.1]
  rfl

theorem exactMapChildren (k v : Ty) (d : Domain (.map k v))
    (xs : List (Raw k × Raw v)) (s : Tags)
    (h : qualified (.map k v) d (.inr xs) s) :
    children s = xs.flatMap (fun p => [expected k d.2.1 p.1,expected v d.2.2 p.2]) := by
  rw [h.1]
  rfl

theorem listChildQualified (t : Ty) (d : Domain (.list t)) (xs : List (Raw t))
    (s : Tags) (h : qualified (.list t) d (.inr xs) s)
    (a : Raw t) (ha : a ∈ xs) :
    expected t d.2 a ∈ children s ∧ qualified t d.2 a (expected t d.2 a) := by
  constructor
  · rw [exactListChildren t d xs s h]
    exact List.mem_map.mpr ⟨a,ha,rfl⟩
  · exact ⟨rfl,listChild t d xs h.2 a ha⟩

theorem wrongListLengthRejected (t : Ty) (d : Domain (.list t))
    (xs : List (Raw t)) (s : Tags) (h : (children s).length ≠ xs.length) :
    ¬ qualified (.list t) d (.inr xs) s := by
  intro hq
  apply h
  rw [exactListChildren t d xs s hq,List.length_map]

theorem nonknownListNoChildren (t : Ty) (d : Domain (.list t))
    (n : Nonknown) (s : Tags) (h : qualified (.list t) d (.inl n) s) :
    children s = [] := by
  rw [h.1]
  rfl

def goodTags : Tags := .node 3 [.node 2 [.node 1 []]]
def badTags : Tags := .node 3 [.node 2 [.node 99 []]]

theorem nestedTagWitness :
    qualified (.list (.list .integer)) nested (.inr [.inr [.inr 4]]) goodTags :=
  ⟨rfl,nestedWitness.1⟩

theorem wrongNestedTagRejected :
    ¬ qualified (.list (.list .integer)) nested (.inr [.inr [.inr 4]]) badTags := by
  intro h
  have he : badTags = goodTags := h.1
  have e1 := congrArg children he
  have e2 := List.cons.inj e1
  have e3 := congrArg children e2.1
  have e4 := List.cons.inj e3
  have e5 := congrArg root e4.1
  change (99 : Nat) = 1 at e5
  contradiction

#print axioms expectedRoot
#print axioms rootIdentityRequired
#print axioms wrongRootRejected
#print axioms exactListChildren
#print axioms exactSetChildren
#print axioms exactBagChildren
#print axioms exactMapChildren
#print axioms listChildQualified
#print axioms wrongListLengthRejected
#print axioms nonknownListNoChildren
#print axioms nestedTagWitness
#print axioms wrongNestedTagRejected
end UIF.E67DomainTags
