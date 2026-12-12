import BootstrapProspective
import SEM005CensusReplay
import GreenfieldJointWitness
import GOV001Greenfield

/- Detached joint prospective interpretation. RC4.2 5536de6d at 21fd6de9.
   "Issued" allocation rows here are counterfactual lease facts in the
   mathematical procedure subject, never operational actions taken under the
   bounded bootstrap grant. No prior baseline, historical data, crypto claims,
   candidate pass oracle or operational admission. -/
namespace UIF.ProspectiveJoinedWorld

open UIF
abbrev W := GreenfieldCapacity.Prospective.World
abbrev Lease := GreenfieldCapacity.Prospective.Lease
abbrev CheckResult := LogicalWarrant.Polarity
-- S and Q below expand to the detached source module namespaces.

-- Independently declared public interpretation/identity pins for this world.
def namespaceId : Nat := 4
def contextId : Nat := 87
def interpretationId : Nat := 902
def timeScaleId : Nat := 901
def scopeId : Nat := 10
def candidateId : Nat := 8
def sharedId : Nat := 101
def assertionJournal : Nat := 45
def cut : Nat := 13
def controlId : Nat := 702
def grantId : Nat := 35

def capWorld : W :=
  let p := GreenfieldCapacity.Prospective.prototype
  { p with
    frame := {p.frame with watermark := cut}
    sourceJournal := p.sourceJournal.map (fun r =>
      if r.exactId = 406 then {r with sequence := 14} else r) }

def semReq : Nat := 5
def capReq : Nat := 701

def key (w : W) (normative : Nat) : BootstrapTrust.SubjectKey :=
  ⟨normative,sharedId,w.frame.partition,w.frame.baseline,contextId,⟨2,8⟩⟩

def view (w : W) : BootstrapTrust.View :=
  ⟨w.frame.journal,w.frame.watermark,w.frame.knownAt.toNat,w.frame.validAt.toNat⟩

def exactRef {k : GOV001Greenfield.Kind} (n : Nat) : GOV001Greenfield.Ref k := ⟨⟨namespaceId,n,1⟩⟩
def anchor (w : W) : GOV001Greenfield.Anchor :=
  ⟨GOV001Greenfield.tagged (k := .subject) (exactRef sharedId), exactRef w.frame.partition,
      exactRef w.frame.baseline,exactRef contextId,2,8⟩
def assuranceKey (w : W) (n : Nat) : GOV001Greenfield.ReqKey := ⟨exactRef n, anchor w⟩
def controlKey (w : W) : GOV001Greenfield.CtrlKey := ⟨exactRef controlId, anchor w⟩

def semSpecIds : List Nat := [811,812,813,814,815,816]
def capSpecId : Nat := 820

def claimRoster (w : W) : BootstrapTrust.Population :=
  ⟨32,25,50,[key w semReq,key w capReq],[(key w semReq,semSpecIds),(key w capReq,[capSpecId])],[controlId]⟩

-- These natural codes are only tokens for already checked entries in the
-- fixed finite type/namespace inventory; not hashes or a general serializer.
def selection (w : W) : BootstrapTrust.Selection :=
  ⟨30,w.frame.baseline,BootstrapTrust.candidateBlob,[31],w.members.map (fun m =>
    (m.partition * 100 + m.subject.logicalId,m.revision))⟩

-- The interpretation *identity* is distinct from its time-scale value.
-- This local decoder admits only the explicitly selected full metadata tuple.
def interpretationOf (w : W) : Nat :=
  if w.metaProfile = ⟨900,timeScaleId,1,1000,-1000,1000,12⟩ then interpretationId else 0

def candidatePin (w : W) : BootstrapTrust.Frozen :=
  ⟨8,namespaceId,w.frame.partition,interpretationOf w,34,selection w,claimRoster w⟩
def bootstrap (w : W) : BootstrapTrust.Context := ⟨.bootstrap,none,candidatePin w⟩

