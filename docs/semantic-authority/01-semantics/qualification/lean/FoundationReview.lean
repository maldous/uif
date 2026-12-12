import Foundation

/- Adversarial refinement: distinguish syntax identity from semantic quotient;
   prove expression-level noninterference for an explicit finite expression
   grammar, under a fixed authorised observation frame. -/
namespace UIF.Foundation.Review
open UIF.Foundation

def setAB : Value := .set (.cons (.integer 1) (.cons (.integer 2) .nil))
def setBA : Value := .set (.cons (.integer 2) (.cons (.integer 1) .nil))

-- Counterexample to interpreting the original syntax isomorphism as a
-- canonical encoding of unordered sets. Both terms are well formed.
theorem setOrderNotCanonical : encode setAB ≠ encode setBA := by
  intro h
  have he := encodeInjective h
  cases he

theorem setWitnessesConform : Conforms (.set .integer) setAB ∧
    Conforms (.set .integer) setBA := by
  exact ⟨Conforms.set (SequenceConforms.cons (Conforms.integer 1)
    (SequenceConforms.cons (Conforms.integer 2) (SequenceConforms.nil .integer))),
    Conforms.set (SequenceConforms.cons (Conforms.integer 2)
    (SequenceConforms.cons (Conforms.integer 1) (SequenceConforms.nil .integer)))⟩

-- Exact scope: finite integer sets, represented extensionally by membership.
-- Sorting/normalisation of arbitrary nested UIF values is not established.
def setMeaning (xs : List Int) (x : Int) : Prop := x ∈ xs
theorem scalarSetPermutation (a b : Int) (x : Int) :
    setMeaning [a, b] x ↔ setMeaning [b, a] x := by
  simp [setMeaning, or_comm]

inductive Expr where
  | literal (n : Int)
  | input (f : Facet)
  | plus (a b : Expr)
  | negate (a : Expr)

def inputs : Expr → List Facet
  | .literal _ => []
  | .input f => [f]
  | .plus a b => inputs a ++ inputs b
  | .negate a => inputs a

def eval : Expr → State → Int
  | .literal n, _ => n
  | .input f, s => s f
  | .plus a b, s => eval a s + eval b s
  | .negate a, s => -(eval a s)

theorem expressionPreservation (e : Expr) (x y : State)
    (h : ∀ f, f ∈ inputs e → x f = y f) : eval e x = eval e y := by
  induction e with
  | literal n => rfl
  | input f => exact h f (by simp [inputs])
  | plus a b iha ihb =>
    have ha : ∀ f, f ∈ inputs a → x f = y f := by
      intro f hf
      exact h f (by simp [inputs, hf])
    have hb : ∀ f, f ∈ inputs b → x f = y f := by
      intro f hf
      exact h f (by simp [inputs, hf])
    simp only [eval, iha ha, ihb hb]
  | negate a ih =>
    have ha : ∀ f, f ∈ inputs a → x f = y f := by
      intro f hf
      exact h f (by simpa [inputs] using hf)
    simp only [eval, ih ha]

def DerivedOK (g : Gate) (m : Mask) (e : Expr) : Prop :=
  release g m .derivedResult = true ∧
  ∀ f, f ∈ inputs e → release g m f = true

noncomputable def observeDerived (g : Gate) (m : Mask) (e : Expr) (s : State) : Observation := by
  classical
  exact if DerivedOK g m e then .observed (eval e s) else .withheld

theorem derivedExpressionNoninterference (g : Gate) (m : Mask) (e : Expr) (x y : State)
    (h : LowEq g m x y) : observeDerived g m e x = observeDerived g m e y := by
  classical
  by_cases ok : DerivedOK g m e
  · have he : eval e x = eval e y := expressionPreservation e x y
        (fun f hf => h f (ok.2 f hf))
    simp [observeDerived, ok, he]
  · simp [observeDerived, ok]

theorem unapprovedInputWithheld (g : Gate) (m : Mask) (e : Expr) (s : State)
    (f : Facet) (hf : f ∈ inputs e) (hr : release g m f ≠ true) :
    observeDerived g m e s = .withheld := by
  classical
  have no : ¬ DerivedOK g m e := fun h => hr (h.2 f hf)
  simp [observeDerived, no]

theorem derivedResultPermissionRequired (g : Gate) (m : Mask) (e : Expr) (s : State)
    (h : release g m .derivedResult ≠ true) : observeDerived g m e s = .withheld := by
  classical
  have no : ¬ DerivedOK g m e := fun h' => h h'.1
  simp [observeDerived, no]

#print axioms setOrderNotCanonical
#print axioms setWitnessesConform
#print axioms scalarSetPermutation
#print axioms expressionPreservation
#print axioms derivedExpressionNoninterference
#print axioms unapprovedInputWithheld
#print axioms derivedResultPermissionRequired
end UIF.Foundation.Review
