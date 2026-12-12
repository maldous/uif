import ProtectedCutComposition

namespace UIF.ProtectedCutWitnesses
open UIF.ProtectedCutComposition
open UIF.FreshDetermination
open UIF.FreshDeterminationWitnesses
  (environment oldV newA lv0 la0 lv1 la1 ev1 ea1 akey aEdge view1 laterDeny)
open UIF.BootstrapTrust (Stamp View exampleKey)

def sc (selector : Nat) : Scope := ⟨exampleKey,25,33,selector⟩

def m0 : Member := member 31 100 ⟨40,1,1⟩
def m1 : Member := member 31 101 ⟨40,2,1⟩
def nextMiddle : Member := member 31 102 ⟨40,3,1⟩
def midRaw : List Member := [m0,m1,nextMiddle]
def books : List MediationBook := [⟨40,sc 3,midRaw⟩,⟨40,sc 4,[m1]⟩]

def middleView (c : Composition) : View := ⟨40,2,1,c.evidencePrior.validAt⟩

def leftOf (c : Composition) : Left :=
  let z := c.evidencePrior
  let v := middleView c
  ⟨c.purpose,⟨.evidence,z,sc 1,eligible z (evidenceMembers environment)⟩,
    ⟨.mediation,v,sc 3,eligible v midRaw⟩⟩

def rightOf (c : Composition) : Right :=
  let z := c.authorityFrame.view
  let v := middleView c
  ⟨⟨.mediation,v,sc 3,(eligible v midRaw).reverse⟩,
    ⟨.authority,z,sc 2,eligible z (authorityMembers environment)⟩,c⟩

def pair (c : Composition) : Left × Right := (leftOf c,rightOf c)
def proofRoutes : List (Left × Right) := environment.compositions.map pair

theorem acceptedShortestRoute :
    leftValid environment books (leftOf la1) = true ∧
    rightValid environment books (rightOf la1) = true ∧
    (leftOf la1).outward.members ≠ (rightOf la1).inward.members ∧
    compose environment books (leftOf la1) (rightOf la1) = some la1 := by
  refine ⟨by decide,by decide,by decide,?_⟩
  unfold compose
  have he : joins environment books (leftOf la1) (rightOf la1) = true := by decide
  change (if joins environment books (leftOf la1) (rightOf la1) then some la1 else none) = some la1
  simp [he]

theorem greenfieldAllThreeJournalsPositive :
    let e := assembled environment books proofRoutes
    verifyRecord e oldV = some true ∧ assessRecord e newA = some true ∧
    assessmentPopulation e view1 akey [aEdge] = some true := by
  decide

def changedMiddle (c : Composition) : Right :=
  let r := rightOf c
  let later := {r.inward.cut with watermark := 3}
  {r with inward := {r.inward with cut := later, members := eligible later midRaw}}

theorem equalTimeDifferentWatermarkNotTransitive :
    let l := leftOf la1
    let r := changedMiddle la1
    leftValid environment books l = true ∧ rightValid environment books r = true ∧
    l.outward.cut.journal = r.inward.cut.journal ∧
    l.outward.cut.knownAt = r.inward.cut.knownAt ∧
    l.outward.cut.validAt = r.inward.cut.validAt ∧
    ¬ (compose environment books l r).isSome := by
  decide

def changedSelector (c : Composition) : Right :=
  let r := rightOf c
  {r with inward := {r.inward with scope := sc 4, members := [m1]}}

theorem evenIdenticalCutCoordinatesDoNotProveCompatibleScope :
    let l := leftOf la1
    let r := changedSelector la1
    leftValid environment books l = true ∧ rightValid environment books r = true ∧
    l.outward.cut = r.inward.cut ∧ l.outward.scope.subject = r.inward.scope.subject ∧
    l.outward.scope.selector ≠ r.inward.scope.selector ∧
    ¬ (compose environment books l r).isSome := by
  decide

theorem mutuallyAssertedOverlayOmissionDoesNotPass :
    let l := leftOf la1
    let r := rightOf la1
    let lm := {l with outward := {l.outward with members := [m0]}}
    let rm := {r with inward := {r.inward with members := [m0]}}
    sameMiddle lm.outward rm.inward = true ∧
    ¬ (compose environment books lm rm).isSome := by
  decide

theorem samePairCannotMoveBetweenRecordAndReplacement :
    let l := leftOf la1
    let r := rightOf ea1
    leftValid environment books l = true ∧ rightValid environment books r = true ∧
    sameMiddle l.outward r.inward = true ∧
    ¬ (compose environment books l r).isSome := by
  decide

theorem noQualifiedMediationEvenWithOriginalDirectRecords :
    verifyRecord (assembled environment [] proofRoutes) oldV = none ∧
    assessRecord (assembled environment [] proofRoutes) newA = none := by
  decide

theorem duplicateProtectedRouteDoesNotAct :
    let e := assembled environment books (pair la1 :: proofRoutes)
    assessRecord e newA = none := by
  decide

def updatedAuthority : Composition :=
  let laterF := {la1.authorityFrame with view := {la1.authorityFrame.view with watermark := 16}}
  let newGrant := {la1.grantRequest with view := laterF.view}
  {la1 with authorityFrame := laterF, grantRequest := newGrant, submittedRules := la1.submittedRules ++ [laterDeny]}

theorem compositionDoesNotTransferAnOldPermit :
    let replacementProofs := [pair lv0,pair la0,pair lv1,pair ev1,pair ea1,
      (leftOf la1,rightOf updatedAuthority)]
    (compose environment books (leftOf la1) (rightOf updatedAuthority)).isSome = true ∧
    assessRecord (assembled environment books proofRoutes) newA = some true ∧
    assessRecord (assembled environment books replacementProofs) newA = none := by
  decide

theorem threeSequenceDomainsReallyAreSeparate :
    let l := leftOf la1
    let r := rightOf la1
    l.outward.cut.watermark < l.source.cut.watermark ∧
    l.source.cut.watermark < r.target.cut.watermark ∧
    l.source.cut.journal ≠ l.outward.cut.journal ∧
    l.source.cut.journal ≠ r.target.cut.journal ∧
    l.outward.cut.journal ≠ r.target.cut.journal := by
  decide

#print axioms acceptedShortestRoute
#print axioms greenfieldAllThreeJournalsPositive
#print axioms equalTimeDifferentWatermarkNotTransitive
#print axioms evenIdenticalCutCoordinatesDoNotProveCompatibleScope
#print axioms mutuallyAssertedOverlayOmissionDoesNotPass
#print axioms samePairCannotMoveBetweenRecordAndReplacement
#print axioms noQualifiedMediationEvenWithOriginalDirectRecords
#print axioms duplicateProtectedRouteDoesNotAct
#print axioms compositionDoesNotTransferAnOldPermit
#print axioms threeSequenceDomainsReallyAreSeparate
end UIF.ProtectedCutWitnesses