-- Expected selection/subjects are written independently of the offered world.
-- The typed declarations, which a digest alone cannot decode, are compared below.
def expectedSemKey : BootstrapTrust.SubjectKey := ⟨5,101,10,8,87,⟨2,8⟩⟩
def expectedCapKey : BootstrapTrust.SubjectKey := ⟨701,101,10,8,87,⟨2,8⟩⟩
def externallySelected : BootstrapTrust.Frozen :=
  ⟨8,4,10,902,34,⟨30,8,BootstrapTrust.candidateBlob,[31],[(1031,11),(1131,12),(1032,13)]⟩,
    ⟨32,25,50,[expectedSemKey,expectedCapKey],
      [(expectedSemKey,[811,812,813,814,815,816]),(expectedCapKey,[820])],[702]⟩⟩

def seed : BootstrapTrust.Seed := ⟨externallySelected,grantId,BootstrapTrust.initialActions,⟨0,8⟩⟩
def grant : BootstrapTrust.Grant :=
  ⟨grantId,8,10,BootstrapTrust.initialActions,⟨0,8⟩,false,none⟩
def materialised : BootstrapTrust.Stamp := ⟨assertionJournal,0,0⟩

def definitionBinding (w : W) : Bool :=
  decide (w.metaProfile.epoch = 900 ∧ w.metaProfile.timeScale = timeScaleId ∧
    w.metaProfile.tickNum = 1 ∧ w.metaProfile.tickDen = 1000 ∧
    w.metaProfile.intLower = -1000 ∧ w.metaProfile.intUpper = 1000 ∧ w.metaProfile.decimalDigits = 12 ∧
    w.frame.baseline = candidateId ∧ w.frame.partition = scopeId ∧
    w.frame.journal = assertionJournal ∧ w.frame.knownAt = 1 ∧ w.frame.validAt = 2 ∧
    w.frame.watermark = cut ∧
    w.members = [⟨8,10,⟨4,1,31⟩,11⟩,⟨8,11,⟨4,1,31⟩,12⟩,⟨8,10,⟨4,1,32⟩,13⟩] ∧
    w.defs = [⟨301,.«interface»,true,44,0,[]⟩,⟨302,.entity,false,44,1,[301]⟩] ∧
    w.units = [⟨10,5,19,2⟩,⟨20,5,19,1⟩] ∧
    w.resources = [⟨101,⟨8,10,⟨4,1,31⟩,2,1⟩,[701],21,false,5,19,some ⟨20,true,5⟩⟩,
      ⟨102,⟨8,10,⟨4,1,32⟩,2,1⟩,[702],22,true,5,19,none⟩] ∧
    w.instances = [⟨⟨4,1,31⟩,11,302⟩,⟨⟨4,1,31⟩,12,302⟩,⟨⟨4,1,32⟩,13,302⟩] ∧
    w.capabilityIds = [701,702])

def req (w : W) (n : Nat) (a : BootstrapTrust.Action) : BootstrapTrust.Request :=
  ⟨8,a,w.frame.partition,key w n,view w⟩

def actionCode : BootstrapTrust.Action → Nat
  | .assess => 1 | .warrant => 2 | .exclude => 3 | .attest => 4
  | .admit => 5 | .issue => 6 | .revoke => 7

def policyId (n : Nat) (a : BootstrapTrust.Action) : Nat := 400 + n*10 + actionCode a

-- External list of policy clauses; applicability is computed from the world
-- and checked against the offer, not a candidate-provided authorization bit.
def authorityPolicies (w : W) : List BootstrapTrust.PolicyRow :=
  [semReq,capReq].flatMap (fun n => BootstrapTrust.initialActions.map (fun a =>
    ⟨policyId n a,req w n a,if definitionBinding w then .yes else .no,.permit⟩))

def policyOffer (n : Nat) (a : BootstrapTrust.Action) : List BootstrapTrust.PolicyRow :=
  [⟨policyId n a,⟨8,a,10,if n = semReq then expectedSemKey else expectedCapKey,⟨45,13,1,2⟩⟩,.yes,.permit⟩]

theorem selectedFresh (w : W) (h : candidatePin w = externallySelected) :
    BootstrapTrust.seedRoot [seed] (bootstrap w) grant := by
  refine ⟨seed,by simp,?_,⟨by decide,fun _ ha => ha⟩⟩
  unfold BootstrapTrust.seedMatches
  simp [seed,bootstrap,grant,h,externallySelected]

