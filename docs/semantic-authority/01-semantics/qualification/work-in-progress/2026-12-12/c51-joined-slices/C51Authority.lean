import DisclosureTranscript
import ProtectedCutComposition
import E67RootEvidence

/- RC4.2 C51/C38/C44/C47, direct authority fragment. Exact internal
   revisions, finite protected intent projection, one terminal prior
   grant, and one exact directed ScopeAccess per request. Catalogue bytes
   and accepted prior/withdrawal proof authenticity stay separate. -/
namespace UIF.C51Authority
open UIF.AuthorityOperators
open UIF.ProtectedCutComposition (Member RevisionKey member checkRoster)
open UIF.BootstrapTrust (Stamp View Window visible inWindow)
open UIF.E67TypedScalar (Value)

abbrev Facet := UIF.DisclosureDenotation.Facet
abbrev Path := List UIF.DisclosureDenotation.Segment
abbrev OldGate := UIF.DisclosureDenotation.Gate
abbrev OldRequest := UIF.DisclosureDenotation.Request
abbrev RootContext := UIF.E67RootEvidence.Context
abbrev Admission := UIF.E67RootEvidence.Admission
abbrev Grant := UIF.E67TemporalLineage.Grant

structure EvaluationPin where
  identity : Nat
  frame : Frame
  parameters : List (Nat × Nat)
  datasets : List Nat
  policies : List (Ref .policy)
  visibleRevisions : List Member
  deriving DecidableEq

structure ReleaseKey where
  observer : Ref .principal
  action : Ref .action
  source : Nat
  destination : Nat
  evaluation : EvaluationPin
  target : RevisionKey
  path : Path
  facet : Facet
  deriving DecidableEq

structure Slot where
  key : ReleaseKey
  targetHandle : Nat
  observationFrame : Nat
  intent : Ref .subject
  grant : Nat
  deriving DecidableEq

def oldRequest (s : Slot) : OldRequest :=
  ⟨⟨s.key.observer.revision,s.key.action.revision,s.key.source,s.key.destination,
    s.observationFrame,s.targetHandle,s.key.path⟩,s.key.facet⟩

def policyRequest (s : Slot) : Request :=
  ⟨s.key.action,s.intent,s.key.observer,s.key.evaluation.frame.context⟩

structure Prior where
  identity : Nat
  stamp : Stamp
  admission : Admission

structure GrantRow where
  identity : Nat
  stamp : Stamp
  grant : Grant

structure Withdrawal where
  identity : Nat
  stamp : Stamp
  target : Nat
  boundary : Nat

-- ScopeAccess.source is requester and target is accessed scope in RC4.2.
-- This fragment binds destination as requester and source as accessed scope.
structure Access where
  identity : Nat
  requester : Nat
  accessed : Nat
  authority : Nat
  actions : List (Ref .action)
  stamp : Stamp
  valid : Window

inductive CheckKind where | sensitivity | obligation
  deriving DecidableEq

structure ConstraintRow where
  identity : Nat
  intent : Ref .subject
  kind : CheckKind
  guard : Guard
  stamp : Stamp
  valid : Window

inductive Classification where | ordinary | restricted | rawSecret | unresolved
  deriving DecidableEq

structure ClassRow where
  identity : Nat
  target : RevisionKey
  value : Classification
  stamp : Stamp
  valid : Window

structure Env where
  slots : List Slot
  facts : Facts
  policies : List PolicyRow
  rules : List RuleRow
  context : RootContext
  priors : List Prior
  grants : List GrantRow
  withdrawals : List Withdrawal
  accesses : List Access
  constraints : List ConstraintRow
  classes : List ClassRow

structure Submission where
  policies : List PolicyRow
  rules : List RuleRow

def stampInt (s : Stamp) : UIF.E67TemporalLineage.Stamp :=
  ⟨s.journal,s.sequence,s.recordedAt⟩

