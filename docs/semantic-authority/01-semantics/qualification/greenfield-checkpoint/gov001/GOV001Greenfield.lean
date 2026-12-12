import Std

/- Detached greenfield GOV-001 assurance-graph projection for selected RC4.2
   fields. Trusted profile/records/results are separate from the submitted
   overlay; no accepted history, operation, admission record or promotion. -/
namespace UIF.GOV001Greenfield

inductive Kind where
  | requirement | control | specification | claim | profile | subject | scope
  | baseline | context | expression | criterion | assessment | claimCoverage
  | controlCoverage | criterionCoverage | attestation | warrant | exclusion
  | transformation | pkg | fidelity | deployment | recovery | bootstrapManifest
  deriving DecidableEq

structure Exact where
  namespaceId : Nat
  logicalId : Nat
  revision : Nat
  deriving DecidableEq

structure Ref (_k : Kind) where
  exact : Exact
  deriving DecidableEq

def tagged {k : Kind} (r : Ref k) : Kind × Exact := (k,r.exact)

theorem distinctSubjectSorts {k l : Kind} (hne : k ≠ l) (a : Ref k) (b : Ref l) :
    tagged a ≠ tagged b := fun h => hne (congrArg Prod.fst h)

theorem sameSortExactIdentity {k : Kind} (a b : Ref k) (h : tagged a = tagged b) :
    a = b := by
  cases a
  cases b
  cases congrArg Prod.snd h
  rfl

structure Anchor where
  subject : Kind × Exact
  partition : Ref .scope
  candidate : Ref .baseline
  context : Ref .context
  validFrom : Int
  validUntil : Int
  deriving DecidableEq

structure ViewPin where
  journal : Nat
  watermark : Nat
  knownAt : Int
  validAt : Int
  overlayToken : Nat
  deriving DecidableEq

structure AttestationFrame where
  candidate : Ref .baseline
  context : Ref .context
  view : ViewPin
  deriving DecidableEq

structure Key (k : Kind) where
  normative : Ref k
  anchor : Anchor
  deriving DecidableEq

abbrev ReqKey := Key .requirement
abbrev CtrlKey := Key .control
abbrev RequiredSubject := ReqKey ⊕ CtrlKey

inductive Owner where
  | requirement (ref : Ref .requirement)
  | control (ref : Ref .control)
  | transformation (ref : Ref .transformation)
  | pkg (ref : Ref .pkg)
  | fidelity (ref : Ref .fidelity)
  | deployment (ref : Ref .deployment)
  | recovery (ref : Ref .recovery)
  | bootstrapManifest (ref : Ref .bootstrapManifest)
  deriving DecidableEq

inductive Applicability where
  | applies | doesNotApply | unresolved
  deriving DecidableEq

structure Requirement where
  identity : Ref .requirement
  desired : Ref .expression
  deriving DecidableEq

structure Control where
  identity : Ref .control
  requirement : Option (Ref .requirement)
  outcome : Ref .expression
  deriving DecidableEq

structure Specification where
  identity : Ref .specification
  owner : Owner
  predicate : Ref .expression
  mandatory : Bool
  deriving DecidableEq

structure ClaimPin where
  -- Profile populationManifest pins exact claim ID and selected spec IDs.
  key : ReqKey
  identity : Ref .claim
  specs : List (Ref .specification × Owner)
  deriving DecidableEq

structure AdmissionProfile where
  identity : Ref .profile
  scope : Ref .scope
  requiredSubjects : List RequiredSubject
  claimPins : List ClaimPin
  deriving DecidableEq

structure AdmissionClaim where
  identity : Ref .claim
  profile : Ref .profile
  requirement : Ref .requirement
  subjectKey : ReqKey
  criteria : List (Ref .specification)
  controls : List (Ref .control)
  deriving DecidableEq

structure ClaimCoverage where
  identity : Ref .claimCoverage
  attestation : Ref .attestation
  claim : Ref .claim
  warrant : Option (Ref .warrant)
  exclusion : Option (Ref .exclusion)
  deriving DecidableEq