theorem genesisActions (n : Nat) (a : BootstrapTrust.Action)
    (hn : n = semReq ∨ n = capReq) (ha : a ∈ BootstrapTrust.initialActions) :
    BootstrapProspective.atGenesisExercise [seed] (bootstrap capWorld) grant materialised
      (req capWorld n a) (authorityPolicies capWorld) (policyOffer n a) [] := by
  refine ⟨?_,by simp [BootstrapProspective.clearAt],?_,?_,?_,ha,?_,?_,?_,?_⟩
  · change BootstrapTrust.visible (view capWorld) materialised
    decide
  · exact selectedFresh capWorld (by decide)
  · rfl
  · rfl
  all_goals rcases hn with h | h <;> subst n <;> cases a <;> try decide
  all_goals simp [BootstrapTrust.initialActions] at ha

theorem executableIssueImpossible :
    ¬ BootstrapTrust.exercise [seed] (bootstrap capWorld) grant (req capWorld capReq .issue)
          (authorityPolicies capWorld) (policyOffer capReq .issue) := by
  intro h
  have hn : BootstrapTrust.Action.issue ∉ grant.actions := BootstrapTrust.seedNoIssue _ _ _ h.1
  exact hn h.2.2.2.1

-- Check actual resolved premises, not an observation's "qualifies" flag.
def allocationSign (w : W) : Option CheckResult :=
  if definitionBinding w &&
    GreenfieldCapacity.Prospective.structuralOK w
  then if w.resources.all (GreenfieldCapacity.Prospective.boundaryOK w)
       then some .positive else some .negative
  else none

theorem derivedPositiveImpliesAllSegments (w : W)
    (h : allocationSign w = some .positive) : GreenfieldCapacity.Prospective.joint w := by
  unfold allocationSign at h
  split at h
  · rename_i hclose
    have hs := (Bool.and_eq_true_iff.mp hclose).2
    apply GreenfieldCapacity.Prospective.validAtEverySegment w hs
    split at h
    · rename_i hb
      exact List.all_eq_true.mp hb
    · contradiction
  · contradiction

-- The independently selected origin is present even when its evidence is
-- unresolved; no omission can turn a missing result into known zero.
def capacityStamp : BootstrapTrust.Stamp := ⟨45,12,1⟩
def computedObservation (w : W) : Option BootstrapTrust.Observation :=
  (allocationSign w).map (fun p => ⟨912,key w capReq,capacityStamp,p⟩)

def positiveOffer : List BootstrapTrust.Observation := [⟨912,expectedCapKey,⟨45,12,1⟩,.positive⟩]
def negativeOffer : List BootstrapTrust.Observation := [⟨912,expectedCapKey,⟨45,12,1⟩,.negative⟩]

def support (w : W) (offer : List BootstrapTrust.Observation) : LogicalWarrant.Value :=
  if BootstrapTrust.visible (view w) capacityStamp then
    match computedObservation w with
    | none => .nonknown .unknown
    | some observed => BootstrapTrust.supports [observed] offer (view w) (key w capReq)
  else .nonknown .unknown

def establishedResidual (w : W) (offer : List BootstrapTrust.Observation) : List BootstrapTrust.SubjectKey :=
  if support w offer = .supported ⟨false,true⟩ then [key w capReq] else []
def unresolvedResidual (w : W) (offer : List BootstrapTrust.Observation) : List BootstrapTrust.SubjectKey :=
  if support w offer = .nonknown .unknown then [key w capReq] else []

inductive Clause where | tags | qualification | noFalse | conflict | nonknown | witness
  deriving DecidableEq
def clauses : List Clause := [.tags,.qualification,.noFalse,.conflict,.nonknown,.witness]

def specNo : Clause → Nat
  | .tags => 811 | .qualification => 812 | .noFalse => 813
  | .conflict => 814 | .nonknown => 815 | .witness => 816

