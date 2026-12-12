import E67TypedScalar

/- C31 scoped static closure for the typed scalar grammar. Both branches
   must be well-scoped before evaluating the selected branch. Exact
   catalogue domain, language identity and named binder projection remain
   outside this fragment. -/
namespace UIF.E67ScalarClosure
open UIF.E67TypedScalar

structure Shape where
  boolCount : Nat
  intCount : Nat

def wellScoped (s : Shape) {α : Type} : Expr α → Bool
  | .boolLit _ => true
  | .intLit _ => true
  | .boolVar i => decide (i < s.boolCount)
  | .intVar i => decide (i < s.intCount)
  | .boolNot a => wellScoped s a
  | .boolAnd a b => wellScoped s a && wellScoped s b
  | .boolOr a b => wellScoped s a && wellScoped s b
  | .intEq a b => wellScoped s a && wellScoped s b
  | .intLt a b => wellScoped s a && wellScoped s b
  | .intAdd a b => wellScoped s a && wellScoped s b
  | .intSub a b => wellScoped s a && wellScoped s b
  | .ite c a b => wellScoped s c && wellScoped s a && wellScoped s b

def frameExact (s : Shape) (f : Frame) : Bool :=
  decide (f.bools.length = s.boolCount ∧ f.ints.length = s.intCount)

def checkedEval (s : Shape) (f : Frame) {α : Type} (e : Expr α) : Value α :=
  if frameExact s f && wellScoped s e then eval f e else .invalid

theorem frameMismatch {α : Type} (s : Shape) (f : Frame) (e : Expr α)
    (h : frameExact s f = false) : checkedEval s f e = .invalid := by
  simp [checkedEval,h]

theorem scopeMismatch {α : Type} (s : Shape) (f : Frame) (e : Expr α)
    (h : wellScoped s e = false) : checkedEval s f e = .invalid := by
  simp [checkedEval,h]

theorem checkedAgrees {α : Type} (s : Shape) (f : Frame) (e : Expr α)
    (hf : frameExact s f = true) (hs : wellScoped s e = true) :
    checkedEval s f e = eval f e := by
  simp [checkedEval,hf,hs]

theorem knownRequiresScope {α : Type} (s : Shape) (f : Frame) (e : Expr α)
    (a : α) (h : checkedEval s f e = .known a) :
    frameExact s f = true ∧ wellScoped s e = true := by
  cases hf : frameExact s f <;> cases hs : wellScoped s e <;>
    simp_all [checkedEval]

theorem conditionalScope {α : Type} (s : Shape) (c : Expr Bool) (a b : Expr α) :
    wellScoped s (.ite c a b) = true ↔
      wellScoped s c = true ∧ wellScoped s a = true ∧ wellScoped s b = true := by
  simp [wellScoped,Bool.and_eq_true, and_assoc]

theorem unselectedBadBindingRejected :
    checkedEval ⟨0,0⟩ ⟨[],[]⟩
      (.ite (.boolLit (.known true)) (.intLit (.known 7)) (.intVar 0)) = .invalid := rfl

theorem unselectedInvalidValueIgnored :
    checkedEval ⟨0,0⟩ ⟨[],[]⟩
      (.ite (.boolLit (.known true)) (.intLit (.known 7)) (.intLit .invalid)) = .known 7 := rfl

theorem extraBindingRejected :
    checkedEval ⟨0,0⟩ ⟨[.known true],[]⟩ (.boolLit (.known true)) = .invalid := rfl

theorem missingBindingRejected :
    checkedEval ⟨1,0⟩ ⟨[],[]⟩ (.boolLit (.known true)) = .invalid := rfl

theorem boundParameterWitness :
    checkedEval ⟨1,1⟩ ⟨[.known true],[.known 3]⟩
      (.ite (.boolVar 0) (.intVar 0) (.intLit (.known 9))) = .known 3 := rfl

#print axioms frameMismatch
#print axioms scopeMismatch
#print axioms checkedAgrees
#print axioms knownRequiresScope
#print axioms conditionalScope
#print axioms unselectedBadBindingRejected
#print axioms unselectedInvalidValueIgnored
#print axioms extraBindingRejected
#print axioms missingBindingRejected
#print axioms boundParameterWitness
end UIF.E67ScalarClosure