-- Existing observation Frame is the observer's base interface, not a
-- permission. Two facets in it must share the exact underlying cut, context,
-- typed target and base parameters, but may have distinct exact policy sets.
def compatiblePublic (s t : Slot) : Bool :=
  let a := s.key.evaluation
  let b := t.key.evaluation
  decide (a.identity = b.identity → a = b) &&
    decide ((oldRequest s).frame = (oldRequest t).frame →
      s.key.target = t.key.target ∧ a.frame = b.frame ∧ a.parameters = b.parameters ∧
      a.datasets = b.datasets ∧ a.visibleRevisions = b.visibleRevisions)

def slotUnique (e : Env) : Bool :=
  decide ((e.slots.map Slot.key).Nodup ∧ (e.slots.map Slot.intent).Nodup ∧
    (e.slots.map oldRequest).Nodup) &&
    e.slots.all (fun s => e.slots.all (compatiblePublic s))

def expectedRows (e : Env) : List Member :=
  e.facts.subjects.map (fun s => member 1 s.subject.revision s.stamp) ++
  e.facts.contracts.map (fun c => member 2 c.contract.revision c.stamp) ++
  e.facts.capabilityRows.map (fun c => member 3 c.identity c.stamp) ++
  e.policies.map (fun p => member 4 p.identity.revision p.stamp) ++
  e.rules.map (fun r => member 5 r.identity r.stamp) ++
  e.priors.map (fun p => member 6 p.identity p.stamp) ++
  e.grants.map (fun g => member 7 g.identity g.stamp) ++
  e.withdrawals.map (fun r => member 8 r.identity r.stamp) ++
  e.accesses.map (fun a => member 9 a.identity a.stamp) ++
  e.constraints.map (fun c => member 10 c.identity c.stamp) ++
  e.classes.map (fun c => member 11 c.identity c.stamp)

def ready (e : Env) (s : Slot) : Bool :=
  let f := s.key.evaluation.frame
  slotUnique e && coherent f &&
    decide (f.scope = s.key.source ∧ f.baseline = e.context.candidate ∧
      e.context.decisionAt = (f.validAt : Int) ∧
      f.view.journal = e.context.decisionStamp.journal ∧
      f.view.watermark < e.context.decisionStamp.sequence ∧
      (f.view.knownAt : Int) ≤ e.context.decisionStamp.recordedAt) &&
    checkRoster f.view (expectedRows e) s.key.evaluation.visibleRevisions

def isCurrent (f : Frame) (stamp : Stamp) (valid : Window) : Bool :=
  decide (visible f.view stamp ∧ inWindow f.validAt valid)

instance (c : RootContext) (a : Admission) (g : Grant) :
    Decidable (UIF.E67RootEvidence.priorMatches c a g) := by
  unfold UIF.E67RootEvidence.priorMatches
  infer_instance

def approvedPrior (e : Env) (f : Frame) (g : Grant) : Bool :=
  e.priors.any (fun r => decide (visible f.view r.stamp ∧ r.admission.stamp = stampInt r.stamp ∧
    UIF.E67RootEvidence.priorMatches e.context r.admission g))

def selectedGrantRows (e : Env) (s : Slot) : List GrantRow :=
  e.grants.filter (fun r => decide (r.identity = s.grant ∧
    visible s.key.evaluation.frame.view r.stamp))

def stableGrant (e : Env) (s : Slot) : Bool :=
  let f := s.key.evaluation.frame
  match selectedGrantRows e s with
  | [r] =>
    let g := r.grant
    let checks := g.conditions.all (fun c => decide
      (evalPredicate e.facts f s.intent ⟨c⟩ f.context = .known true))
    let revoked := e.withdrawals.any (fun w => decide (w.target = g.identity ∧
      visible f.view w.stamp ∧ w.boundary ≤ f.validAt))
    decide (g.identity = r.identity ∧ g.stamp = stampInt r.stamp ∧
      g.issuanceAuthority = none ∧ g.principal = s.key.observer.revision ∧
      s.key.action.revision ∈ g.actions ∧ s.key.source ∈ g.scope ∧
      g.valid.start ≤ (f.validAt : Int) ∧ (f.validAt : Int) < g.valid.finish) &&
      approvedPrior e f g && checks && !revoked
  | _ => false