def clauseMeaning : Clause → Prop
  | .tags => SEM005CensusReplay.tagSeparation
  | .qualification => SEM005CensusReplay.exactQualification
  | .noFalse => SEM005CensusReplay.noEvidenceNotFalse
  | .conflict => SEM005CensusReplay.conflictNeverPasses
  | .nonknown => SEM005CensusReplay.nonknownNeverPasses
  | .witness => SEM005CensusReplay.positiveWitness

theorem provedClause : ∀ c, clauseMeaning c
  | .tags => SEM005CensusReplay.slot01_tags
  | .qualification => SEM005CensusReplay.slot02_qualification
  | .noFalse => SEM005CensusReplay.slot03_noFalseByAbsence
  | .conflict => SEM005CensusReplay.slot04_conflict
  | .nonknown => SEM005CensusReplay.slot05_nonknown
  | .witness => SEM005CensusReplay.slot06_positiveWitness

def semClaim : GOV001Greenfield.Ref .claim := exactRef 51
def capClaim : GOV001Greenfield.Ref .claim := exactRef 52

-- Conversion of a checked exact proof to a scoped receipt; call sites must
-- supply the actual proof term, not a success flag or a free oracle.
def proofAssessment (w : W) (c : Clause) (_p : clauseMeaning c) : GOV001Greenfield.AssessmentReceipt :=
  ⟨exactRef (specNo c + 1000),exactRef (specNo c + 100),assuranceKey w semReq,true⟩
def semAssessed (w : W) : List GOV001Greenfield.AssessmentReceipt :=
  clauses.map (fun c => proofAssessment w c (provedClause c))
def semWarrant (w : W) (_p : LogicalWarrant.SEM005) : GOV001Greenfield.WarrantReceipt :=
  ⟨exactRef 71,.inl (assuranceKey w semReq),semClaim,exactRef 601⟩

-- Controlled finite binding: in the true branch the exact decision theorem
-- produces joint capacity evidence and hence the mapped outcome. No receipt
-- when the checked model refutes a premise or either source remains open.
def capWarrants (w : W) : List GOV001Greenfield.WarrantReceipt :=
  if allocationSign w = some .positive then
    [⟨exactRef 72,.inl (assuranceKey w capReq),capClaim,exactRef 602⟩,
     ⟨exactRef 73,.inr (controlKey w),capClaim,exactRef 603⟩]
  else []

theorem capReceiptRequiresJoint (w : W) (r : GOV001Greenfield.WarrantReceipt)
    (hr : r ∈ capWarrants w) : GreenfieldCapacity.Prospective.joint w := by
  unfold capWarrants at hr
  split at hr
  · rename_i h
    exact derivedPositiveImpliesAllSegments w h
  · simp at hr

def capAssessed (w : W) (offer : List BootstrapTrust.Observation) : List GOV001Greenfield.AssessmentReceipt :=
  if support w offer = .supported ⟨true,false⟩ then
    [⟨exactRef 1820,exactRef 920,assuranceKey w capReq,true⟩]
  else if support w offer = .supported ⟨false,true⟩ then
    [⟨exactRef 1820,exactRef 920,assuranceKey w capReq,false⟩]
  else []

-- The overlay token is a finite model reference, not asserted to be a hash.
def assuranceFrame (w : W) : GOV001Greenfield.AttestationFrame :=
  ⟨exactRef w.frame.baseline,exactRef contextId,
    ⟨w.frame.journal,w.frame.watermark,w.frame.knownAt,w.frame.validAt,9001⟩⟩

def appliesWithinExactScope (w : W) : GOV001Greenfield.Applicability :=
  if definitionBinding w && decide (2 ≤ w.frame.validAt ∧ w.frame.validAt < 8)
  then .applies else .unresolved