structure Criterion where
  identity : Ref .criterion
  specification : Ref .specification
  admissionClaim : Ref .claim
  originRequirement : Ref .requirement
  obligationAnchor : Anchor
  predicate : Ref .expression
  mandatory : Bool
  deriving DecidableEq

structure CriterionCoverage where
  identity : Ref .criterionCoverage
  claimCoverage : Ref .claimCoverage
  specification : Ref .specification
  criterion : Option (Ref .criterion)
  assessments : List (Ref .assessment)
  exclusion : Option (Ref .exclusion)
  deriving DecidableEq

structure ControlCoverage where
  identity : Ref .controlCoverage
  attestation : Ref .attestation
  control : Ref .control
  subjectKey : CtrlKey
  claimCoverage : Option (Ref .claimCoverage)
  warrant : Option (Ref .warrant)
  exclusion : Option (Ref .exclusion)
  deriving DecidableEq

structure WarrantReceipt where
  -- Independently qualified C25 exact-binding observations, not a
  -- candidate disposition flag. Candidate/context/segment come from key.
  identity : Ref .warrant
  target : RequiredSubject
  claim : Ref .claim
  conclusion : Ref .expression
  deriving DecidableEq

structure ExclusionReceipt where
  -- Independently established exclusion, for the exact instance and profile.
  identity : Ref .exclusion
  profile : Ref .profile
  target : RequiredSubject
  specification : Option (Ref .specification)
  criterion : Option (Ref .criterion)
  deriving DecidableEq

structure AssessmentReceipt where
  -- Independently derived effective evidence population in a fixed view.
  identity : Ref .assessment
  criterion : Ref .criterion
  claim : ReqKey
  pass : Bool
  deriving DecidableEq

structure Trusted where
  profile : AdmissionProfile
  frame : AttestationFrame
  requirements : List Requirement
  controls : List Control
  specifications : List Specification
  reqApp : List (ReqKey × Applicability)
  ctrlApp : List (CtrlKey × Applicability)
  specApp : List ((ReqKey × Ref .specification) × Applicability)
  warrantReceipts : List WarrantReceipt
  exclusions : List ExclusionReceipt
  assessments : List AssessmentReceipt

structure Submitted where
  attestation : Ref .attestation
  profile : Ref .profile
  frame : AttestationFrame
  claims : List AdmissionClaim
  claimCoverage : List ClaimCoverage
  criteria : List Criterion
  criterionCoverage : List CriterionCoverage
  controlCoverage : List ControlCoverage

-- Exact membership PLUS multiplicity, unlike the historical E49 mask.
def exactlyOnce {A : Type} [DecidableEq A] (expected actual : List A) : Bool :=
  (expected.all (fun a => decide (actual.count a = 1))) &&
    (actual.all (fun a => decide (expected.count a = 1)))

theorem exactCount {A : Type} [DecidableEq A] {expected actual : List A} {a : A}
    (h : exactlyOnce expected actual = true) (ha : a ∈ expected) : actual.count a = 1 := by
  exact of_decide_eq_true (List.all_eq_true.mp (Bool.and_eq_true_iff.mp h).1 a ha)

theorem noExtra {A : Type} [DecidableEq A] {expected actual : List A} {a : A}
    (h : exactlyOnce expected actual = true) (ha : a ∈ actual) : expected.count a = 1 :=
  of_decide_eq_true (List.all_eq_true.mp (Bool.and_eq_true_iff.mp h).2 a ha)

def resolve {A B : Type} [DecidableEq B] (f : A → B) (key : B) (xs : List A) : Option A :=
  match xs.filter (fun x => decide (f x = key)) with | [a] => some a | _ => none

def reqKeys (p : AdmissionProfile) : List ReqKey :=
  p.requiredSubjects.filterMap (fun | .inl k => some k | .inr _ => none)

def controlKeys (p : AdmissionProfile) : List CtrlKey :=
  p.requiredSubjects.filterMap (fun | .inl _ => none | .inr k => some k)

