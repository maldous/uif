import ExtractedSEM005

set_option warningAsError true
namespace UIF.SEM005ActualCatalogue
open UIF.ValueInference (Status Support qualifies)
open UIF.E67TypedScalar (Value strictOne)
open UIF.E67ScalarStatusCorrespondence (status)

theorem extractedStatusCountAndNoDuplicates :
    catalogueStatusNames.length = 6 ∧ catalogueStatusNames.Nodup := by decide

theorem extractedNotationCountAndNoDuplicates :
    catalogueNotationNames.length = 4 ∧ catalogueNotationNames.Nodup := by decide

theorem exactStatusRoundTrip (s : Status) : decodeStatus (encodeStatus s) = some s := by
  cases s <;> decide

theorem exactNotationRoundTrip (s : Support) :
    decodeNotation (encodeNotation s) = some s := by
  rcases s with ⟨p,n⟩
  cases p <;> cases n <;> decide

theorem exactStatusRawInversion (x : String) (s : Status)
    (h : decodeStatus x = some s) : encodeStatus s = x := by
  unfold decodeStatus at h
  split at h
  · simp_all [encodeStatus] <;> subst s <;> rfl
  · split at h
    · simp_all [encodeStatus] <;> subst s <;> rfl
    · split at h
      · simp_all [encodeStatus] <;> subst s <;> rfl
      · split at h
        · simp_all [encodeStatus] <;> subst s <;> rfl
        · split at h
          · simp_all [encodeStatus] <;> subst s <;> rfl
          · split at h <;> simp_all [encodeStatus] <;> subst s <;> rfl

theorem exactNotationRawInversion (x : String) (s : Support)
    (h : decodeNotation x = some s) : encodeNotation s = x := by
  unfold decodeNotation at h
  split at h
  · simp_all [encodeNotation] <;> subst s <;> rfl
  · split at h
    · simp_all [encodeNotation] <;> subst s <;> rfl
    · split at h
      · simp_all [encodeNotation] <;> subst s <;> rfl
      · split at h <;> simp_all [encodeNotation] <;> subst s <;> rfl

theorem notationConflictIsNotValueStatus : decodeStatus "conflict" = none := by decide
theorem notationFalseIsNotValueStatus : decodeStatus "false" = none := by decide
theorem sharedSpellingDifferentTag :
    decodeStatus "unknown" = some .unknown ∧
    decodeNotation "unknown" = some ⟨false,false⟩ := by decide

-- Value.domain remains exact even for a payload-free status. The E60 projection
-- is at a fixed matched domain, not a decoder for heterogeneous catalogue data.
structure ExactDomain where
  namespaceId : String
  recordKind : String
  logicalId : String
  revisionId : String
  deriving DecidableEq

structure AtDomain (α : Type) where
  domain : ExactDomain
  val : Value α

theorem nonknownDomainsPreserved {α : Type}
    (a b : ExactDomain) (h : a ≠ b) :
    (⟨a, .unknown⟩ : AtDomain α) ≠ ⟨b, .unknown⟩ := by
  intro he
  exact h (congrArg AtDomain.domain he)

-- Bridges from the extracted result type/status to the actual abstract C31
-- interpretation. Qualification is established Boolean true, not false-for-unknown.
def evalQualifies (v : Value Support) : Value Bool := strictOne qualifies v
def evalStatus {α : Type} (v : Value α) : Value Status := .known (status v)
def evalLiftKnown (v : Value Bool) : Value Support := strictOne (fun b => ⟨b,!b⟩) v
def evalSupports (input : Value (List UIF.LogicalWarrant.Polarity)) : Value Support :=
  strictOne UIF.LogicalWarrant.accumulate input

def projectSupport : Value Support → UIF.LogicalWarrant.Value
  | .known s => .supported s
  | .unknown => .nonknown .unknown
  | .absent => .nonknown .absent
  | .withheld => .nonknown .withheld
  | .invalid => .nonknown .invalid
  | .notApplicable => .nonknown .notApplicable

theorem qualJudgementCorresponds (v : Value Support) :
    evalQualifies v = .known true ↔ UIF.LogicalWarrant.qualifiesValue (projectSupport v) = true := by
  cases v <;> simp [evalQualifies,strictOne,projectSupport,UIF.LogicalWarrant.qualifiesValue]

theorem nonknownQualifiesIsNotKnownFalse :
    evalQualifies (.unknown : Value Support) ≠ .known false := by decide

theorem statusKnownNotTruth (v : Value Support) :
    evalStatus v = .known (status v) := rfl

theorem statusSeparatesKnownZeroFromUnresolved :
    evalStatus (.known (⟨false,false⟩ : Support)) = .known .known ∧
    evalStatus (.unknown : Value Support) = .known .unknown := by decide

theorem liftKnownFalseButNotUnknown :
    evalLiftKnown (.known false) = .known ⟨false,true⟩ ∧
    evalLiftKnown .unknown = .unknown := by decide

-- The input is externally qualified. Unresolved provenance/disclosure can
-- yield additional nonknown inputs; E60 used .unknown for incompleteness.
def populationArgument (complete : Bool) (ps : List UIF.LogicalWarrant.Polarity) :
    Value (List UIF.LogicalWarrant.Polarity) := if complete then .known ps else .unknown

theorem scopedSupportsCorresponds (c : Bool) (ps : List UIF.LogicalWarrant.Polarity) :
    projectSupport (evalSupports (populationArgument c ps)) = UIF.LogicalWarrant.supports c ps := by
  cases c <;> rfl

theorem actualStrictQualificationGivenSelectedPopulation
    (c : Bool) (ps : List UIF.LogicalWarrant.Polarity) :
    evalQualifies (evalSupports (populationArgument c ps)) = .known true ↔
      c = true ∧ UIF.LogicalWarrant.Polarity.positive ∈ ps ∧
      UIF.LogicalWarrant.Polarity.negative ∉ ps := by
  rw [qualJudgementCorresponds, scopedSupportsCorresponds]
  exact UIF.LogicalWarrant.qualifyExactly c ps

theorem selectedZeroAndUnresolved :
    evalSupports (populationArgument true []) = .known ⟨false,false⟩ ∧
    evalSupports (populationArgument false []) = .unknown := by decide

theorem selectedNonvacuity :
    evalQualifies (evalSupports (populationArgument true [.positive])) = .known true := rfl

#print axioms extractedStatusCountAndNoDuplicates
#print axioms extractedNotationCountAndNoDuplicates
#print axioms exactStatusRoundTrip
#print axioms exactNotationRoundTrip
#print axioms exactStatusRawInversion
#print axioms exactNotationRawInversion
#print axioms notationConflictIsNotValueStatus
#print axioms notationFalseIsNotValueStatus
#print axioms sharedSpellingDifferentTag
#print axioms nonknownDomainsPreserved
#print axioms qualJudgementCorresponds
#print axioms nonknownQualifiesIsNotKnownFalse
#print axioms statusKnownNotTruth
#print axioms statusSeparatesKnownZeroFromUnresolved
#print axioms liftKnownFalseButNotUnknown
#print axioms scopedSupportsCorresponds
#print axioms actualStrictQualificationGivenSelectedPopulation
#print axioms selectedZeroAndUnresolved
#print axioms selectedNonvacuity
end UIF.SEM005ActualCatalogue
