import C51DetailedViewProjection

/- Synthetic closed nine-facet view and adversarial submitted reports. -/
namespace UIF.C51DetailedViewControls
open UIF.DisclosureDenotation
open UIF.C51DetailedViewProjection

def pinnedFrame : Frame := ⟨101,202,303,404,505,606,[.field 707,.listIndex 2]⟩
def request (f : Facet) : Request := ⟨pinnedFrame,f⟩
def calculation : DerivedRequest :=
  ⟨pinnedFrame,12,34,.plus (.input (request .payload)) (.literal 10)⟩
def slotFor (f : Facet) : Slot :=
  if f = .derivedResult then .derived calculation else .direct (request f)
def disclosedFacets := UIF.C51ProjectionVocabulary.facets
def makeCell (i : Nat) (f : Facet) : PublicSlot := ⟨17+i,slotFor f⟩
def plan : Inventory :=
  ⟨1,"Synthetic case detail",[("form","declared detail")],
    (List.range 9).zipWith makeCell disclosedFacets⟩

def allow : Gate := ⟨true,true,true,true,true,true,false⟩
def deny : Gate := ⟨false,false,false,false,false,false,false⟩
def policy (fs : List Facet) : SelectedRelease :=
  ⟨fun r => if r.frame = pinnedFrame ∧ r.facet ∈ fs then allow else deny,[]⟩

def fullRelease := policy disclosedFacets
def onlyExists := policy [.existence]
def noneReleased := policy []
def statusOnlyMissingExistence := policy [.status]
def releaseExceptInput :=
  policy [.existence,.identity,.status,.cardinality,.provenance,.digest,.relationship,.derivedResult]
def statePayload (r : Request) : Int :=
  match r.facet with
  | .existence => -1
  | .identity => 61
  | .payload => -6
  | .status => 1
  | .cardinality => 3
  | .provenance => 52
  | .digest => 43
  | .relationship => 84
  | .derivedResult => 99

def present : State := ⟨fun _ => true,fun _ => true,statePayload⟩
def definitelyAbsent : State := ⟨fun _ => false,fun _ => true,fun _ => 0⟩
def unresolved := {definitelyAbsent with complete := fun _ => false}
def malformedHidden := {present with data := fun _ => -23}
def hiddenMany := {present with data := fun _ => 1200}

def exactRows : List VisibleRow := [
  ⟨17,.existence,.existence .present⟩,
  ⟨18,.identity,.exposed (.exactIdentity 61)⟩,
  ⟨19,.payload,.exposed (.payloadScalar (-6))⟩,
  ⟨20,.status,.exposed (.valueStatus .unknown)⟩,
  ⟨21,.cardinality,.exposed (.populationSize 3)⟩,
  ⟨22,.provenance,.exposed (.provenanceRef 52)⟩,
  ⟨23,.digest,.exposed (.fingerprint 43)⟩,
  ⟨24,.relationship,.exposed (.relatedRef 84)⟩,
  ⟨25,.derivedResult,.exposed (.derivedScalar 4)⟩
]
def intentionallyWithheld : List VisibleRow :=
  [⟨17,.existence,.withheld⟩,⟨18,.identity,.withheld⟩,⟨19,.payload,.withheld⟩,
   ⟨20,.status,.withheld⟩,⟨21,.cardinality,.withheld⟩,⟨22,.provenance,.withheld⟩,
   ⟨23,.digest,.withheld⟩,⟨24,.relationship,.withheld⟩,⟨25,.derivedResult,.withheld⟩]

def humanDetail := humanView plan exactRows
def machineDetail := machineView plan exactRows
def humanHeld := humanView plan intentionallyWithheld
def machineHeld := machineView plan intentionallyWithheld

theorem catalogueNineObservedExactly :
    projection plan fullRelease present = some exactRows := by decide

theorem exactHumanAndMachineBothVerified :
    verify plan fullRelease present humanDetail machineDetail = true := by decide

theorem deniedMalformedInternalDataDoesNotChangeReports :
    verify plan noneReleased malformedHidden humanHeld machineHeld = true ∧
    verify plan noneReleased definitelyAbsent humanHeld machineHeld = true ∧
    verify plan noneReleased hiddenMany humanHeld machineHeld = true := by decide

theorem incompleteDoesNotExposeAbsence :
    projection plan onlyExists unresolved =
      some (⟨17,.existence,.existence .unknown⟩ :: intentionallyWithheld.tail) := by decide