def controlClaims (t : Trusted) (r : ReqKey) : List (Ref .control) :=
  ((controlKeys t.profile).filter (fun k =>
      if let some d := resolve Control.identity k.normative t.controls then
        decide (d.requirement = some r.normative ∧ k.anchor = r.anchor)
      else false)).map Key.normative

def claimsFor (s : Submitted) (r : Ref .claim) : Option ClaimCoverage :=
  resolve ClaimCoverage.claim r s.claimCoverage

def framedAnchor (t : Trusted) (a : Anchor) : Bool :=
  decide (a.partition = t.profile.scope ∧ a.candidate = t.frame.candidate ∧
    a.context = t.frame.context ∧ a.validFrom ≤ t.frame.view.validAt ∧
    t.frame.view.validAt < a.validUntil)

def frameOK (t : Trusted) (s : Submitted) : Bool :=
  decide (t.profile.identity = s.profile ∧ t.frame = s.frame) &&
    (t.profile.requiredSubjects.all fun
      | .inl r => framedAnchor t r.anchor
      | .inr c => framedAnchor t c.anchor)

def closedGraph (t : Trusted) (s : Submitted) : Bool :=
  frameOK t s &&
  exactlyOnce (reqKeys t.profile) (t.profile.claimPins.map ClaimPin.key) &&
  exactlyOnce (reqKeys t.profile) (s.claims.map AdmissionClaim.subjectKey) &&
  exactlyOnce (controlKeys t.profile) (s.controlCoverage.map ControlCoverage.subjectKey) &&
  exactlyOnce (t.profile.claimPins.map ClaimPin.identity) (s.claimCoverage.map ClaimCoverage.claim) &&
  exactlyOnce (s.claimCoverage.map ClaimCoverage.identity) (s.claimCoverage.map ClaimCoverage.identity) &&
  exactlyOnce (s.claims.map AdmissionClaim.identity) (s.claims.map AdmissionClaim.identity) &&
  exactlyOnce (s.controlCoverage.map ControlCoverage.identity) (s.controlCoverage.map ControlCoverage.identity) &&
  exactlyOnce (s.criterionCoverage.map CriterionCoverage.identity) (s.criterionCoverage.map CriterionCoverage.identity) &&
  exactlyOnce (s.criteria.map Criterion.identity) (s.criteria.map Criterion.identity) &&
  exactlyOnce (s.criterionCoverage.filterMap CriterionCoverage.criterion) (s.criteria.map Criterion.identity) &&
  (s.criterionCoverage.all fun cc =>
    (resolve ClaimCoverage.identity cc.claimCoverage s.claimCoverage).isSome)

def exclusionOK (t : Trusted) (target : RequiredSubject) (e : Option (Ref .exclusion)) : Bool :=
  match e with
  | none => false
  | some r => decide ((resolve ExclusionReceipt.identity r t.exclusions) = some ⟨r,t.profile.identity,target,none,none⟩)

def warrantOK (t : Trusted) (target : RequiredSubject) (c : Ref .claim)
    (outcome : Ref .expression) (w : Option (Ref .warrant)) : Bool :=
  match w with
  | none => false
  | some r => decide ((resolve WarrantReceipt.identity r t.warrantReceipts) = some ⟨r,target,c,outcome⟩)

def criterionMatches (pin : ClaimPin) (sp : Specification) (c : Criterion) : Bool :=
    decide (c.specification = sp.identity ∧ c.admissionClaim = pin.identity ∧
      c.obligationAnchor = pin.key.anchor ∧ c.originRequirement = pin.key.normative ∧
      c.predicate = sp.predicate ∧ c.mandatory = sp.mandatory)