def joinedTrusted (w : W) (offer : List BootstrapTrust.Observation) : GOV001Greenfield.Trusted :=
  let s := assuranceKey w semReq
  let c := assuranceKey w capReq
  let k := controlKey w
  { profile := ⟨exactRef 25, exactRef w.frame.partition, [.inl s,.inl c,.inr k],
      [⟨s,semClaim,semSpecIds.map (fun n => (exactRef n,.requirement s.normative))⟩,
       ⟨c,capClaim,[(exactRef capSpecId,.requirement c.normative)]⟩]⟩
    frame := assuranceFrame w
    requirements := [⟨s.normative,exactRef 601⟩,⟨c.normative,exactRef 602⟩]
    controls := [⟨k.normative,some c.normative,exactRef 603⟩]
    specifications := (semSpecIds.map (fun n =>
      ⟨exactRef n,.requirement s.normative,exactRef (n+3000),true⟩)) ++
      [⟨exactRef capSpecId,.requirement c.normative,exactRef (capSpecId+3000),true⟩]
    reqApp := [(s,appliesWithinExactScope w),(c,appliesWithinExactScope w)]
    ctrlApp := [(k,appliesWithinExactScope w)]
    specApp := (semSpecIds.map (fun n => ((s,exactRef n),appliesWithinExactScope w))) ++
      [((c,exactRef capSpecId),appliesWithinExactScope w)]
    warrantReceipts := semWarrant w LogicalWarrant.SEM005_parentMathematicalClaim :: capWarrants w
    exclusions := []
    assessments := semAssessed w ++ capAssessed w offer }

-- Separate submission: its spec-instance rows are deliberately in another
-- order and its record bindings are not derived from the expected lists.
def offeredSem : List Nat := [816,812,814,811,815,813]
def assuranceOffer : GOV001Greenfield.Submitted :=
  let sem := assuranceKey capWorld semReq
  let cab := assuranceKey capWorld capReq
  let con := controlKey capWorld
  { attestation := exactRef 100
    profile := exactRef 25
    frame := ⟨exactRef 8,exactRef 87,⟨45,13,1,2,9001⟩⟩
    claims := [⟨capClaim,exactRef 25,cab.normative,cab,[exactRef 820],[exactRef 702]⟩,
      ⟨semClaim,exactRef 25,sem.normative,sem,offeredSem.map exactRef,[]⟩]
    claimCoverage := [⟨exactRef 62,exactRef 100,capClaim,some (exactRef 72),none⟩,
      ⟨exactRef 61,exactRef 100,semClaim,some (exactRef 71),none⟩]
    criteria := (offeredSem.map (fun n =>
      ⟨exactRef (n+100),exactRef n,semClaim,sem.normative,sem.anchor,exactRef (n+3000),true⟩)) ++
      [⟨exactRef 920,exactRef 820,capClaim,cab.normative,cab.anchor,exactRef 3820,true⟩]
    criterionCoverage := (offeredSem.map (fun n =>
      ⟨exactRef (n+200),exactRef 61,exactRef n,some (exactRef (n+100)),[exactRef (n+1000)],none⟩)) ++
      [⟨exactRef 1020,exactRef 62,exactRef 820,some (exactRef 920),[exactRef 1820],none⟩]
    controlCoverage := [⟨exactRef 92,exactRef 100,exactRef 702,con,some (exactRef 62),some (exactRef 73),none⟩] }

-- Global initial sequence roster also includes proof/materialisation rows.
-- Observed selectors do not compare a candidate digest to itself.
def initialSequences (w : W) : List Nat :=
  [materialised.sequence] ++ (w.sourceJournal.map (fun x => x.sequence)) ++
    [6,7,8,9,10,11,capacityStamp.sequence,13]
def visibleInitialSchedule (w : W) : List Nat :=
  (GreenfieldCapacity.Prospective.expected w).map (fun l => l.sequence)

def joined (w : W) : Prop :=
  definitionBinding w = true ∧
  (initialSequences w).Nodup ∧ visibleInitialSchedule w = [1,2,3,4,5] ∧
  BootstrapTrust.selectedRoot [seed] [] (bootstrap w) grant (view w) ∧
  (∀ n, n = semReq ∨ n = capReq → ∀ a, a ∈ BootstrapTrust.initialActions →
    BootstrapProspective.atGenesisExercise [seed] (bootstrap w) grant materialised
      (req w n a) (authorityPolicies w) (policyOffer n a) []) ∧
  LogicalWarrant.SEM005 ∧
  LogicalWarrant.qualifiesValue (support w positiveOffer) = true ∧
  GreenfieldCapacity.Prospective.joint w ∧
  GOV001Greenfield.prospective (joinedTrusted w positiveOffer) assuranceOffer = true

