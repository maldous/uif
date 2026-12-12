import LogicalWarrant

/- RC4.2 proposed, commit 21fd6de9467c75175910588e26101cc3ee13f55c;
   catalogue blob 5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0.
   Authenticated exact identity and canonical manifest resolution are semantic
   premises, not booleans presentable by a candidate. This file checks a
   candidate-fixed, single-journal greenfield fragment, not live admission. -/
namespace UIF.BootstrapTrust

inductive Action where
  | assess | warrant | exclude | attest | admit | issue | revoke
  deriving DecidableEq

def initialActions : List Action :=
  [.assess, .warrant, .exclude, .attest, .admit]

structure Window where
  start : Nat
  finish : Nat
  deriving DecidableEq

def inWindow (t : Nat) (w : Window) : Prop := w.start ≤ t ∧ t < w.finish
instance (t : Nat) (w : Window) : Decidable (inWindow t w) := by
  unfold inWindow
  infer_instance

structure SubjectKey where
  normative : Nat
  subject : Nat
  partition : Nat
  candidate : Nat
  context : Nat
  segment : Window
  deriving DecidableEq

structure Selection where
  identity : Nat
  candidate : Nat
  catalogue : String
  packagePins : List Nat
  -- Extensional members after a qualified canonical encoding, not digest equality.
  payloads : List (Nat × Nat)
  deriving DecidableEq

structure Population where
  identity : Nat
  profile : Nat
  selector : Nat
  subjects : List SubjectKey
  requiredSpecs : List (SubjectKey × List Nat)
  controls : List Nat
  deriving DecidableEq

structure Frozen where
  author : Nat
  namespaceId : Nat
  scope : Nat
  interpretation : Nat
  trustAnchor : Nat
  selection : Selection
  population : Population
  deriving DecidableEq

structure Grant where
  identity : Nat
  principal : Nat
  scope : Nat
  actions : List Action
  valid : Window
  delegable : Bool
  issuanceAuthority : Option Nat
  deriving DecidableEq

structure Seed where
  pin : Frozen
  grantId : Nat
  actions : List Action
  valid : Window
  deriving DecidableEq

structure PriorSelection where
  admittedBaseline : Nat
  selected : Frozen
  authorisedGrant : Grant
  decidedSequence : Nat
  deriving DecidableEq

inductive Mode where
  | bootstrap | evolution
  deriving DecidableEq

structure Context where
  mode : Mode
  prior : Option Nat
  pin : Frozen
  deriving DecidableEq

structure Stamp where
  journal : Nat
  sequence : Nat
  recordedAt : Nat
  deriving DecidableEq

structure View where
  journal : Nat
  watermark : Nat
  knownAt : Nat
  validAt : Nat
  deriving DecidableEq

def visible (v : View) (s : Stamp) : Prop :=
  s.journal = v.journal ∧ s.sequence ≤ v.watermark ∧ s.recordedAt ≤ v.knownAt
instance (v : View) (s : Stamp) : Decidable (visible v s) := by
  unfold visible
  infer_instance

-- Trust inputs are separate parameters, never taken from a submission.
def seedMatches (s : Seed) (c : Context) (g : Grant) : Prop :=
  c.mode = .bootstrap ∧ c.prior = none ∧ s.pin = c.pin ∧
  s.grantId = g.identity ∧ g.principal = s.pin.author ∧ g.scope = s.pin.scope ∧
  g.actions = s.actions ∧ g.valid = s.valid ∧ s.valid.start < s.valid.finish ∧
  g.delegable = false ∧ g.issuanceAuthority = none
instance (s : Seed) (c : Context) (g : Grant) : Decidable (seedMatches s c g) := by
  unfold seedMatches
  infer_instance

def validSeedActions (s : Seed) : Prop :=
  s.actions ≠ [] ∧ ∀ a, a ∈ s.actions → a ∈ initialActions

def priorMatches (a : PriorSelection) (c : Context) (g : Grant) (v : View) : Prop :=
  c.mode = .evolution ∧ c.prior = some a.admittedBaseline ∧
  a.admittedBaseline ≠ c.pin.selection.candidate ∧
  a.selected = c.pin ∧ a.authorisedGrant = g ∧ a.decidedSequence ≤ v.watermark
instance (a : PriorSelection) (c : Context) (g : Grant) (v : View) :
    Decidable (priorMatches a c g v) := by
  unfold priorMatches
  infer_instance

