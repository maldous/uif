import Std

/- Boolean fragment of the E67 finite lowering. Atoms denote separately
   qualified typed comparisons. Theorems quantify over every atom valuation
   and finite list. SMT-LIB text parsing and the Python generator are not
   established by these lemmas. -/
namespace UIF.E67BooleanLowering

inductive Formula (Atom : Type) where
  | atom : Atom → Formula Atom
  | lit : Bool → Formula Atom
  | neg : Formula Atom → Formula Atom
  | conj : Formula Atom → Formula Atom → Formula Atom
  | disj : Formula Atom → Formula Atom → Formula Atom
  deriving Repr

def eval {Atom : Type} (v : Atom → Bool) : Formula Atom → Bool
  | .atom a => v a
  | .lit b => b
  | .neg p => !(eval v p)
  | .conj p q => eval v p && eval v q
  | .disj p q => eval v p || eval v q

def lowerAll {Atom : Type} : List (Formula Atom) → Formula Atom
  | [] => .lit true
  | p :: ps => .conj p (lowerAll ps)

def lowerAny {Atom : Type} : List (Formula Atom) → Formula Atom
  | [] => .lit false
  | p :: ps => .disj p (lowerAny ps)

theorem allCorrect {Atom : Type} (v : Atom → Bool) (ps : List (Formula Atom)) :
    eval v (lowerAll ps) = ps.all (eval v) := by
  induction ps with
  | nil => rfl
  | cons p ps ih => simp only [lowerAll,eval,List.all_cons,ih]

theorem anyCorrect {Atom : Type} (v : Atom → Bool) (ps : List (Formula Atom)) :
    eval v (lowerAny ps) = ps.any (eval v) := by
  induction ps with
  | nil => rfl
  | cons p ps ih => simp only [lowerAny,eval,List.any_cons,ih]

theorem allMembership {Atom : Type} (v : Atom → Bool) (ps : List (Formula Atom)) :
    eval v (lowerAll ps) = true ↔ ∀ p, p ∈ ps → eval v p = true := by
  rw [allCorrect]
  exact List.all_eq_true

theorem anyMembership {Atom : Type} (v : Atom → Bool) (ps : List (Formula Atom)) :
    eval v (lowerAny ps) = true ↔ ∃ p, p ∈ ps ∧ eval v p = true := by
  rw [anyCorrect]
  exact List.any_eq_true

def lowerImp {Atom : Type} (p q : Formula Atom) : Formula Atom :=
  .disj (.neg p) q

def lowerIff {Atom : Type} (p q : Formula Atom) : Formula Atom :=
  .conj (lowerImp p q) (lowerImp q p)

theorem impCorrect {Atom : Type} (v : Atom → Bool) (p q : Formula Atom) :
    eval v (lowerImp p q) = true ↔ (eval v p = true → eval v q = true) := by
  cases hp : eval v p <;> cases hq : eval v q <;> simp [lowerImp,eval,hp,hq]

theorem iffCorrect {Atom : Type} (v : Atom → Bool) (p q : Formula Atom) :
    eval v (lowerIff p q) = true ↔ eval v p = eval v q := by
  cases hp : eval v p <;> cases hq : eval v q <;> simp [lowerIff,lowerImp,eval,hp,hq]

#print axioms allCorrect
#print axioms anyCorrect
#print axioms allMembership
#print axioms anyMembership
#print axioms impCorrect
#print axioms iffCorrect
end UIF.E67BooleanLowering
