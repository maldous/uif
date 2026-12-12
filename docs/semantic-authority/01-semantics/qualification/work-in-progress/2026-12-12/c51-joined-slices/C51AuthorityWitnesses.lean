import C51Authority

namespace UIF.C51AuthorityWitnesses
open UIF.C51Authority
open UIF.AuthorityOperators
open UIF.ProtectedCutComposition (eligible RevisionKey)
open UIF.AuthorityOperatorWitnesses (srow yesRow noRow unknownRow wrongTypeRow yesGuard noGuard unknownGuard wrongTypeGuard ctx actor)
open UIF.BootstrapTrust (Stamp View)
open UIF.DisclosureDenotation (State gateOK directAllowed observeDirect existenceRequest)

instance (g : OldGate) : Decidable (gateOK g) := by unfold gateOK; infer_instance

def existenceIntent : Ref .subject := ⟨100⟩
def payloadIntent : Ref .subject := ⟨101⟩
def releaseAction : Ref .action := ⟨77⟩
def target : RevisionKey := ⟨800,3,900,901⟩
def stateData : State := ⟨fun _ => true,fun _ => true,fun _ => 42⟩

def facts : Facts :=
  ⟨[{srow with subject := existenceIntent},{srow with subject := payloadIntent,stamp := ⟨20,6,1⟩}],
    [yesRow,noRow,unknownRow,wrongTypeRow],[],[]⟩

def gStamp : Stamp := ⟨20,7,1⟩
def grant : Grant :=
  ⟨60,8,17,none,[77],[3],[yesGuard.revision],⟨0,5⟩,stampInt gStamp,false,true⟩
def pStamp : Stamp := ⟨20,8,1⟩
def prior : Prior :=
  ⟨62,pStamp,⟨19,25,34,stampInt pStamp,grant⟩⟩
def trustedContext : RootContext :=
  ⟨21,25,34,some 19,32,30,⟨20,31,1⟩,1⟩

def makePolicy (intent : Ref .subject) (n : Nat) : PolicyRow :=
  ⟨⟨900+n⟩,⟨releaseAction,intent,actor,ctx⟩,21,3,⟨20,n,1⟩,⟨0,5⟩,.contract yesGuard,.denyOverrides,0⟩
def existsPolicy := makePolicy existenceIntent 9
def payloadPolicy := makePolicy payloadIntent 11
def allow (p : PolicyRow) : RuleRow :=
  ⟨p.identity.revision+100,p.identity,⟨20,p.stamp.sequence+1,1⟩,⟨0,5⟩,.contract yesGuard,.permit,0⟩
def lateDeny : RuleRow :=
  ⟨9990,payloadPolicy.identity,⟨20,19,1⟩,⟨0,5⟩,.contract yesGuard,.deny,0⟩

def access : Access := ⟨97,4,3,60,[releaseAction],⟨20,13,1⟩,⟨0,5⟩⟩
def scopeSensitivity (i : Ref .subject) (n : Nat) : ConstraintRow :=
  ⟨200+n,i,.sensitivity,.contract yesGuard,⟨20,n,1⟩,⟨0,5⟩⟩
def scopeObligation (i : Ref .subject) (n : Nat) : ConstraintRow :=
  ⟨200+n,i,.obligation,.contract yesGuard,⟨20,n,1⟩,⟨0,5⟩⟩
def cls : ClassRow := ⟨313,target,.ordinary,⟨20,18,1⟩,⟨0,5⟩⟩

def fixture : Env :=
  ⟨[],facts,[existsPolicy,payloadPolicy],[allow existsPolicy,allow payloadPolicy,lateDeny],
    trustedContext,[prior],[⟨60,gStamp,grant⟩],[⟨317,⟨20,20,1⟩,60,1⟩],[access],
    [scopeSensitivity existenceIntent 14,scopeObligation existenceIntent 15,
     scopeSensitivity payloadIntent 16,scopeObligation payloadIntent 17],[cls]⟩

