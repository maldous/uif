import E67ReferenceDenotation

/- C42 and C48 as graph extensions. The retained context can include any
   other fields, occurrence identifiers, or environment. D need not be local.
   Theorems quantify over semantic tuples, not byte-level encodings. -/
namespace UIF.Reduction
open UIF.E67ReferenceDenotation (Subject)
variable {X Y : Type}
def Graph (f : X → Y) := {p : X × Y // p.2 = f p.1}
def put (f : X → Y) (x : X) : Graph f := ⟨(x, f x), rfl⟩
def forget {f : X → Y} (g : Graph f) : X := g.val.1

theorem reduct (f : X → Y) (x : X) : forget (put f x) = x := rfl
theorem expansion (f : X → Y) (g : Graph f) : put f (forget g) = g :=
  Subtype.ext (Prod.ext rfl g.property.symm)
theorem uniqueExpansion (f : X → Y) (g h : Graph f) :
    forget g = forget h ↔ g = h := by
  constructor
  · intro e
    exact (expansion f g).symm.trans ((congrArg (put f) e).trans (expansion f h))
  exact fun e => congrArg forget e

theorem jointSat (f : X → Y) (D : Graph f → Prop) :
    (∃ g, D g) ↔ ∃ x, D (put f x) := by
  constructor
  · rintro ⟨g,h⟩
    exact ⟨forget g, by rw [expansion]; exact h⟩
  · rintro ⟨x,h⟩
    exact ⟨put f x,h⟩
theorem consequence (f : X → Y) (D Q : Graph f → Prop) :
    (∀ g, D g → Q g) ↔ ∀ x, D (put f x) → Q (put f x) := by
  constructor
  · exact fun h x => h (put f x)
  · intro h g
    have e := h (forget g)
    rw [expansion] at e
    exact e
theorem conservative (f : X → Y) (D Q : X → Prop) :
    (∀ g : Graph f, D (forget g) → Q (forget g)) ↔ (∀ x, D x → Q x) :=
  ⟨fun h x => h (put f x), fun h g => h (forget g)⟩

inductive Dep where
  | monotone | nonMonotone | absence
  deriving DecidableEq
def polarity (d : Dep × X) : Bool := decide (d.1 = .absence)
def localId (p : Subject × X) : Nat := p.1.logicalId

theorem writeRecovery (g : Graph (@localId X)) : put localId (forget g) = g :=
  expansion _ g
theorem dependencyRecovery (g : Graph (@polarity X)) : put polarity (forget g) = g :=
  expansion _ g
theorem polarityInsufficient :
    polarity (.monotone,()) = polarity (.nonMonotone,()) ∧
      Dep.monotone ≠ Dep.nonMonotone := by decide
theorem rawCollision (x : X) (f : X → Y) (y : Y) (bad : y ≠ f x) :
    (x,y).1 = (x,f x).1 ∧ (x,y) ≠ (x,f x) :=
  ⟨rfl,fun e => bad (congrArg Prod.snd e)⟩

/- Atomic admission of mutually referring declarations in the reference graph.
   Edges of trust/authority are deliberately separate from syntax dependencies. -/
def closed (s : X → Prop) (ref : X → X → Prop) :=
  ∀ a b, s a → ref a b → s b
theorem atomic (old batch : X → Prop) (ref : X → X → Prop)
    (prior : closed old ref) :
    closed (fun x => old x ∨ batch x) ref ↔
    ∀ a b, batch a → ref a b → old b ∨ batch b := by
  constructor
  · exact fun h a b ha e => h a b (.inr ha) e
  · intro h a b ha e
    cases ha with
    | inl ho => exact .inl (prior a b ho e)
    | inr hn => exact h a b hn e
theorem twoCycle :
    closed (fun _ : Bool => True) (fun a b => a ≠ b) ∧
    ∀ v : Bool, ¬ closed (fun x => x = v) (fun a b => a ≠ b) := by
  constructor
  · exact fun _ _ _ _ => trivial
  · intro v h
    have ne : v ≠ !v := by cases v <;> decide
    exact ne (h v (!v) rfl ne).symm
#print axioms reduct
#print axioms expansion
#print axioms uniqueExpansion
#print axioms jointSat
#print axioms consequence
#print axioms conservative
#print axioms writeRecovery
#print axioms dependencyRecovery
#print axioms polarityInsufficient
#print axioms rawCollision
#print axioms atomic
#print axioms twoCycle
end UIF.Reduction