def criterionPass (t : Trusted) (s : Submitted) (pin : ClaimPin) (cc : CriterionCoverage)
    (sp : Specification) : Bool := Id.run do
  let some cr := cc.criterion | return false
  let some c := resolve Criterion.identity cr s.criteria | return false
  let obs := t.assessments.filter (fun a => decide (a.criterion = cr ∧ a.claim = pin.key))
  return criterionMatches pin sp c && cc.exclusion.isNone &&
    exactlyOnce (obs.map AssessmentReceipt.identity) cc.assessments &&
    !obs.isEmpty && obs.all AssessmentReceipt.pass

def specResult (t : Trusted) (s : Submitted) (pin : ClaimPin) (cc : CriterionCoverage) : Bool × Bool := Id.run do
  let some (_,owner) := resolve Prod.fst cc.specification pin.specs | return (false,false)
  let some sp := resolve Specification.identity cc.specification t.specifications | return (false,false)
  let some app := resolve Prod.fst (pin.key,cc.specification) t.specApp | return (false,false)
  if !(decide (sp.owner = owner) && sp.mandatory) then return (false,false)
  match app.2 with
  | .unresolved => return (false,false)
  | .applies =>
    let pass := criterionPass t s pin cc sp
    return (pass,pass)
  | .doesNotApply =>
    let some er := cc.exclusion | return (false,false)
    let coherent := match cc.criterion with
      | none => true
      | some cr => match resolve Criterion.identity cr s.criteria with
        | none => false
        | some ci => criterionMatches pin sp ci
    let expected := ExclusionReceipt.mk er t.profile.identity (.inl pin.key) (some cc.specification) cc.criterion
    return (coherent && cc.assessments.isEmpty &&
      decide ((resolve ExclusionReceipt.identity er t.exclusions) = some expected),false)

def claimResult (t : Trusted) (s : Submitted) (pin : ClaimPin) : Bool × Bool := Id.run do
  let some r := resolve Requirement.identity pin.key.normative t.requirements | return (false,false)
  let some c := resolve AdmissionClaim.subjectKey pin.key s.claims | return (false,false)
  let some cc := claimsFor s pin.identity | return (false,false)
  let some app := resolve Prod.fst pin.key t.reqApp | return (false,false)
  let cs := s.criterionCoverage.filter (fun x => decide (x.claimCoverage = cc.identity))
  let coherent := decide (c.identity = pin.identity ∧ c.profile = t.profile.identity ∧
        c.requirement = r.identity ∧ cc.attestation = s.attestation) &&
      !pin.specs.isEmpty && exactlyOnce (pin.specs.map Prod.fst) c.criteria &&
      exactlyOnce (pin.specs.map Prod.fst) (cs.map CriterionCoverage.specification) &&
      exactlyOnce (controlClaims t pin.key) c.controls
  if !coherent then return (false,false)
  match app.2 with
  | .unresolved => return (false,false)
  | .doesNotApply => return (exclusionOK t (.inl pin.key) cc.exclusion,false)
  | .applies =>
    let pass := cc.exclusion.isNone &&
      (cs.all fun row => (specResult t s pin row).1) &&
      (cs.any fun row => (specResult t s pin row).2) &&
      warrantOK t (.inl pin.key) c.identity r.desired cc.warrant
    return (pass,pass)

def controlResult (t : Trusted) (s : Submitted) (cc : ControlCoverage) : Bool := Id.run do
  let some d := resolve Control.identity cc.subjectKey.normative t.controls | return false
  let some app := resolve Prod.fst cc.subjectKey t.ctrlApp | return false
  if !(decide (cc.control = d.identity ∧ cc.attestation = s.attestation)) then return false
  match app.2 with
  | .unresolved => return false
  | .doesNotApply => return exclusionOK t (.inr cc.subjectKey) cc.exclusion
  | .applies =>
    let some r := d.requirement | return false
    let some p := resolve ClaimPin.key ⟨r,cc.subjectKey.anchor⟩ t.profile.claimPins | return false
    let some mapped := claimsFor s p.identity | return false
    return cc.exclusion.isNone && (claimResult t s p).2 &&
      decide (cc.claimCoverage = some mapped.identity) &&
      warrantOK t (.inr cc.subjectKey) p.identity d.outcome cc.warrant