def frame (watermark : Nat) : Frame := ⟨33,21,3,ctx,1,1,⟨20,watermark,1,1⟩⟩

def slot (e : Env) (watermark : Nat) (p : PolicyRow) (facet : Facet) : Slot :=
  let f := frame watermark
  let eval : EvaluationPin := ⟨p.identity.revision+100,f,[(1,80)], [333],
    [p.identity],eligible f.view (expectedRows e)⟩
  ⟨⟨actor,releaseAction,3,4,eval,target,[.field 41,.bagOccurrence 7 3],facet⟩,166,170,p.key.subject,60⟩

def install (e : Env) (n : Nat := 18) : Env :=
  { e with slots := [slot e n existsPolicy .existence,slot e n payloadPolicy .payload] }

def subExists : Submission := ⟨[existsPolicy],[allow existsPolicy]⟩
def subPayload : Submission := ⟨[payloadPolicy],[allow payloadPolicy]⟩
def subLater : Submission := ⟨[payloadPolicy],[allow payloadPolicy,lateDeny]⟩

def y : Env := install fixture
def ek : Slot := slot fixture 18 existsPolicy .existence
def pk : Slot := slot fixture 18 payloadPolicy .payload
def rq : OldRequest := oldRequest pk
def submitted (r : OldRequest) : Submission :=
  if r.facet = .existence then subExists else subPayload

theorem directScopeReleased :
    gateOK (gate y submitted rq) ∧
    gateOK (gate y submitted (existenceRequest rq.frame)) := by
  decide

theorem actualPayloadRelease :
    observeDirect (gate y submitted) rq stateData = .known 42 := by
  have h : directAllowed (gate y submitted) rq :=
    ⟨directScopeReleased.1,by decide,directScopeReleased.2⟩
  classical
  have hfacet : rq.facet ≠ .existence := by decide
  have hpres : UIF.DisclosureDenotation.presence stateData rq.frame = .present := rfl
  have hdata : stateData.data rq = 42 := rfl
  simp [observeDirect,h,hfacet,hpres,hdata]

def mutatedExactFrames : List ReleaseKey :=
  let k := pk.key
  [{k with observer := ⟨9⟩}, {k with action := ⟨78⟩}, {k with source := 4},
    {k with destination := 3},
    {k with evaluation := {k.evaluation with parameters := [(1,81)]}},
    {k with target := {target with revisionId := 902}},
    {k with path := [.feature 41,.bagOccurrence 7 3]},
    {k with facet := .digest}]

theorem allEightExactComponentsAreProtected :
    mutatedExactFrames.all (fun k => decide (¬ gateOK (forExact y k subPayload))) = true := by
  decide

theorem candidateCannotSupplyItsOwnSlotOrPolicy :
    ¬ gateOK (forExact {y with slots := []} pk.key subPayload) ∧
    ¬ gateOK (forExact y pk.key ⟨[payloadPolicy],[]⟩) ∧
    ¬ gateOK (forExact y pk.key
      ⟨[payloadPolicy], [{allow payloadPolicy with identity := 1234}]⟩) := by
  decide

theorem positivePolicyWithoutPriorDoesNotAuthorize :
    let e := {fixture with priors := []}
    let s := slot e 18 payloadPolicy .payload
    policyPermits (install e) s subPayload = true ∧ ¬ gateOK (forExact (install e) s.key subPayload) := by
  decide

theorem selfCandidateIsNotPriorAuthority :
    let e := {fixture with priors := [{prior with admission := {prior.admission with candidate := 21}}]}
    let s := slot e 18 payloadPolicy .payload
    ¬ gateOK (forExact (install e) s.key subPayload) := by
  decide