theorem knownAbsenceAtAuthorizedCompleteSlot :
    projection plan onlyExists definitelyAbsent =
      some (⟨17,.existence,.existence .absent⟩ :: intentionallyWithheld.tail) := by decide
theorem authorizedStatusRequiresExistence :
    projection plan statusOnlyMissingExistence present = some intentionallyWithheld := by decide

theorem derivedRequestChecksExactPermittedInputs :
    (projection plan releaseExceptInput present).map (fun rs => rs[8]?.map VisibleRow.meaning) =
      some (some .withheld) := by decide

theorem authorizedBadTokenDoesNotMasqueradeAsProjection :
    projection plan fullRelease malformedHidden = none := by decide

def changeAt {α : Type} (f : α → α) : Nat → List α → List α
  | _, [] => []
  | 0, x :: xs => f x :: xs
  | i+1, x :: xs => x :: changeAt f i xs

theorem rejectOmittedHumanCell :
    verify plan fullRelease present {humanDetail with rows := humanDetail.rows.tail} machineDetail = false := by decide
theorem rejectAddedMachineRecord :
    verify plan fullRelease present humanDetail
      {machineDetail with records := machineDetail.records ++ machineDetail.records.take 1} = false := by decide
theorem rejectReorderedVisibleCells :
    verify plan fullRelease present humanDetail
      {machineDetail with records := machineDetail.records.reverse} = false := by decide
theorem rejectStatusSubstitution :
    verify plan fullRelease present humanDetail
      {machineDetail with records := changeAt (fun c => {c with value := some (.valueStatus .known)}) 3 machineDetail.records}
      = false := by decide
theorem rejectWrongRelationshipFingerprint :
    verify plan fullRelease present humanDetail
      {machineDetail with records := changeAt (fun c => {c with value := some (.relatedRef 43)}) 6 machineDetail.records}
      = false := by decide
theorem rejectFalseDerivedResult :
    verify plan fullRelease present
      {humanDetail with rows := changeAt (fun c => {c with annotation := some (.derivedScalar 99)}) 8 humanDetail.rows}
      machineDetail = false := by decide
theorem rejectInternalTargetAsPublicKey :
    verify plan noneReleased present humanHeld
      {machineHeld with records := changeAt (fun c => {c with key := pinnedFrame.subject}) 0 machineHeld.records}
      = false := by decide
theorem rejectHiddenStorageMetadata :
    verify plan noneReleased present
      {humanHeld with metadata := [("internal provenance","source record 52")]} machineHeld = false := by decide
theorem rejectCandidateCardinality :
    verify plan noneReleased hiddenMany humanHeld {machineHeld with count := 1200} = false := by decide
theorem rejectCandidatePayloadWithheldLeak :
    verify plan noneReleased present
      {humanHeld with rows := changeAt (fun c => {c with annotation := some (.payloadScalar (-6))}) 2 humanHeld.rows} machineHeld
      = false := by decide
theorem rejectRawErrorText :
    verify plan noneReleased malformedHidden
      {humanHeld with problemText := some "Internal record failed validation"} machineHeld = false := by decide
theorem rejectErrorCodeSideChannel :
    verify plan noneReleased malformedHidden humanHeld
      {machineHeld with errorCode := some "invalid-secret-reference"} = false := by decide
theorem rejectDenialAsAbsence :
    verify plan noneReleased definitelyAbsent humanHeld
      {machineHeld with records := changeAt (fun c => {c with disposition := "exists.absent"}) 0 machineHeld.records}
      = false := by decide
theorem rejectSelfSelectedSmallerInventory :
    verify {plan with cells := plan.cells.take 8} noneReleased present humanHeld machineHeld = false := by decide
theorem rejectUnknownAsAbsent :
    verify plan onlyExists unresolved
      (humanView plan (⟨17,.existence,.existence .absent⟩ :: intentionallyWithheld.tail))
      (machineView plan (⟨17,.existence,.existence .absent⟩ :: intentionallyWithheld.tail))
      = false := by decide
theorem displayedInventoryNotReleasedPopulationCount :
    machineDetail.count = 9 ∧ machineDetail.records[4]?.map MachineCell.value =
      some (some (.populationSize 3)) := by decide

#print axioms catalogueNineObservedExactly
#print axioms exactHumanAndMachineBothVerified
#print axioms deniedMalformedInternalDataDoesNotChangeReports
#print axioms incompleteDoesNotExposeAbsence
#print axioms rejectRawErrorText
#print axioms rejectCandidateCardinality

end UIF.C51DetailedViewControls
