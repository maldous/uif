import GOV001Greenfield

namespace UIF.GOV001Witness
open UIF.GOV001Greenfield

def ref {k : Kind} (n : Nat) : Ref k := ⟨⟨17,n,1⟩⟩
def reqRef : Ref .requirement := ref 7
def ctrlRef : Ref .control := ref 7
def spRef : Ref .specification := ref 7
def profileRef : Ref .profile := ref 6
def claimA : Ref .claim := ref 7
def claimB : Ref .claim := ref 8

def anchor (n : Nat) : Anchor := ⟨tagged (k := .subject) (ref n),ref 2,ref 3,ref 4,0,10⟩
def keyA : ReqKey := ⟨reqRef,anchor 31⟩
def keyB : ReqKey := ⟨reqRef,anchor 32⟩
def controlA : CtrlKey := ⟨ctrlRef,anchor 31⟩
def controlB : CtrlKey := ⟨ctrlRef,anchor 32⟩
def reqPred : Ref .expression := ref 101
def controlPred : Ref .expression := ref 102
def spPred : Ref .expression := ref 103
def pinA : ClaimPin := ⟨keyA,claimA,[(spRef,.requirement reqRef)]⟩
def pinB : ClaimPin := ⟨keyB,claimB,[(spRef,.requirement reqRef)]⟩
def fixedFrame : AttestationFrame := ⟨ref 3,ref 4,⟨1,2,3,5,9⟩⟩
def t : Trusted := {
  profile := ⟨profileRef,ref 2,[.inl keyA,.inl keyB,.inr controlA,.inr controlB],[pinA,pinB]⟩
  frame := fixedFrame
  requirements := [⟨reqRef,reqPred⟩]
  controls := [⟨ctrlRef,some reqRef,controlPred⟩]
  specifications := [⟨spRef,.requirement reqRef,spPred,true⟩]
  reqApp := [(keyA,.applies),(keyB,.applies)]
  ctrlApp := [(controlA,.applies),(controlB,.applies)]
  specApp := [((keyA,spRef),.applies),((keyB,spRef),.applies)]
  warrantReceipts := [⟨ref 41,.inl keyA,claimA,reqPred⟩,⟨ref 42,.inl keyB,claimB,reqPred⟩,
     ⟨ref 43,.inr controlA,claimA,controlPred⟩,⟨ref 44,.inr controlB,claimB,controlPred⟩]
  exclusions := []
  assessments := [⟨ref 61,ref 51,keyA,true⟩,⟨ref 62,ref 52,keyB,true⟩]
}

def s : Submitted := {
  attestation := ref 70
  profile := profileRef
  frame := fixedFrame
  claims := [⟨claimA,profileRef,reqRef,keyA,[spRef],[ctrlRef]⟩,
             ⟨claimB,profileRef,reqRef,keyB,[spRef],[ctrlRef]⟩]
  claimCoverage := [⟨ref 71,ref 70,claimA,some (ref 41),none⟩,
                    ⟨ref 72,ref 70,claimB,some (ref 42),none⟩]
  criteria := [⟨ref 51,spRef,claimA,reqRef,keyA.anchor,spPred,true⟩,
               ⟨ref 52,spRef,claimB,reqRef,keyB.anchor,spPred,true⟩]
  criterionCoverage := [⟨ref 81,ref 71,spRef,some (ref 51),[ref 61],none⟩,
                        ⟨ref 82,ref 72,spRef,some (ref 52),[ref 62],none⟩]
  controlCoverage := [⟨ref 91,ref 70,ctrlRef,controlA,some (ref 71),some (ref 43),none⟩,
                      ⟨ref 92,ref 70,ctrlRef,controlB,some (ref 72),some (ref 44),none⟩]
}

theorem fourKindsKeepSameTokenDistinct :
    [tagged reqRef,tagged ctrlRef,tagged spRef,tagged claimA].Nodup := by decide

theorem positiveScopedGraph : prospective t s = true := rfl

theorem definitionViewLosesInstance :
    (s.controlCoverage.map ControlCoverage.control).eraseDups =
      (s.controlCoverage.take 1 |>.map ControlCoverage.control).eraseDups := rfl

theorem missingSecondInstanceRejected :
    prospective t {s with controlCoverage := s.controlCoverage.take 1} = false := rfl

theorem duplicateControlInstanceRejected :
    prospective t {s with controlCoverage := s.controlCoverage ++ s.controlCoverage.take 1} = false := rfl

