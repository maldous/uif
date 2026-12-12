import ValueInference

/- SEM-005 exact logical distinctions and qualification, under an
   independently established selected evidence population. The
   completeness flag is a premise, not proved by zero support.
   This is a mathematical parent-warrant candidate, not an acceptance receipt. -/
namespace UIF.LogicalWarrant
open UIF.ValueInference

inductive Polarity where
  | positive | negative
  deriving DecidableEq

inductive Disposition where
  | absent | unknown | withheld | invalid | notApplicable
  deriving DecidableEq

inductive Value where
  | classical (b : Bool)
  | supported (s : Support)
  | nonknown (s : Disposition)
  deriving DecidableEq

def accumulate : List Polarity → Support
  | [] => ⟨false,false⟩
  | .positive :: t => ⟨true,(accumulate t).negative⟩
  | .negative :: t => ⟨(accumulate t).positive,true⟩

theorem positiveExactly (xs : List Polarity) :
    (accumulate xs).positive = true ↔ Polarity.positive ∈ xs := by
  induction xs with
  | nil => decide
  | cons x t ih =>
    cases x <;> simp [accumulate,ih]

theorem negativeExactly (xs : List Polarity) :
    (accumulate xs).negative = true ↔ Polarity.negative ∈ xs := by
  induction xs with
  | nil => decide
  | cons x t ih =>
    cases x <;> simp [accumulate,ih]

def supports (complete : Bool) (evidence : List Polarity) : Value :=
  if complete then .supported (accumulate evidence) else .nonknown .unknown

def qualifiesValue : Value → Bool
  | .supported s => qualifies s
  | _ => false

def liftBoolean (b : Bool) : Value := .supported ⟨b,!b⟩

theorem nonknownNotClassical (d : Disposition) (b : Bool) :
    Value.nonknown d ≠ Value.classical b := by
  intro h
  cases h

theorem nonknownNotSupport (d : Disposition) (s : Support) :
    Value.nonknown d ≠ Value.supported s := by
  intro h
  cases h

theorem dispositionsDistinct :
    ([Value.nonknown .absent, .nonknown .unknown, .nonknown .withheld,
      .nonknown .invalid, .nonknown .notApplicable,
      .classical false, .classical true,
      .supported ⟨false,false⟩, .supported ⟨true,false⟩,
      .supported ⟨false,true⟩, .supported ⟨true,true⟩] : List Value).Nodup := by decide

theorem completeNoEvidenceZero : supports true [] = .supported ⟨false,false⟩ := rfl

theorem incompleteNeverKnown (xs : List Polarity) :
    supports false xs = .nonknown .unknown := rfl

theorem nonknownNeverQualifies (d : Disposition) :
    qualifiesValue (.nonknown d) = false := rfl

theorem qualifyExactly (complete : Bool) (xs : List Polarity) :
    qualifiesValue (supports complete xs) = true ↔
      complete = true ∧ Polarity.positive ∈ xs ∧ Polarity.negative ∉ xs := by
  cases complete with
  | false => simp [supports,qualifiesValue]
  | true =>
    have hp := positiveExactly xs
    have hn := negativeExactly xs
    cases he : accumulate xs with
    | mk p n =>
      cases p <;> cases n <;> simp [supports,qualifiesValue,qualifies,he] at hp hn ⊢
      all_goals simp_all

theorem conflictNeverQualifies (complete : Bool) (xs : List Polarity)
    (_hp : Polarity.positive ∈ xs) (hn : Polarity.negative ∈ xs) :
    qualifiesValue (supports complete xs) = false := by
  cases h : qualifiesValue (supports complete xs) with
  | false => rfl
  | true => exact False.elim (((qualifyExactly complete xs).mp h).2.2 hn)

theorem noEvidenceNeverFalse (complete : Bool) :
    supports complete [] ≠ .classical false ∧
      supports complete [] ≠ .supported ⟨false,true⟩ := by
  cases complete <;> decide

theorem incompleteNeverQualifies (xs : List Polarity) :
    qualifiesValue (supports false xs) = false := rfl

theorem establishedPositiveQualifies :
    qualifiesValue (supports true [.positive]) = true := rfl

theorem liftFalseIsNegativeSupport : liftBoolean false = .supported ⟨false,true⟩ := rfl
theorem liftTrueIsPositiveSupport : liftBoolean true = .supported ⟨true,false⟩ := rfl

-- Actual parent claim: absence, unknown, contradiction, invalid and
-- inapplicability are separate; only supported uncontradicted truth
-- can qualify. Distinctness covers all six classes plus withheld,
-- Boolean truth/falsity and the four support combinations.
-- The premise that the supplied list is the complete independent evidence
-- population must be established externally in the full catalogue theory.
def SEM005 : Prop :=
  ([Value.nonknown .absent, .nonknown .unknown, .nonknown .withheld,
      .nonknown .invalid, .nonknown .notApplicable,
      .classical false, .classical true,
      .supported ⟨false,false⟩, .supported ⟨true,false⟩,
      .supported ⟨false,true⟩, .supported ⟨true,true⟩] : List Value).Nodup ∧
  (∀ c xs, qualifiesValue (supports c xs) = true ↔
    c = true ∧ Polarity.positive ∈ xs ∧ Polarity.negative ∉ xs) ∧
  (∀ c, supports c [] ≠ .classical false ∧ supports c [] ≠ .supported ⟨false,true⟩) ∧
  (∀ c xs, Polarity.positive ∈ xs → Polarity.negative ∈ xs →
    qualifiesValue (supports c xs) = false) ∧
  (∀ d, qualifiesValue (.nonknown d) = false) ∧
  qualifiesValue (supports true [.positive]) = true

theorem SEM005_parentMathematicalClaim : SEM005 :=
  ⟨dispositionsDistinct,qualifyExactly,noEvidenceNeverFalse,conflictNeverQualifies,
    nonknownNeverQualifies,establishedPositiveQualifies⟩

#print axioms positiveExactly
#print axioms negativeExactly
#print axioms nonknownNotClassical
#print axioms nonknownNotSupport
#print axioms dispositionsDistinct
#print axioms completeNoEvidenceZero
#print axioms incompleteNeverKnown
#print axioms nonknownNeverQualifies
#print axioms qualifyExactly
#print axioms conflictNeverQualifies
#print axioms noEvidenceNeverFalse
#print axioms incompleteNeverQualifies
#print axioms establishedPositiveQualifies
#print axioms liftFalseIsNegativeSupport
#print axioms liftTrueIsPositiveSupport
#print axioms SEM005_parentMathematicalClaim
end UIF.LogicalWarrant
