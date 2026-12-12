import E67RecursiveDomain
import E67ScalarClosure

/- C03/C31 scoped connection of a mathematical domain predicate to the
   checked typed scalar AST. One integer or Boolean value parameter is
   explicitly bound; all remaining parameters come from a fixed frame.
   The selected fragment uses the existing mathematical integer and
   Boolean carriers. No exact catalogue decoding or all-domain
   expression translation is asserted. -/
namespace UIF.E67DomainExpression
open UIF.RecursiveValueMeaning (Ty Raw Meaning denote)
open UIF.E67RecursiveDomain (Domain establishes qualifies fits localFits rootKnown)
open UIF.E67TypedScalar (Value Expr Frame)
open UIF.E67ScalarClosure (Shape checkedEval)

def intPredicate (s : Shape) (f : Frame) (body : Expr Bool) (n : Int) : Prop :=
  checkedEval ⟨s.boolCount,s.intCount+1⟩
    ⟨f.bools,.known n :: f.ints⟩ body = .known true

def boolPredicate (s : Shape) (f : Frame) (body : Expr Bool) (b : Bool) : Prop :=
  checkedEval ⟨s.boolCount+1,s.intCount⟩
    ⟨.known b :: f.bools,f.ints⟩ body = .known true

def intDomain (revision : Nat) (s : Shape) (f : Frame) (body : Expr Bool) :
    Domain .integer :=
  ⟨revision,fun m => match m with | .inl _ => False | .inr n => intPredicate s f body n⟩

def boolDomain (revision : Nat) (s : Shape) (f : Frame) (body : Expr Bool) :
    Domain .boolean :=
  ⟨revision,fun m => match m with | .inl _ => False | .inr b => boolPredicate s f body b⟩

theorem integerDomainIff (revision : Nat) (s : Shape) (f : Frame)
    (body : Expr Bool) (n : Int) :
    establishes .integer (intDomain revision s f body) (.inr n) ↔
      intPredicate s f body n := by
  simp [establishes,qualifies,UIF.QualifiedValueProjection.wellformed,
    fits,localFits,rootKnown,intDomain,denote]

theorem booleanDomainIff (revision : Nat) (s : Shape) (f : Frame)
    (body : Expr Bool) (b : Bool) :
    establishes .boolean (boolDomain revision s f body) (.inr b) ↔
      boolPredicate s f body b := by
  simp [establishes,qualifies,UIF.QualifiedValueProjection.wellformed,
    fits,localFits,rootKnown,boolDomain,denote]

theorem integerPredicateUnknownBlocks (revision : Nat) (s : Shape) (f : Frame)
    (body : Expr Bool) (n : Int)
    (h : checkedEval ⟨s.boolCount,s.intCount+1⟩
      ⟨f.bools,.known n :: f.ints⟩ body = .unknown) :
    ¬ establishes .integer (intDomain revision s f body) (.inr n) := by
  intro he
  have hp := (integerDomainIff revision s f body n).mp he
  unfold intPredicate at hp
  rw [h] at hp
  contradiction

theorem integerPredicateRequiresClosure (revision : Nat) (s : Shape) (f : Frame)
    (body : Expr Bool) (n : Int)
    (h : establishes .integer (intDomain revision s f body) (.inr n)) :
    UIF.E67ScalarClosure.frameExact ⟨s.boolCount,s.intCount+1⟩
      ⟨f.bools,.known n :: f.ints⟩ = true ∧
    UIF.E67ScalarClosure.wellScoped ⟨s.boolCount,s.intCount+1⟩ body = true :=
  UIF.E67ScalarClosure.knownRequiresScope _ _ _ true
    ((integerDomainIff revision s f body n).mp h)

def lessThanTen : Expr Bool :=
  .intLt (.intVar 0) (.intLit (.known 10))

theorem positiveWitness :
    establishes .integer (intDomain 1 ⟨0,0⟩ ⟨[],[]⟩ lessThanTen) (.inr 4) := by
  apply (integerDomainIff _ _ _ _ _).mpr
  rfl

theorem excludedWitness :
    ¬ establishes .integer (intDomain 1 ⟨0,0⟩ ⟨[],[]⟩ lessThanTen) (.inr 10) := by
  intro h
  have hp := (integerDomainIff _ _ _ _ _).mp h
  have hf : intPredicate ⟨0,0⟩ ⟨[],[]⟩ lessThanTen 10 → False := by
    intro hh
    change Value.known false = Value.known true at hh
    contradiction
  exact hf hp

theorem missingParameterBlocks :
    ¬ establishes .integer
      (intDomain 1 ⟨0,0⟩ ⟨[],[]⟩ (.boolVar 0)) (.inr 4) := by
  intro h
  have hp := (integerDomainIff _ _ _ _ _).mp h
  change (Value.invalid : Value Bool) = .known true at hp
  contradiction

#print axioms integerDomainIff
#print axioms booleanDomainIff
#print axioms integerPredicateUnknownBlocks
#print axioms integerPredicateRequiresClosure
#print axioms positiveWitness
#print axioms excludedWitness
#print axioms missingParameterBlocks
end UIF.E67DomainExpression