theorem equalRequirementWrongSubjectRejected :
    prospective t {s with controlCoverage := s.controlCoverage.take 1 ++
      [⟨ref 92,ref 70,ctrlRef,controlB,some (ref 71),some (ref 44),none⟩]} = false := rfl

theorem wrongWarrantConclusionRejected :
    prospective {t with warrantReceipts := t.warrantReceipts.take 3 ++
      [⟨ref 44,.inr controlB,claimB,reqPred⟩]} s = false := rfl

theorem unrelatedSpecificationOwnerRejected :
    prospective {t with specifications := [⟨spRef,.requirement (ref 99),spPred,true⟩]} s = false := rfl

theorem missingCriterionEntryRejected :
    prospective t {s with criterionCoverage := s.criterionCoverage.take 1} = false := rfl

theorem unknownControlCannotBeExcluded :
    prospective
      { t with
        ctrlApp := [(controlA,.applies),(controlB,.unresolved)]
        exclusions := [⟨ref 99,profileRef,.inr controlB,none,none⟩] }
      {s with controlCoverage := s.controlCoverage.take 1 ++
        [⟨ref 92,ref 70,ctrlRef,controlB,none,none,some (ref 99)⟩]} = false := rfl

theorem knownExclusionKeepsPhysicalRow :
    prospective
      { t with
        ctrlApp := [(controlA,.applies),(controlB,.doesNotApply)]
        exclusions := [⟨ref 99,profileRef,.inr controlB,none,none⟩] }
      {s with controlCoverage := s.controlCoverage.take 1 ++
        [⟨ref 92,ref 70,ctrlRef,controlB,none,none,some (ref 99)⟩]} = true := rfl

theorem exactDefinitionRevisionDoesNotSubstitute :
    prospective {t with controls := [⟨⟨⟨17,7,2⟩⟩,some reqRef,controlPred⟩]} s = false := rfl

theorem candidateCannotHideEffectiveContradiction :
    prospective {t with assessments := t.assessments ++ [⟨ref 63,ref 52,keyB,false⟩]} s = false := rfl

theorem excludedOnlySpecificationDoesNotMakeClaimPass :
    prospective
      { t with
        specApp := [((keyA,spRef),.applies),((keyB,spRef),.doesNotApply)]
        exclusions := [⟨ref 99,profileRef,.inl keyB,some spRef,some (ref 52)⟩] }
      {s with criterionCoverage := s.criterionCoverage.take 1 ++
        [⟨ref 82,ref 72,spRef,some (ref 52),[],some (ref 99)⟩]} = false := rfl

theorem noControlProofDoesNotEraseExpectedInstance :
    prospective {t with warrantReceipts := t.warrantReceipts.take 3}
      {s with controlCoverage := s.controlCoverage.take 1} = false := rfl

theorem unexplainedApplicableControlNeverPasses :
    prospective {t with warrantReceipts := t.warrantReceipts.take 3} s = false := rfl

theorem wrongAttestationViewRejected :
    prospective t {s with frame := {fixedFrame with view := ⟨1,3,3,5,9⟩}} = false := rfl

theorem halfOpenAnchorEndRejected :
    prospective {t with frame := {fixedFrame with view := ⟨1,2,3,10,9⟩}}
      {s with frame := {fixedFrame with view := ⟨1,2,3,10,9⟩}} = false := rfl

#print axioms wrongAttestationViewRejected
#print axioms halfOpenAnchorEndRejected
#print axioms noControlProofDoesNotEraseExpectedInstance
#print axioms unexplainedApplicableControlNeverPasses
#print axioms candidateCannotHideEffectiveContradiction
#print axioms excludedOnlySpecificationDoesNotMakeClaimPass
#print axioms fourKindsKeepSameTokenDistinct
#print axioms positiveScopedGraph
#print axioms definitionViewLosesInstance
#print axioms missingSecondInstanceRejected
#print axioms duplicateControlInstanceRejected
#print axioms equalRequirementWrongSubjectRejected
#print axioms wrongWarrantConclusionRejected
#print axioms unrelatedSpecificationOwnerRejected
#print axioms missingCriterionEntryRejected
#print axioms unknownControlCannotBeExcluded
#print axioms knownExclusionKeepsPhysicalRow
#print axioms exactDefinitionRevisionDoesNotSubstitute
end UIF.GOV001Witness