def seedRoot (external : List Seed) (c : Context) (g : Grant) : Prop :=
  ∃ s, s ∈ external ∧ seedMatches s c g ∧ validSeedActions s

def priorRoot (admitted : List PriorSelection) (c : Context) (g : Grant) (v : View) : Prop :=
  ∃ a, a ∈ admitted ∧ priorMatches a c g v

def selectedRoot (external : List Seed) (admitted : List PriorSelection)
    (c : Context) (g : Grant) (v : View) : Prop :=
  seedRoot external c g ∨ priorRoot admitted c g v

theorem seedNoEvolution (external : List Seed) (c : Context) (g : Grant)
    (h : c.mode = .evolution) : ¬ seedRoot external c g := by
  rintro ⟨_,_,hm,_⟩
  have he := hm.1.symm.trans h
  cases he

theorem seedNoPrior (external : List Seed) (c : Context) (g : Grant)
    (h : seedRoot external c g) : c.prior = none := by
  obtain ⟨_,_,hm,_⟩ := h
  exact hm.2.1

theorem noPriorPrerequisite (external : List Seed) (admitted : List PriorSelection)
    (c : Context) (g : Grant) (v : View) (h : c.mode = .bootstrap) :
    selectedRoot external admitted c g v ↔ seedRoot external c g := by
  constructor
  · rintro (hs | ⟨a,_,ha⟩)
    · exact hs
    · have he := h.symm.trans ha.1
      cases he
  · exact Or.inl

theorem selectionRequiresExternal (c : Context) (g : Grant) (v : View) :
    ¬ selectedRoot [] [] c g v := by
  simp [selectedRoot,seedRoot,priorRoot]

theorem evolutionRequiresPrior (external : List Seed) (admitted : List PriorSelection)
    (c : Context) (g : Grant) (v : View) (h : c.mode = .evolution) :
    selectedRoot external admitted c g v ↔ priorRoot admitted c g v := by
  constructor
  · rintro (hs | ha)
    · exact False.elim (seedNoEvolution external c g h hs)
    · exact ha
  · exact Or.inr

theorem seedNoDelegation (external : List Seed) (c : Context) (g : Grant)
    (h : seedRoot external c g) : g.delegable = false ∧ g.issuanceAuthority = none := by
  obtain ⟨_,_,hm,_⟩ := h
  exact ⟨hm.2.2.2.2.2.2.2.2.2.1,hm.2.2.2.2.2.2.2.2.2.2⟩

theorem seedPinsExact (external : List Seed) (c : Context) (g : Grant)
    (h : seedRoot external c g) : ∃ s, s ∈ external ∧ s.pin = c.pin := by
  obtain ⟨s,hs,hm,_⟩ := h
  exact ⟨s,hs,hm.2.2.1⟩

theorem seedNoIssue (external : List Seed) (c : Context) (g : Grant)
    (h : seedRoot external c g) : Action.issue ∉ g.actions := by
  obtain ⟨s,_,hm,ha⟩ := h
  intro hi
  have he : g.actions = s.actions := hm.2.2.2.2.2.2.1
  rw [he] at hi
  have hn := ha.2 .issue hi
  simp [initialActions] at hn

inductive Truth where | yes | no | unknown
  deriving DecidableEq

inductive Effect where | permit | deny
  deriving DecidableEq

structure Request where
  actor : Nat
  action : Action
  scope : Nat
  subject : SubjectKey
  view : View
  deriving DecidableEq

structure PolicyRow where
  identity : Nat
  request : Request
  applicability : Truth
  effect : Effect
  deriving DecidableEq

def selectedPolicies (known : List PolicyRow) (q : Request) : List PolicyRow :=
  known.filter (fun p => decide (p.request = q))

-- Scoped C47 one conservative core. Applicability is independently interpreted.
def permit (known submitted : List PolicyRow) (q : Request) : Prop :=
  submitted = selectedPolicies known q ∧
  ¬ (submitted.any (fun p => p.applicability == .unknown ||
      (p.applicability == .yes && p.effect == .deny))) = true ∧
  (submitted.any (fun p => p.applicability == .yes && p.effect == .permit)) = true
instance (known submitted : List PolicyRow) (q : Request) : Decidable (permit known submitted q) := by
  unfold permit
  infer_instance

def exercise (external : List Seed) (c : Context) (g : Grant)
    (q : Request) (known submitted : List PolicyRow) : Prop :=
  seedRoot external c g ∧ q.actor = g.principal ∧ q.scope = g.scope ∧
  q.action ∈ g.actions ∧ q.subject ∈ c.pin.population.subjects ∧
  inWindow q.view.validAt g.valid ∧ inWindow q.view.validAt q.subject.segment ∧
  permit known submitted q