def exactAccess (e : Env) (s : Slot) : Bool :=
  let f := s.key.evaluation.frame
  let xs := e.accesses.filter (fun r =>
    decide (r.requester = s.key.destination ∧ r.accessed = s.key.source ∧ s.key.action ∈ r.actions) &&
    isCurrent f r.stamp r.valid)
  match xs with
  | [r] => decide (r.authority = s.grant)
  | _ => false

def constraintsOK (e : Env) (s : Slot) (kind : CheckKind) : Bool :=
  let f := s.key.evaluation.frame
  let xs := e.constraints.filter (fun r => decide (r.intent = s.intent ∧ r.kind = kind) &&
    isCurrent f r.stamp r.valid)
  !xs.isEmpty && xs.all (fun r => decide
    (guard e.facts f s.intent r.guard = .known true))

def classificationReleases (e : Env) (s : Slot) : Bool :=
  let f := s.key.evaluation.frame
  match e.classes.filter (fun r => decide (r.target = s.key.target) && isCurrent f r.stamp r.valid) with
  | [r] => decide (r.value = .ordinary ∨ r.value = .restricted)
  | _ => false

def policyInputs (e : Env) (u : Submission) : Policies := ⟨e.policies,e.rules,u.policies,u.rules⟩

def policyReady (e : Env) (s : Slot) (u : Submission) : Bool :=
  let f := s.key.evaluation.frame
  let q := policyRequest s
  sameRows s.key.evaluation.policies ((policySelected f q e.policies).map PolicyRow.identity) &&
    policyClosed f q (policyInputs e u)

def policyPermits (e : Env) (s : Slot) (u : Submission) : Bool :=
  decide (decideRequest e.facts s.key.evaluation.frame (policyInputs e u) (policyRequest s) = .permit)

def denied : OldGate := ⟨false,false,false,false,false,false,true⟩

def derivedGateFor (e : Env) (s : Slot) (u : Submission) : OldGate :=
  if ready e s then
    ⟨stableGrant e s,policyReady e s u,policyPermits e s u,exactAccess e s,
      constraintsOK e s .sensitivity,constraintsOK e s .obligation,!classificationReleases e s⟩
  else denied

def forExact (e : Env) (key : ReleaseKey) (u : Submission) : OldGate :=
  match e.slots.filter (fun s => decide (s.key = key)) with
  | [s] => derivedGateFor e s u
  | _ => denied

def gate (e : Env) (submit : OldRequest → Submission) (req : OldRequest) : OldGate :=
  match e.slots.filter (fun s => decide (oldRequest s = req)) with
  | [s] => derivedGateFor e s (submit req)
  | _ => denied

theorem noSelfApprovedSlot (e : Env) (key : ReleaseKey) (u : Submission)
    (h : ∀ s, s ∈ e.slots → s.key ≠ key) :
    ¬ UIF.DisclosureDenotation.gateOK (forExact e key u) := by
  have hn : e.slots.filter (fun s => decide (s.key = key)) = [] := by
    apply List.eq_nil_iff_forall_not_mem.mpr
    intro s hs
    obtain ⟨hm,hq⟩ := List.mem_filter.mp hs
    exact h s hm (of_decide_eq_true hq)
  simp [forExact,hn,UIF.DisclosureDenotation.gateOK,denied]

theorem openSlotNeverApproves (e : Env) (s : Slot) (u : Submission)
    (h : ready e s = false) :
    ¬ UIF.DisclosureDenotation.gateOK (derivedGateFor e s u) := by
  simp [derivedGateFor, h,UIF.DisclosureDenotation.gateOK,denied]

