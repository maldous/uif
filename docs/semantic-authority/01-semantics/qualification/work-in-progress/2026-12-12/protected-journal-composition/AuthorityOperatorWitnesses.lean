import AuthorityOperators

namespace UIF.AuthorityOperatorWitnesses
open UIF.AuthorityOperators
open UIF.BootstrapTrust (exampleContext Stamp View)
open UIF.BootstrapProspective
  (exampleFullSeed exampleFullGrant stepRequest grantStamp exampleFullRoot)

def sub : Ref .subject := ⟨11⟩
def cap : Ref .capability := ⟨81⟩
def ctx : Ref .context := ⟨13⟩
def act : Ref .action := ⟨67⟩
def actor : Ref .principal := ⟨8⟩
def typ : Nat := 50

def opView : View := ⟨20,11,1,1⟩
def f : Frame := ⟨33,21,3,ctx,1,1,opView⟩
def creq : BRequest := {stepRequest .assess with view := opView}
def q : Request := ⟨act,sub,actor,ctx⟩

def srow : SubjectRow :=
  ⟨sub,21,3,ctx,typ,⟨[.unknown],[.known 4]⟩,⟨20,1,1⟩,⟨0,6⟩⟩

def yesGuard : Ref .contract := ⟨90⟩
def noGuard : Ref .contract := ⟨91⟩
def unknownGuard : Ref .contract := ⟨92⟩
def wrongTypeGuard : Ref .contract := ⟨93⟩

def yesRow : ContractRow :=
  ⟨yesGuard,21,3,ctx,33,typ,1,1,.intLt (.intLit (.known 2)) (.intVar 0),⟨20,2,1⟩,⟨0,6⟩⟩
def noRow : ContractRow :=
  {yesRow with contract := noGuard, stamp := ⟨20,3,1⟩, predicate := .intLt (.intVar 0) (.intLit (.known 2))}
def unknownRow : ContractRow :=
  {yesRow with contract := unknownGuard, stamp := ⟨20,4,1⟩, predicate := .boolVar 0}
def wrongTypeRow : ContractRow :=
  {yesRow with contract := wrongTypeGuard, stamp := ⟨20,5,1⟩, argumentType := 51}

def capRow : CapRow := ⟨101,sub,cap,21,3,ctx,⟨20,6,1⟩,⟨0,5⟩,[yesGuard]⟩

def facts : Facts :=
  ⟨[srow],[yesRow,noRow,unknownRow,wrongTypeRow],[capRow],[capRow]⟩

def p : PolicyRow := ⟨⟨110⟩,q,21,3,⟨20,7,1⟩,⟨0,5⟩,.contract yesGuard,.denyOverrides,1⟩
def r : RuleRow :=
  ⟨111,p.identity,⟨20,8,1⟩,⟨0,5⟩,.both (.capability cap) (.contract yesGuard),.permit,2⟩
def policies : Policies := ⟨[p],[r],[p],[r]⟩

theorem applicabilityThreeWays :
    isApplicable facts f (.known sub) (.known yesGuard) (.known ctx) = .known true ∧
    isApplicable facts f (.known sub) (.known noGuard) (.known ctx) = .known false ∧
    isApplicable facts f (.known sub) (.known unknownGuard) (.known ctx) = .unknown := by
  decide

theorem illTypedApplicabilityNotFalse :
    isApplicable facts f (.known sub) (.known wrongTypeGuard) (.known ctx) = .invalid := by
  decide

theorem hostileContextNotBorrowed :
    isApplicable facts f (.known sub) (.known yesGuard) (.known ⟨14⟩) = .invalid := by
  decide

theorem capabilityAbsenceVsIncomplete :
    hasCapability {facts with capabilityRows := [],submittedCapabilityRows := []}
      f (.known sub) (.known cap) = .known false ∧
    hasCapability {facts with submittedCapabilityRows := []}
      f (.known sub) (.known cap) = .unknown := by
  decide

theorem capabilityWithUnknownConditionUnresolved :
    let candidate := {capRow with conditions := [unknownGuard]}
    hasCapability {facts with capabilityRows := [candidate],submittedCapabilityRows := [candidate]}
      f (.known sub) (.known cap) = .unknown := by
  decide

theorem positiveCapabilityAndPolicyWithoutAuthority :
    hasCapability facts f (.known sub) (.known cap) = .known true ∧
    policyDecision facts f policies (.known act) (.known sub) (.known actor) (.known ctx) =
      .known .permit ∧
    ¬ authorises facts f policies q exampleContext [] creq
      exampleFullGrant [(act,.assess)] grantStamp [] := by
  exact ⟨by decide,by decide,
    permitAndCapabilityNeverCreateSeed facts f policies q exampleContext
      creq exampleFullGrant [(act,.assess)] grantStamp []⟩

theorem rootedGreenfieldPermit :
    authorises facts f policies q exampleContext [exampleFullSeed] creq
      exampleFullGrant [(act,.assess)] grantStamp [] := by
  refine ⟨by decide, ?_⟩
  exact ⟨by unfold aligned; decide,exampleFullRoot,by decide,by decide,by decide,by decide,by decide,by decide,
    by decide,by simp [UIF.BootstrapProspective.clearAt]⟩

theorem missingCapabilityDoesNotSilentlyDropUnknownRule :
    policyDecision {facts with submittedCapabilityRows := []} f policies
      (.known act) (.known sub) (.known actor) (.known ctx) = .known .indeterminate := by
  decide

