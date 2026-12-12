import LogicalWarrant

namespace UIF.SEM005CensusReplay
open UIF.LogicalWarrant
open UIF.ValueInference (Support)

-- Exact candidate decomposition for the pinned mathematical parent.
-- These definitions are not issued CriterionSpecifications.
def tagSeparation : Prop :=
  ([Value.nonknown .absent, .nonknown .unknown, .nonknown .withheld,
      .nonknown .invalid, .nonknown .notApplicable,
      .classical false, .classical true,
      .supported ⟨false,false⟩, .supported ⟨true,false⟩,
      .supported ⟨false,true⟩, .supported ⟨true,true⟩] : List Value).Nodup

def exactQualification : Prop :=
  ∀ c xs, qualifiesValue (supports c xs) = true ↔
    c = true ∧ Polarity.positive ∈ xs ∧ Polarity.negative ∉ xs

def noEvidenceNotFalse : Prop :=
  ∀ c, supports c [] ≠ .classical false ∧ supports c [] ≠ .supported ⟨false,true⟩

def conflictNeverPasses : Prop :=
  ∀ c xs, Polarity.positive ∈ xs → Polarity.negative ∈ xs →
    qualifiesValue (supports c xs) = false

def nonknownNeverPasses : Prop := ∀ d, qualifiesValue (.nonknown d) = false
def positiveWitness : Prop := qualifiesValue (supports true [.positive]) = true

theorem slot01_tags : tagSeparation := dispositionsDistinct
theorem slot02_qualification : exactQualification := qualifyExactly
theorem slot03_noFalseByAbsence : noEvidenceNotFalse := noEvidenceNeverFalse
theorem slot04_conflict : conflictNeverPasses := conflictNeverQualifies
theorem slot05_nonknown : nonknownNeverPasses := nonknownNeverQualifies
theorem slot06_positiveWitness : positiveWitness := establishedPositiveQualifies

theorem exactlyPinnedDecomposition :
    SEM005 ↔
      tagSeparation ∧ exactQualification ∧ noEvidenceNotFalse ∧
      conflictNeverPasses ∧ nonknownNeverPasses ∧ positiveWitness := Iff.rfl

-- C18 support completion distinction is already derived by E60. It is
-- checked separately from the six syntactic conjunct slots.
theorem closedZeroNotUnresolved :
    supports true [] = .supported ⟨false,false⟩ ∧
    (∀ xs, supports false xs = .nonknown .unknown) ∧
    supports true [] ≠ supports false [] := by
  exact ⟨completeNoEvidenceZero, incompleteNeverKnown, by decide⟩

#print axioms slot01_tags
#print axioms slot02_qualification
#print axioms slot03_noFalseByAbsence
#print axioms slot04_conflict
#print axioms slot05_nonknown
#print axioms slot06_positiveWitness
#print axioms exactlyPinnedDecomposition
#print axioms closedZeroNotUnresolved
end UIF.SEM005CensusReplay
