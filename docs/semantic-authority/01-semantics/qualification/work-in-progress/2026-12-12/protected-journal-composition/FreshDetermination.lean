import AuthorityOperatorWitnesses

/- Prospective C38/C44/C47/C50 finite bridge for one scoped verification
   method and one evidence occurrence per assessment. Source objects and
   cross-journal projections are independently authenticated exact inputs.
   No qualification bit is an input. No comparison of cross-journal sequences. -/
namespace UIF.FreshDetermination
open UIF.AuthorityOperators
open UIF.BootstrapTrust (Stamp View Window SubjectKey visible inWindow seedMatches initialActions)
open UIF.BootstrapProspective (Withdrawal)

inductive RecordRole where | verification | assessment
  deriving DecidableEq

structure Key where
  sort : RecordRole
  subject : SubjectKey
  procedure : Nat
  trustPolicy : Nat
  artifactSubject : Nat
  deriving DecidableEq

inductive Purpose where
  | record : Key → Nat → Purpose
  | replace : Key → Nat → Nat → Nat → Purpose
  deriving DecidableEq

structure Determination where
  identity : Nat
  key : Key
  recorded : Stamp
  before : View
  valid : Window
  actor : Ref .principal
  artifact : Nat
  verification : Option Nat
  supersedes : List Nat
  boundary : Option Nat
  deriving DecidableEq

structure Observation where
  identity : Nat
  stamp : Stamp
  subject : Nat
  procedure : Nat
  trustPolicy : Nat
  octets : List UInt8
  deriving DecidableEq

structure ProcedureBinding where
  procedure : Nat
  trustPolicy : Nat
  artifactSubject : Nat
  expectedOctets : List UInt8
  deriving DecidableEq

-- Independently fixed prior-frame link: it asserts correspondence of exact
-- purpose/cuts/operands, never an authorization or verification result.
structure Composition where
  purpose : Purpose
  evidencePrior : View
  authorityFrame : Frame
  query : Request
  grantRequest : BRequest
  submittedPolicies : List PolicyRow
  submittedRules : List RuleRow

structure Env where
  context : BContext
  seeds : List BSeed
  grant : BGrant
  materialised : Stamp
  withdrawals : List Withdrawal
  actionMap : List (Ref .action × BAction)
  facts : Facts
  policyRows : List PolicyRow
  ruleRows : List RuleRow
  evidenceJournal : Nat
  observations : List Observation
  procedures : List ProcedureBinding
  determinations : List Determination
  compositions : List Composition

def localPrior (e : Env) (r : Determination) : Bool :=
  decide (r ∈ e.determinations ∧ r.recorded.journal = e.evidenceJournal ∧
    r.before.journal = e.evidenceJournal ∧ r.before.watermark < r.recorded.sequence ∧
    r.before.knownAt ≤ r.recorded.recordedAt ∧
    r.before.validAt ≤ r.recorded.recordedAt ∧ r.valid.start < r.valid.finish)

def linked (e : Env) (r : Determination) (p : Purpose) : List Composition :=
  e.compositions.filter (fun x => decide (x.purpose = p ∧
    x.evidencePrior = r.before))

def seedOK (c : BContext) (g : BGrant) (s : BSeed) : Bool :=
  decide (seedMatches s c g ∧ s.actions ≠ []) &&
    s.actions.all (fun a => decide (a ∈ initialActions))

theorem seedOKExact (c : BContext) (g : BGrant) (s : BSeed) :
    seedOK c g s = true ↔
      seedMatches s c g ∧ UIF.BootstrapTrust.validSeedActions s := by
  simp [seedOK,UIF.BootstrapTrust.validSeedActions,and_assoc]

instance (f : Frame) (q : Request) (c : BContext) (b : BRequest)
    (m : List (Ref .action × BAction)) : Decidable (aligned f q c b m) := by
  unfold aligned
  infer_instance