def prospective (t : Trusted) (s : Submitted) : Bool :=
  closedGraph t s &&
  t.profile.claimPins.all (fun pin => (claimResult t s pin).1) &&
  t.profile.claimPins.any (fun pin => (claimResult t s pin).2) &&
  s.controlCoverage.all (controlResult t s)

theorem closedControls {t : Trusted} {s : Submitted} (h : closedGraph t s = true) :
    exactlyOnce (controlKeys t.profile) (s.controlCoverage.map ControlCoverage.subjectKey) = true := by
  unfold closedGraph at h
  simp only [Bool.and_eq_true_iff] at h
  exact h.1.1.1.1.1.1.1.1.2

theorem applicableControlNeverOmitted {t : Trusted} {s : Submitted} (k : CtrlKey)
    (hk : k ∈ controlKeys t.profile) (h : prospective t s = true) :
    (s.controlCoverage.map ControlCoverage.subjectKey).count k = 1 := by
  unfold prospective at h
  simp only [Bool.and_eq_true_iff] at h
  exact exactCount (closedControls h.1.1.1) hk

theorem noUnselectedControl {t : Trusted} {s : Submitted} (k : CtrlKey)
    (hk : k ∈ s.controlCoverage.map ControlCoverage.subjectKey)
    (h : prospective t s = true) : (controlKeys t.profile).count k = 1 := by
  unfold prospective at h
  simp only [Bool.and_eq_true_iff] at h
  exact noExtra (closedControls h.1.1.1) hk

theorem nonvacuousPassingClaim {t : Trusted} {s : Submitted} (h : prospective t s = true) :
    ∃ p, p ∈ t.profile.claimPins ∧ (claimResult t s p).2 = true := by
  unfold prospective at h
  simp only [Bool.and_eq_true_iff] at h
  exact List.any_eq_true.mp h.1.2

theorem applyingControlMapsExactClaim {t : Trusted} {s : Submitted} (cc : ControlCoverage)
    (app : resolve Prod.fst cc.subjectKey t.ctrlApp = some (cc.subjectKey, .applies))
    (h : controlResult t s cc = true) :
    ∃ d req pin mapped,
      resolve Control.identity cc.subjectKey.normative t.controls = some d ∧
      d.requirement = some req ∧
      resolve ClaimPin.key ⟨req,cc.subjectKey.anchor⟩ t.profile.claimPins = some pin ∧
      claimsFor s pin.identity = some mapped ∧
      cc.claimCoverage = some mapped.identity ∧ (claimResult t s pin).2 = true ∧
      warrantOK t (.inr cc.subjectKey) pin.identity d.outcome cc.warrant = true := by
  cases hd : resolve Control.identity cc.subjectKey.normative t.controls with
  | none => simp [controlResult, hd] at h
  | some d =>
    by_cases hc : cc.control = d.identity ∧ cc.attestation = s.attestation
    · cases hr : d.requirement with
      | none => simp [controlResult, hd, app, hc, hr] at h
      | some req =>
        cases hp : resolve ClaimPin.key ⟨req,cc.subjectKey.anchor⟩ t.profile.claimPins with
        | none => simp [controlResult, hd, app, hc, hr, hp] at h
        | some pin =>
          cases hm : claimsFor s pin.identity with
          | none => simp [controlResult, hd, app, hc, hr, hp, hm] at h
          | some mapped =>
            simp [controlResult, hd, app, hc, hr, hp, hm] at h
            exact ⟨d,req,pin,mapped,rfl,hr,hp,hm,h.1.2,h.1.1.2,h.2⟩
    · simp [controlResult, hd, app, hc] at h

#print axioms applyingControlMapsExactClaim
#print axioms distinctSubjectSorts
#print axioms sameSortExactIdentity
#print axioms exactCount
#print axioms noExtra
#print axioms closedControls
#print axioms applicableControlNeverOmitted
#print axioms noUnselectedControl
#print axioms nonvacuousPassingClaim
end UIF.GOV001Greenfield