theorem noSeedNoExercise (c : Context) (g : Grant) (q : Request)
    (known submitted : List PolicyRow) : ¬ exercise [] c g q known submitted := by
  simp [exercise,seedRoot]

theorem noPolicyNoExercise (external : List Seed) (c : Context) (g : Grant) (q : Request)
    (submitted : List PolicyRow) : ¬ exercise external c g q [] submitted := by
  rintro ⟨_,_,_,_,_,_,_,he,hb,hp⟩
  simp [selectedPolicies] at he
  simp [he] at hp

-- Resolved stage roles; payload identity is not authority qualification.
inductive Stage where
  | trust | rawPayload | rawObservation | selection | population | seed | grant
  | evidenceVerification | assessment | warrant | coverage | acceptance
  deriving DecidableEq

def rank : Stage → Nat
  | .trust | .rawPayload | .rawObservation => 0
  | .selection | .population => 1
  | .seed => 2
  | .grant => 3
  | .evidenceVerification => 4
  | .assessment | .warrant => 5
  | .coverage => 6
  | .acceptance => 7

-- The relevant C02/C13/C46 direct derivational edges, not arbitrary references.
inductive Needs : Stage → Stage → Prop where
  | selectedPayload : Needs .selection .rawPayload
  | populationPayload : Needs .population .rawPayload
  | seedTrust : Needs .seed .trust
  | seedSelection : Needs .seed .selection
  | seedPopulation : Needs .seed .population
  | grantSeed : Needs .grant .seed
  | grantPayload : Needs .grant .rawPayload
  | verificationObservation : Needs .evidenceVerification .rawObservation
  | verificationAuthority : Needs .evidenceVerification .grant
  | assessmentVerification : Needs .assessment .evidenceVerification
  | assessmentAuthority : Needs .assessment .grant
  | warrantVerification : Needs .warrant .evidenceVerification
  | warrantAuthority : Needs .warrant .grant
  | coverageAssessment : Needs .coverage .assessment
  | coverageWarrant : Needs .coverage .warrant
  | coveragePopulation : Needs .coverage .population
  | acceptanceCoverage : Needs .acceptance .coverage
  | acceptanceGrant : Needs .acceptance .grant
  | acceptanceSeed : Needs .acceptance .seed

inductive Depends : Stage → Stage → Prop where
  | direct : Needs a b → Depends a b
  | trans : Needs a b → Depends b c → Depends a c

theorem bootstrapNeedsDecreases {a b : Stage} (h : Needs a b) : rank b < rank a := by
  cases h <;> decide

theorem bootstrapDependsDecreases {a b : Stage} (h : Depends a b) : rank b < rank a := by
  induction h with
  | direct h => exact bootstrapNeedsDecreases h
  | trans h _ ih => exact Nat.lt_trans ih (bootstrapNeedsDecreases h)

theorem noBootstrapCycle (a : Stage) : ¬ Depends a a :=
  fun h => Nat.lt_irrefl _ (bootstrapDependsDecreases h)

theorem noSelfAuthority : ¬ Depends .grant .acceptance := by
  intro h
  have hn := bootstrapDependsDecreases h
  simp [rank] at hn

theorem noSelectionThroughAuthority : ¬ Depends .selection .grant := by
  intro h
  have hn := bootstrapDependsDecreases h
  simp [rank] at hn

-- Greenfield SEM-005 fixture. Numbers denote abstract exact semantic identities.
-- The operative candidate is fixed; the witness is not a live assessment or grant.
def candidateBlob : String := "5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0"
def exampleKey : SubjectKey := ⟨5,11,3,21,13,⟨0,8⟩⟩
def exampleSelection : Selection := ⟨30,21,candidateBlob,[31],[(42,43)]⟩
def examplePopulation : Population := ⟨32,25,50,[exampleKey],[(exampleKey,[7])],[]⟩
def examplePin : Frozen := ⟨8,9,3,33,34,exampleSelection,examplePopulation⟩
def exampleSeed : Seed := ⟨examplePin,35,[.assess,.warrant,.attest,.admit],⟨0,6⟩⟩
def exampleGrant : Grant := ⟨35,8,3,[.assess,.warrant,.attest,.admit],⟨0,6⟩,false,none⟩
def exampleContext : Context := ⟨.bootstrap,none,examplePin⟩
def freshView : View := ⟨20,2,1,1⟩
def exampleRequest : Request := ⟨8,.assess,3,exampleKey,freshView⟩
def examplePolicy : PolicyRow := ⟨40,exampleRequest,.yes,.permit⟩