theorem emptyAndFalseAreNotApplicable :
    decideRequest facts f ⟨[],[],[],[]⟩ q = .notApplicable ∧
    let fpol := {p with applicability := .contract noGuard}
    decideRequest facts f ⟨[fpol],[r],[fpol],[r]⟩ q = .notApplicable := by
  decide

theorem unknownPolicyOperandTotal :
    policyDecision facts f policies .withheld (.known sub) (.known actor) (.known ctx)
      = .known .indeterminate := by
  decide

def priorityPolicy : PolicyRow := {p with combiner := .explicitPriority}
def uncertainDeny : RuleRow :=
  {r with identity := 112, stamp := ⟨20,9,1⟩, condition := .contract unknownGuard, effect := .deny}

theorem priorityUnknownVersusLower :
    decideRequest facts f ⟨[priorityPolicy],[r,uncertainDeny],
      [priorityPolicy],[r,uncertainDeny]⟩ q = .indeterminate ∧
    let lower := {uncertainDeny with priority := 1}
    decideRequest facts f ⟨[priorityPolicy],[r,lower],[priorityPolicy],[lower,r]⟩ q = .permit := by
  decide

theorem missingRuleIsNotPermit :
    decideRequest facts f ⟨[priorityPolicy],[r,uncertainDeny],[priorityPolicy],[r]⟩ q
      = .indeterminate := by
  decide

def crossDeny : PolicyRow := {p with identity := ⟨120⟩, stamp := ⟨20,10,1⟩, precedence := -100}
def denial : RuleRow :=
  {r with identity := 121, stamp := ⟨20,11,1⟩, owner := crossDeny.identity, condition := .contract yesGuard, effect := .deny}

theorem crossPolicyDenialDoesNotUsePrecedence :
    decideRequest facts f ⟨[p,crossDeny],[r,denial],[crossDeny,p],[denial,r]⟩ q = .deny := by
  decide

def laterDeny : RuleRow :=
  {r with identity := 123, stamp := ⟨20,12,1⟩, condition := .contract yesGuard, effect := .deny}
def nextFrame : Frame := {f with view := {f.view with watermark := 12}}

theorem equalTimeRecordedLaterDenyRequiresNewCut :
    decideRequest facts f ⟨[p],[r,laterDeny],[p],[r]⟩ q = .permit ∧
    decideRequest facts nextFrame ⟨[p],[r,laterDeny],[p],[r,laterDeny]⟩ q = .deny := by
  decide

theorem allPermitNoRightsThroughInapplicableClauses :
    let appol := {p with combiner := .allPermit}
    let rfalse := {r with condition := .contract noGuard}
    decideRequest facts f ⟨[appol],[rfalse],[appol],[rfalse]⟩ q = .notApplicable := by
  decide

theorem duplicatePolicyDoesNotPermit :
    decideRequest facts f ⟨[p],[r],[p,p],[r]⟩ q = .indeterminate := by
  decide

theorem malformedFrameDoesNotPermit :
    decideRequest facts {f with recordedThrough := 0} policies q = .indeterminate := by
  decide

theorem noCrossPartitionBorrowing :
    let other := {f with scope := 77}
    isApplicable facts other (.known sub) (.known yesGuard) (.known ctx) = .unknown ∧
    hasCapability facts other (.known sub) (.known cap) = .known false ∧
    decideRequest facts other policies q = .indeterminate := by
  decide

theorem expiredContractIsNotEstablishedFalse :
    let localFacts := {facts with contracts := [{yesRow with valid := ⟨0,1⟩}]}
    isApplicable localFacts f (.known sub) (.known yesGuard) (.known ctx) = .unknown := by
  decide

def fullJournal : List Stamp :=
  [grantStamp,srow.stamp,yesRow.stamp,noRow.stamp,unknownRow.stamp,wrongTypeRow.stamp,
   capRow.stamp,p.stamp,r.stamp,uncertainDeny.stamp,crossDeny.stamp,denial.stamp,laterDeny.stamp]

theorem c44WitnessUniquePositions :
    (fullJournal.map (fun r => (r.journal,r.sequence))).Nodup ∧
    (fullJournal.map Stamp.sequence).Pairwise (· < ·) := by
  decide

#print axioms applicabilityThreeWays
#print axioms illTypedApplicabilityNotFalse
#print axioms hostileContextNotBorrowed
#print axioms capabilityAbsenceVsIncomplete
#print axioms capabilityWithUnknownConditionUnresolved
#print axioms positiveCapabilityAndPolicyWithoutAuthority
#print axioms rootedGreenfieldPermit
#print axioms missingCapabilityDoesNotSilentlyDropUnknownRule
#print axioms emptyAndFalseAreNotApplicable
#print axioms unknownPolicyOperandTotal
#print axioms priorityUnknownVersusLower
#print axioms missingRuleIsNotPermit
#print axioms crossPolicyDenialDoesNotUsePrecedence
#print axioms equalTimeRecordedLaterDenyRequiresNewCut
#print axioms allPermitNoRightsThroughInapplicableClauses
#print axioms duplicatePolicyDoesNotPermit
#print axioms malformedFrameDoesNotPermit
#print axioms noCrossPartitionBorrowing
#print axioms expiredContractIsNotEstablishedFalse
#print axioms c44WitnessUniquePositions
end UIF.AuthorityOperatorWitnesses