def allowedRole (r : Determination) : BAction :=
  match r.key.sort with
  | .verification => .attest
  | .assessment => .assess

def clear (e : Env) (v : View) : Bool :=
  !(e.withdrawals.any (fun w => decide (w.target = e.grant.identity ∧
    visible v w.stamp ∧ w.effect ≤ v.validAt)))

def linkedGrant (e : Env) (r : Determination) (x : Composition) : Bool :=
  let b := x.grantRequest
  let g := e.grant
  -- Operation subject is independently projected by the exact Purpose.
  -- Seed competence is for its exact normative subject, not a new seed grant
  -- per replacement. Both views bind the same action, principal and scope.
  let normQuery := {x.query with subject := ⟨r.key.subject.subject⟩}
  decide (aligned x.authorityFrame normQuery e.context b e.actionMap ∧
    b.subject = r.key.subject ∧ x.query.principal = r.actor ∧
    b.action = allowedRole r ∧ x.authorityFrame.view.journal ≠ r.before.journal ∧
    x.authorityFrame.validAt = r.before.validAt ∧
    x.authorityFrame.view.knownAt ≤ r.recorded.recordedAt ∧
    b.actor = g.principal ∧ b.scope = g.scope ∧ b.action ∈ g.actions ∧
    b.subject ∈ e.context.pin.population.subjects ∧
    inWindow b.view.validAt g.valid ∧ inWindow b.view.validAt b.subject.segment ∧
    visible b.view e.materialised)
    && e.seeds.any (seedOK e.context g) && clear e b.view

def authorised (e : Env) (r : Determination) (p : Purpose) : Bool :=
  localPrior e r &&
    match linked e r p with
    | [x] => linkedGrant e r x && decide (
        decideRequest e.facts x.authorityFrame
          ⟨e.policyRows,e.ruleRows,x.submittedPolicies,x.submittedRules⟩ x.query = .permit)
    | _ => false

theorem noCrossJournalInference (e : Env) (r : Determination) (p : Purpose)
    (h : linked e r p = []) : authorised e r p = false := by simp [authorised,h]

theorem mismatchedCrossJournalBlocks (e : Env) (r : Determination) (p : Purpose)
    (a : View) (h : a ≠ r.before)
    (hx : ∀ x, x ∈ e.compositions → x.evidencePrior = a) :
    authorised e r p = false := by
  apply noCrossJournalInference
  unfold linked
  apply List.eq_nil_iff_forall_not_mem.mpr
  intro x hm
  have hv := of_decide_eq_true (List.mem_filter.mp hm).2
  exact h ((hx x (List.mem_filter.mp hm).1).symm.trans hv.2)

theorem everyAuthorisationHasExactLink (e : Env) (r : Determination) (p : Purpose)
    (h : authorised e r p = true) :
    ∃ x, x ∈ e.compositions ∧ x.purpose = p ∧ x.evidencePrior = r.before := by
  cases he : linked e r p with
  | nil => simp [authorised,he] at h
  | cons a as =>
    have hm : a ∈ linked e r p := by simp [he]
    have hh := List.mem_filter.mp hm
    have hk := of_decide_eq_true hh.2
    exact ⟨a,hh.1,hk.1,hk.2⟩

def relevant (f : View) (k : Key) (r : Determination) : Bool :=
  decide (r.key = k ∧ visible f r.recorded)

def resolvePrior (e : Env) (r : Determination) (id : Nat) : List Determination :=
  e.determinations.filter (fun old => relevant r.before r.key old && decide (old.identity = id))

def observationResult (e : Env) (r : Determination) : Option Bool :=
  let a := e.observations.filter (fun x => decide (x.identity = r.artifact ∧
    x.subject = r.key.artifactSubject ∧ x.procedure = r.key.procedure ∧
    x.trustPolicy = r.key.trustPolicy ∧ visible r.before x.stamp))
  let p := e.procedures.filter (fun x => decide (x.artifactSubject = r.key.artifactSubject ∧
    x.procedure = r.key.procedure ∧ x.trustPolicy = r.key.trustPolicy))
  match a,p with
  | [x],[y] => some (decide (x.octets = y.expectedOctets))
  | _,_ => none