theorem exactExampleRoot : seedRoot [exampleSeed] exampleContext exampleGrant := by
  refine ⟨exampleSeed, by simp, by decide, ?_⟩
  refine ⟨by decide, ?_⟩
  intro a h
  simp [exampleSeed] at h
  rcases h with h | h | h | h <;> subst a <;> decide

theorem exactExampleExercise :
    exercise [exampleSeed] exampleContext exampleGrant exampleRequest
      [examplePolicy] [examplePolicy] := by
  refine ⟨exactExampleRoot, ?_, ?_, ?_, ?_, ?_, ?_, ?_⟩ <;> decide

structure Observation where
  identity : Nat
  subject : SubjectKey
  stamp : Stamp
  polarity : UIF.LogicalWarrant.Polarity
  deriving DecidableEq

def eligible (v : View) (k : SubjectKey) (r : Observation) : Prop :=
  visible v r.stamp ∧ r.subject = k
instance (v : View) (k : SubjectKey) (r : Observation) : Decidable (eligible v k r) := by
  unfold eligible
  infer_instance

def expectedRows (trusted : List Observation) (v : View) (k : SubjectKey) : List Observation :=
  trusted.filter (fun r => decide (eligible v k r))

def supports (trusted submitted : List Observation) (v : View) (k : SubjectKey) :
    UIF.LogicalWarrant.Value :=
  UIF.LogicalWarrant.supports (decide (submitted = expectedRows trusted v k))
    (submitted.map Observation.polarity)

theorem supportsQualificationIff (trusted submitted : List Observation) (v : View) (k : SubjectKey) :
    UIF.LogicalWarrant.qualifiesValue (supports trusted submitted v k) = true ↔
      submitted = expectedRows trusted v k ∧
      UIF.LogicalWarrant.Polarity.positive ∈ submitted.map Observation.polarity ∧
      UIF.LogicalWarrant.Polarity.negative ∉ submitted.map Observation.polarity := by
  rw [supports, UIF.LogicalWarrant.qualifyExactly]
  simp

def firstObserved : Observation := ⟨41,exampleKey,⟨20,1,1⟩,.positive⟩
def laterObserved : Observation := ⟨42,exampleKey,⟨20,3,1⟩,.negative⟩

theorem freshQualifiedWithoutAnyPrior :
    selectedRoot [exampleSeed] [] exampleContext exampleGrant freshView ∧
    exercise [exampleSeed] exampleContext exampleGrant exampleRequest [examplePolicy] [examplePolicy] ∧
    UIF.LogicalWarrant.qualifiesValue (supports [firstObserved] [firstObserved] freshView exampleKey) =
      true := by
  refine ⟨Or.inl exactExampleRoot,exactExampleExercise,?_⟩
  decide

theorem futureEqualTimeCannotChangeOriginal :
    supports [firstObserved,laterObserved] [firstObserved] freshView exampleKey =
      supports [firstObserved] [firstObserved] freshView exampleKey := by
  decide

theorem observedNegativeCannotBeOmitted :
    UIF.LogicalWarrant.qualifiesValue
      (supports [firstObserved,laterObserved] [firstObserved] ⟨20,3,1,1⟩ exampleKey) = false := by
  decide

theorem observedConflictCannotQualify :
    UIF.LogicalWarrant.qualifiesValue
      (supports [firstObserved,laterObserved] [firstObserved,laterObserved] ⟨20,3,1,1⟩ exampleKey) = false := by
  decide

#print axioms seedNoEvolution
#print axioms seedNoPrior
#print axioms noPriorPrerequisite
#print axioms selectionRequiresExternal
#print axioms evolutionRequiresPrior
#print axioms seedNoDelegation
#print axioms seedPinsExact
#print axioms seedNoIssue
#print axioms noSeedNoExercise
#print axioms noPolicyNoExercise
#print axioms noBootstrapCycle
#print axioms noSelfAuthority
#print axioms noSelectionThroughAuthority
#print axioms supportsQualificationIff
#print axioms freshQualifiedWithoutAnyPrior
#print axioms futureEqualTimeCannotChangeOriginal
#print axioms observedNegativeCannotBeOmitted
#print axioms observedConflictCannotQualify
end UIF.BootstrapTrust