theorem reverseAndUnboundScopeAccessBlock :
    let e₁ := {fixture with accesses := [{access with requester := 3,accessed := 4}]}
    let e₂ := {fixture with accesses := [{access with authority := 61}]}
    ¬ gateOK (forExact (install e₁) (slot e₁ 18 payloadPolicy .payload).key subPayload) ∧
    ¬ gateOK (forExact (install e₂) (slot e₂ 18 payloadPolicy .payload).key subPayload) := by
  decide

def alteredGuard (g : Ref .contract) : Env :=
  {fixture with constraints := [scopeSensitivity existenceIntent 14,scopeObligation existenceIntent 15,
    scopeSensitivity payloadIntent 16,{scopeObligation payloadIntent 17 with guard := .contract g}]}

theorem unsupportedAndInvalidObligationsBlock :
    let a := alteredGuard unknownGuard
    let b := alteredGuard wrongTypeGuard
    let c := alteredGuard noGuard
    ¬ gateOK (forExact (install a) (slot a 18 payloadPolicy .payload).key subPayload) ∧
    ¬ gateOK (forExact (install b) (slot b 18 payloadPolicy .payload).key subPayload) ∧
    ¬ gateOK (forExact (install c) (slot c 18 payloadPolicy .payload).key subPayload) := by
  decide

theorem rawAndConflictingClassificationBlock :
    let e₁ := {fixture with classes := [{cls with value := .rawSecret}]}
    let other := {cls with identity := 315,stamp := ⟨20,0,0⟩,value := .restricted}
    let e₂ := {fixture with classes := [cls,other]}
    ¬ gateOK (forExact (install e₁) (slot e₁ 18 payloadPolicy .payload).key subPayload) ∧
    ¬ gateOK (forExact (install e₂) (slot e₂ 18 payloadPolicy .payload).key subPayload) := by
  decide

theorem laterEqualTimePolicyConflictCannotPermit :
    gateOK (forExact y pk.key subPayload) ∧
    ¬ gateOK (forExact (install fixture 19) (slot fixture 19 payloadPolicy .payload).key subLater) := by
  decide

theorem laterVisibleRevocationCannotGrant :
    gateOK (forExact y pk.key subPayload) ∧
    stableGrant (install fixture 20) (slot fixture 20 payloadPolicy .payload) = false := by
  decide

theorem oldInterfaceCannotAliasIncompatibleViews :
    let e := {y with slots := [slot fixture 19 existsPolicy .existence,pk]}
    slotUnique y = true ∧ slotUnique e = false ∧ ¬ gateOK (gate e submitted rq) := by
  decide

theorem missingExistenceCannotExposePayload (x : State) :
    observeDirect (gate {y with slots := [pk]} submitted) rq x = .withheld := by
  have h : ¬ gateOK (gate {y with slots := [pk]} submitted (existenceRequest rq.frame)) := by decide
  apply UIF.DisclosureDenotation.directDeniedConstant
  intro ok
  exact h ok.2.2

theorem omittedOverlayBlocksEvenWithPermit :
    let bad := {pk with key := {pk.key with evaluation := {pk.key.evaluation with visibleRevisions := []}}}
    let e := {y with slots := [bad]}
    policyPermits e bad subPayload = true ∧ ¬ gateOK (forExact e bad.key subPayload) := by
  decide

#print axioms directScopeReleased
#print axioms actualPayloadRelease
#print axioms allEightExactComponentsAreProtected
#print axioms candidateCannotSupplyItsOwnSlotOrPolicy
#print axioms positivePolicyWithoutPriorDoesNotAuthorize
#print axioms selfCandidateIsNotPriorAuthority
#print axioms reverseAndUnboundScopeAccessBlock
#print axioms unsupportedAndInvalidObligationsBlock
#print axioms rawAndConflictingClassificationBlock
#print axioms laterEqualTimePolicyConflictCannotPermit
#print axioms laterVisibleRevocationCannotGrant
#print axioms oldInterfaceCannotAliasIncompatibleViews
#print axioms missingExistenceCannotExposePayload
#print axioms omittedOverlayBlocksEvenWithPermit
end UIF.C51AuthorityWitnesses