def verifyRecord (e : Env) (r : Determination) : Option Bool :=
  if decide (r.key.sort = .verification ∧ r.verification = none) &&
    authorised e r (.record r.key r.identity) then observationResult e r else none

structure Edge where
  source : Determination
  target : Nat
  boundary : Option Nat
  deriving DecidableEq

def actualEdges (e : Env) (f : View) (k : Key) : List Edge :=
  ((e.determinations.filter (relevant f k)).flatMap
    (fun r => r.supersedes.map (fun id => ⟨r,id,r.boundary⟩)))

def validEdge (e : Env) (qualifiedRecord : Determination → Option Bool) (l : Edge) : Bool :=
  match l.boundary, resolvePrior e l.source l.target with
  | some b,[old] => decide (l.target ∈ l.source.supersedes ∧ l.boundary = l.source.boundary ∧
      l.target ≠ l.source.identity ∧
      old.before.validAt < l.source.before.validAt ∧ l.source.before.validAt ≤ b) &&
      (qualifiedRecord l.source).isSome &&
      authorised e l.source (.replace l.source.key l.source.identity l.target b)
  | _,_ => false

-- Exact normalization binds all submitted targets to declared source fields.
-- A malformed relevant edge is kept in the required population and blocks.
def edgeClosure (e : Env) (f : View) (k : Key)
    (qualifiedRecord : Determination → Option Bool) (submitted : List Edge) : Bool :=
  let xs := actualEdges e f k
  decide (xs.Nodup ∧ submitted.Nodup) && sameRows xs submitted &&
    xs.all (validEdge e qualifiedRecord)

def suppressed (e : Env) (f : View) (k : Key)
    (qualifiedRecord : Determination → Option Bool) (r : Determination) : Bool :=
  (actualEdges e f k).any (fun l => decide (l.target = r.identity) &&
    (match l.boundary with
      | some b => decide (b ≤ f.validAt)
      | none => false) && validEdge e qualifiedRecord l)

def currentRows (e : Env) (f : View) (k : Key)
    (qualifiedRecord : Determination → Option Bool) : List Determination :=
  e.determinations.filter (fun r => relevant f k r &&
    decide (r.before.validAt ≤ f.validAt ∧ inWindow f.validAt r.valid) &&
    !suppressed e f k qualifiedRecord r)

def journalReady (e : Env) (f : View) : Bool :=
  let stamps := e.observations.map Observation.stamp ++ e.determinations.map Determination.recorded
  decide (f.journal = e.evidenceJournal ∧ (stamps.map (fun x => (x.journal,x.sequence))).Nodup ∧
    (e.determinations.map Determination.identity).Nodup ∧ (e.observations.map Observation.identity).Nodup) &&
  stamps.all (fun s => decide (s.journal = e.evidenceJournal))

def aggregate (e : Env) (f : View) (k : Key)
    (qualifiedRecord : Determination → Option Bool) (submitted : List Edge) : Option Bool :=
  if journalReady e f && edgeClosure e f k qualifiedRecord submitted then
    let determinations := (currentRows e f k qualifiedRecord).map qualifiedRecord
    if determinations.isEmpty then none
    else if determinations.all (fun v => decide (v = some true)) then some true
    else if determinations.all (fun v => decide (v = some false)) then some false
    else none
  else none

def verificationKey (r : Determination) : Key := {r.key with sort := .verification}

def verifyPopulation (e : Env) (f : View) (k : Key) : Option Bool :=
  aggregate e f k (verifyRecord e) (actualEdges e f k)

