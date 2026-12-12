import ValueInference

/- Scoped C31 typed scalar expression denotation.  Intrinsically typed
   Boolean/integer syntax, explicit lexical parameter environment, strict
   ordinary operators and selected-branch evaluation. Int is mathematical
   integer, not a claim of qualified catalogue numeric bounds. No implicit
   global bindings, feature access, external queries or catalogue decoder. -/
namespace UIF.E67TypedScalar

inductive Value (α : Type) where
  | known : α → Value α
  | invalid | withheld | unknown | absent | notApplicable
  deriving DecidableEq

def strictOne {α β : Type} (f : α → β) : Value α → Value β
  | .known a => .known (f a)
  | .invalid => .invalid
  | .withheld => .withheld
  | _ => .unknown

def strictTwo {α β γ : Type} (f : α → β → γ) :
    Value α → Value β → Value γ
  | .invalid, _ | _, .invalid => .invalid
  | .withheld, _ | _, .withheld => .withheld
  | .known a, .known b => .known (f a b)
  | _, _ => .unknown

def select {α : Type} (c : Value Bool) (yes no : Unit → Value α) : Value α :=
  match c with
  | .known true => yes ()
  | .known false => no ()
  | .invalid => .invalid
  | .withheld => .withheld
  | _ => .unknown

inductive Expr : Type → Type 1 where
  | boolLit : Value Bool → Expr Bool
  | intLit : Value Int → Expr Int
  | boolVar : Nat → Expr Bool
  | intVar : Nat → Expr Int
  | boolNot : Expr Bool → Expr Bool
  | boolAnd : Expr Bool → Expr Bool → Expr Bool
  | boolOr : Expr Bool → Expr Bool → Expr Bool
  | intEq : Expr Int → Expr Int → Expr Bool
  | intLt : Expr Int → Expr Int → Expr Bool
  | intAdd : Expr Int → Expr Int → Expr Int
  | intSub : Expr Int → Expr Int → Expr Int
  | ite {α : Type} : Expr Bool → Expr α → Expr α → Expr α

structure Frame where
  bools : List (Value Bool)
  ints : List (Value Int)

def lookup {α : Type} (xs : List (Value α)) (i : Nat) : Value α :=
  (xs[i]?).getD .invalid

def eval (f : Frame) {α : Type} : Expr α → Value α
  | .boolLit b => b
  | .intLit n => n
  | .boolVar i => lookup f.bools i
  | .intVar i => lookup f.ints i
  | .boolNot x => strictOne Bool.not (eval f x)
  | .boolAnd a b => strictTwo (· && ·) (eval f a) (eval f b)
  | .boolOr a b => strictTwo (· || ·) (eval f a) (eval f b)
  | .intEq a b => strictTwo (fun x y => decide (x = y)) (eval f a) (eval f b)
  | .intLt a b => strictTwo (fun x y => decide (x < y)) (eval f a) (eval f b)
  | .intAdd a b => strictTwo (· + ·) (eval f a) (eval f b)
  | .intSub a b => strictTwo (· - ·) (eval f a) (eval f b)
  | .ite c a b => select (eval f c) (fun _ => eval f a) (fun _ => eval f b)

theorem strictInvalidLeft {α β γ : Type} (f : α → β → γ) (b : Value β) :
    strictTwo f .invalid b = .invalid := by cases b <;> rfl
theorem strictInvalidRight {α β γ : Type} (f : α → β → γ) (a : Value α) :
    strictTwo f a .invalid = .invalid := by cases a <;> rfl
theorem strictWithheldLeft {α β γ : Type} (f : α → β → γ) (b : Value β)
    (h : b ≠ .invalid) : strictTwo f .withheld b = .withheld := by
  cases b <;> simp_all [strictTwo]
theorem strictKnownIff {α β γ : Type} (f : α → β → γ)
    (a : Value α) (b : Value β) (c : γ) :
    strictTwo f a b = .known c ↔
      ∃ x y, a = .known x ∧ b = .known y ∧ f x y = c := by
  cases a <;> cases b <;> simp [strictTwo]

theorem missingBinding {α : Type} (xs : List (Value α)) (i : Nat)
    (h : xs.length ≤ i) : lookup xs i = .invalid := by
  simp [lookup,List.getElem?_eq_none_iff.mpr h]

theorem selectedTrue {α : Type} (f : Frame) (a b : Expr α) :
    eval f (.ite (.boolLit (.known true)) a b) = eval f a := rfl
theorem selectedFalse {α : Type} (f : Frame) (a b : Expr α) :
    eval f (.ite (.boolLit (.known false)) a b) = eval f b := rfl
theorem unknownEqualBranches {α : Type} (f : Frame) (a : Expr α) :
    eval f (.ite (.boolLit .unknown) a a) = .unknown := rfl
theorem unknownNegation (f : Frame) :
    eval f (.boolNot (.boolLit .unknown)) = .unknown := rfl
theorem unknownConjunction (f : Frame) :
    eval f (.boolAnd (.boolLit (.known false)) (.boolLit .unknown)) = .unknown := rfl

-- A constraint can establish truth only through an explicit known Boolean.
def established (f : Frame) (e : Expr Bool) : Prop := eval f e = .known true

theorem notKnownCannotEstablish (f : Frame) (e : Expr Bool)
    (h : eval f e = .withheld) : ¬ established f e := by
  simp [established,h]
theorem knownWitness : established ⟨[],[]⟩ (.intLt (.intLit (.known 1)) (.intLit (.known 2))) := by
  rfl

#print axioms strictInvalidLeft
#print axioms strictInvalidRight
#print axioms strictWithheldLeft
#print axioms strictKnownIff
#print axioms missingBinding
#print axioms selectedTrue
#print axioms selectedFalse
#print axioms unknownEqualBranches
#print axioms unknownNegation
#print axioms unknownConjunction
#print axioms notKnownCannotEstablish
#print axioms knownWitness
end UIF.E67TypedScalar