theorem oneJointInitialWorld : joined capWorld := by
  refine ⟨by decide,by decide,by decide,Or.inl (selectedFresh capWorld (by decide)),?_,
    LogicalWarrant.SEM005_parentMathematicalClaim,by decide,?_,by decide⟩
  · intro n hn a ha; exact genesisActions n a hn ha
  · exact derivedPositiveImpliesAllSegments capWorld (by decide)

-- Mutant is independently populated with the compatible but excessive
-- 4 half-units (plus the first lease's 2), leaving structural closure intact.
def overloadRow (l : Lease) : Lease :=
  if l.exactId = 402 then {l with quantity := some ⟨20,true,4⟩} else l
def overload : W :=
  { capWorld with
    sourceJournal := capWorld.sourceJournal.map overloadRow
    submitted := capWorld.submitted.map overloadRow }

theorem overloadYieldsExactNegativeResidual :
    GreenfieldCapacity.Prospective.structuralOK overload = true ∧
    GreenfieldCapacity.load 4 (GreenfieldCapacity.Prospective.demands overload GreenfieldCapacity.Prospective.shared) = 6 ∧
    support overload negativeOffer = .supported ⟨false,true⟩ ∧
    establishedResidual overload negativeOffer = [expectedCapKey] ∧
    unresolvedResidual overload negativeOffer = [] ∧
    GOV001Greenfield.prospective (joinedTrusted overload negativeOffer) assuranceOffer = false := by decide

theorem wrongPositiveCannotHideOverload :
    support overload positiveOffer = .nonknown .unknown ∧
    GOV001Greenfield.prospective (joinedTrusted overload positiveOffer) assuranceOffer = false := by decide

theorem omittedLeaseIsUnresolvedNotEstablished :
    let missing := {capWorld with submitted := capWorld.submitted.drop 1}
    support missing positiveOffer = .nonknown .unknown ∧
      establishedResidual missing positiveOffer = [] ∧
      unresolvedResidual missing positiveOffer = [expectedCapKey] := by decide

theorem wrongSharedViewCannotSplitTheory :
    ¬ joined {capWorld with frame := {capWorld.frame with watermark := cut-1}} := by
  intro h
  have he := h.1
  have no : definitionBinding {capWorld with frame := {capWorld.frame with watermark := cut-1}} = false := by decide
  rw [no] at he
  contradiction

theorem missingMandatoryNotCovered :
    GOV001Greenfield.prospective (joinedTrusted capWorld positiveOffer)
      {assuranceOffer with criterionCoverage := assuranceOffer.criterionCoverage.drop 1} = false := by decide

theorem sameTimeScaleDifferentEpochCannotUseSeed :
    ¬ BootstrapTrust.seedRoot [seed]
      (bootstrap {capWorld with metaProfile := {capWorld.metaProfile with epoch := 999}}) grant := by
  rintro ⟨s,hs,hpin,_⟩
  have eq := List.mem_singleton.mp hs
  subst s
  have bad : ¬ seed.pin =
      (bootstrap {capWorld with metaProfile := {capWorld.metaProfile with epoch := 999}}).pin := by
    decide
  exact bad hpin.2.2.1

#print axioms selectedFresh
#print axioms genesisActions
#print axioms executableIssueImpossible
#print axioms derivedPositiveImpliesAllSegments
#print axioms provedClause
#print axioms capReceiptRequiresJoint
#print axioms oneJointInitialWorld
#print axioms overloadYieldsExactNegativeResidual
#print axioms wrongPositiveCannotHideOverload
#print axioms omittedLeaseIsUnresolvedNotEstablished
#print axioms wrongSharedViewCannotSplitTheory
#print axioms missingMandatoryNotCovered
#print axioms sameTimeScaleDifferentEpochCannotUseSeed

end UIF.ProspectiveJoinedWorld