def assessRecord (e : Env) (r : Determination) : Option Bool :=
  if decide (r.key.sort = .assessment) && authorised e r (.record r.key r.identity) then
    let k := verificationKey r
    if decide (verifyPopulation e r.before k = some true) &&
        (currentRows e r.before k (verifyRecord e)).any
          (fun v => decide (r.verification = some v.identity ∧ r.artifact = v.artifact))
    then some true
    else none
  else none

def assessmentPopulation (e : Env) (f : View) (k : Key) (submitted : List Edge) : Option Bool :=
  aggregate e f k (assessRecord e) submitted

theorem omissionBlocks (e : Env) (f : View) (k : Key)
    (q : Determination → Option Bool) (submitted : List Edge) (l : Edge)
    (hm : l ∈ actualEdges e f k) (hn : l ∉ submitted) :
    aggregate e f k q submitted = none := by
  have hc : sameRows (actualEdges e f k) submitted = false := by
    cases he : sameRows (actualEdges e f k) submitted
    · rfl
    · exact False.elim (hn (((sameRowsExact _ _).mp he l).mp hm))
  simp [aggregate,edgeClosure,hc]

theorem missingRecordAuthorityNeverVerifies (e : Env) (r : Determination)
    (h : linked e r (.record r.key r.identity) = []) :
    verifyRecord e r = none := by
  simp [verifyRecord,noCrossJournalInference e r _ h]

theorem missingRecordAuthorityNeverAssesses (e : Env) (r : Determination)
    (h : linked e r (.record r.key r.identity) = []) :
    assessRecord e r = none := by
  simp [assessRecord,noCrossJournalInference e r _ h]

theorem missingReplacementAuthorityInvalid (e : Env) (q : Determination → Option Bool)
    (l : Edge) (b : Nat) (hb : l.boundary = some b)
    (h : linked e l.source (.replace l.source.key l.source.identity l.target b) = []) :
    validEdge e q l = false := by
  have hn := noCrossJournalInference e l.source _ h
  cases he : resolvePrior e l.source l.target with
  | nil => simp [validEdge,hb,he]
  | cons a as =>
    cases as with
    | nil => simp [validEdge,hb,he,hn]
    | cons b bs => simp [validEdge,hb,he]

theorem noSelfOrForwardReplacement (e : Env) (r : Determination) (id : Nat)
    (h : r.recorded.sequence ≤ r.before.watermark → False) :
    ∀ x, x ∈ resolvePrior e r id → x.recorded.sequence < r.recorded.sequence := by
  intro x hx
  have hp := (List.mem_filter.mp hx).2
  have hr : relevant r.before r.key x = true := by
    rw [Bool.and_eq_true] at hp
    exact hp.1
  have hv : x.key = r.key ∧ visible r.before x.recorded := of_decide_eq_true hr
  exact Nat.lt_of_le_of_lt hv.2.2.1 (Nat.lt_of_not_ge h)

theorem noResurrectionFromExpiration (e : Env) (f : View) (k : Key)
    (q : Determination → Option Bool) (r : Determination)
    (h : suppressed e f k q r = true) : r ∉ currentRows e f k q := by
  simp [currentRows,h]

theorem unboundPayloadCannotAuthorize (e : Env) (r : Determination) (p : Purpose)
    (h : r ∉ e.determinations) : authorised e r p = false := by
  simp [authorised,localPrior,h]

#print axioms seedOKExact
#print axioms noCrossJournalInference
#print axioms mismatchedCrossJournalBlocks
#print axioms everyAuthorisationHasExactLink
#print axioms omissionBlocks
#print axioms missingRecordAuthorityNeverVerifies
#print axioms missingRecordAuthorityNeverAssesses
#print axioms missingReplacementAuthorityInvalid
#print axioms noSelfOrForwardReplacement
#print axioms noResurrectionFromExpiration
#print axioms unboundPayloadCannotAuthorize
end UIF.FreshDetermination