theorem gateChecksAreNecessary (e : Env) (s : Slot) (u : Submission)
    (h : UIF.DisclosureDenotation.gateOK (derivedGateFor e s u)) :
    ready e s = true ∧ stableGrant e s = true ∧ policyReady e s u = true ∧
      policyPermits e s u = true ∧ exactAccess e s = true ∧
      constraintsOK e s .sensitivity = true ∧ constraintsOK e s .obligation = true ∧
      classificationReleases e s = true := by
  cases hr : ready e s with
  | false => exact False.elim (openSlotNeverApproves e s u hr h)
  | true => simpa [derivedGateFor,hr,UIF.DisclosureDenotation.gateOK] using h

theorem approvedPolicyIsExactPermit (e : Env) (s : Slot) (u : Submission)
    (h : UIF.DisclosureDenotation.gateOK (derivedGateFor e s u)) :
    decideRequest e.facts s.key.evaluation.frame (policyInputs e u) (policyRequest s) = .permit :=
  of_decide_eq_true (gateChecksAreNecessary e s u h).2.2.2.1

theorem missingPriorCannotGrant (e : Env) (s : Slot) (h : e.priors = []) :
    stableGrant e s = false := by
  cases he : selectedGrantRows e s with
  | nil => simp only [stableGrant,he]
  | cons a as =>
    cases as with
    | nil => simp [stableGrant,he,approvedPrior,h]
    | cons b bs => simp only [stableGrant,he]

theorem approvedPriorDistinct (e : Env) (f : Frame) (g : Grant)
    (h : approvedPrior e f g = true) :
    ∃ p, p ∈ e.priors ∧ p.admission.candidate ≠ e.context.candidate := by
  obtain ⟨p,hp,he⟩ := List.any_eq_true.mp h
  have hm := of_decide_eq_true he
  exact ⟨p,hp,UIF.E67RootEvidence.priorCandidateDistinct _ _ _ hm.2.2⟩

theorem secretOrUnresolvedCannotApprove (e : Env) (s : Slot) (u : Submission)
    (h : classificationReleases e s = false) :
    ¬ UIF.DisclosureDenotation.gateOK (derivedGateFor e s u) :=
  fun p => Bool.noConfusion (h.symm.trans (gateChecksAreNecessary e s u p).2.2.2.2.2.2.2)

theorem rejectedGateReturnsOneWithheld (e : Env) (u : OldRequest → Submission)
    (q : OldRequest) (x : UIF.DisclosureDenotation.State)
    (h : ¬ UIF.DisclosureDenotation.gateOK (gate e u q)) :
    UIF.DisclosureDenotation.observeDirect (gate e u) q x = .withheld :=
  UIF.DisclosureDenotation.directDeniedConstant _ _ _ (fun p => h p.1)

theorem instantiatedTranscriptNoninterference (e : Env) (u : OldRequest → Submission)
    (x y : UIF.DisclosureDenotation.State)
    (h : UIF.DisclosureDenotation.LowEq (gate e u) (fun _ => False) x y)
    (strat : UIF.DisclosureTranscript.Strategy) (fuel : Nat)
    (history : UIF.DisclosureTranscript.Transcript) :
    UIF.DisclosureTranscript.replay (gate e u) (fun _ => False) strat x fuel history =
      UIF.DisclosureTranscript.replay (gate e u) (fun _ => False) strat y fuel history :=
  UIF.DisclosureTranscript.adaptiveTranscriptNoninterference h strat fuel history

#print axioms noSelfApprovedSlot
#print axioms openSlotNeverApproves
#print axioms gateChecksAreNecessary
#print axioms approvedPolicyIsExactPermit
#print axioms missingPriorCannotGrant
#print axioms approvedPriorDistinct
#print axioms secretOrUnresolvedCannotApprove
#print axioms rejectedGateReturnsOneWithheld
#print axioms instantiatedTranscriptNoninterference
end UIF.C51Authority

