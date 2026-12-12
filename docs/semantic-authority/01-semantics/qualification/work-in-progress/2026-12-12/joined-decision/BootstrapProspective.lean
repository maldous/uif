import BootstrapTrust

namespace UIF.BootstrapProspective
open UIF.BootstrapTrust

/- Prospective bootstrap continuations. No historical instances are assumed.
   The mathematical input is a fixed external seed and closed initial journal
   and policy populations, not an applicant's assertion of completeness. -/

def exampleFullSeed : Seed :=
  {exampleSeed with actions := initialActions}
def exampleFullGrant : Grant :=
  {exampleGrant with actions := initialActions}

theorem exampleFullRoot : seedRoot [exampleFullSeed] exampleContext exampleFullGrant := by
  refine ⟨exampleFullSeed,by simp,by decide,?_⟩
  exact ⟨by decide,fun _ h => h⟩

def stepRequest (a : Action) : Request := {exampleRequest with action := a}

def stepPolicy (a : Action) : PolicyRow :=
  {examplePolicy with request := stepRequest a}

def closedExamplePolicies : List PolicyRow := initialActions.map stepPolicy

theorem eachInitialExercise (a : Action) (ha : a ∈ initialActions) :
    exercise [exampleFullSeed] exampleContext exampleFullGrant (stepRequest a)
      closedExamplePolicies [stepPolicy a] := by
  refine ⟨exampleFullRoot, ?_, ?_, ha, ?_, ?_, ?_, ?_⟩
  · rfl
  · rfl
  · change exampleKey ∈ exampleContext.pin.population.subjects
    decide
  · change inWindow freshView.validAt exampleFullGrant.valid
    decide
  · change inWindow freshView.validAt exampleKey.segment
    decide
  · cases a
    any_goals decide
    all_goals simp [initialActions] at ha

def narrowed (external : List Seed) (c : Context) (g : Grant)
    (limit : Request → Prop) (q : Request) (known submitted : List PolicyRow) : Prop :=
  exercise external c g q known submitted ∧ limit q

theorem narrowDoesNotMint (external : List Seed) (c : Context) (g : Grant)
    (limit : Request → Prop) (q : Request) (known submitted : List PolicyRow)
    (h : narrowed external c g limit q known submitted) :
    q.actor = g.principal ∧ q.action ∈ g.actions ∧ q.action ≠ .issue := by
  obtain ⟨⟨hr,ha,_,hm,_,_,_,_⟩,_⟩ := h
  exact ⟨ha,hm,fun he => seedNoIssue external c g hr (he ▸ hm)⟩

structure Withdrawal where
  target : Nat
  stamp : Stamp
  effect : Nat
  deriving DecidableEq

-- Exact closed population of accepted withdrawal effects from the selected
-- journal/replay, not mutable current state and not the candidate's list.
def clearAt (closed : List Withdrawal) (g : Grant) (v : View) : Prop :=
  ¬ ∃ w, w ∈ closed ∧ w.target = g.identity ∧ visible v w.stamp ∧ w.effect ≤ v.validAt

def atGenesisExercise (external : List Seed) (c : Context) (g : Grant)
    (materialised : Stamp) (q : Request) (known submitted : List PolicyRow)
    (closedWithdrawals : List Withdrawal) : Prop :=
  visible q.view materialised ∧ clearAt closedWithdrawals g q.view ∧
  exercise external c g q known submitted

theorem priorWithdrawalBlocksGenesis (external : List Seed) (c : Context) (g : Grant)
    (materialised : Stamp) (q : Request) (known submitted : List PolicyRow)
    (closed : List Withdrawal) (w : Withdrawal)
    (hw : w ∈ closed) (hm : w.target = g.identity)
    (hv : visible q.view w.stamp) (ht : w.effect ≤ q.view.validAt) :
    ¬ atGenesisExercise external c g materialised q known submitted closed :=
  fun h => h.2.1 ⟨w,hw,hm,hv,ht⟩

def grantStamp : Stamp := ⟨20,0,0⟩

theorem freshClosedExercise (a : Action) (ha : a ∈ initialActions) :
    atGenesisExercise [exampleFullSeed] exampleContext exampleFullGrant grantStamp
      (stepRequest a) closedExamplePolicies [stepPolicy a] [] := by
  refine ⟨?_,by simp [clearAt],eachInitialExercise a ha⟩
  change visible freshView grantStamp
  decide

theorem exactVisibleObservation (trusted : List Observation) (v : View)
    (k : SubjectKey) (r : Observation) :
    r ∈ expectedRows trusted v k ↔ r ∈ trusted ∧ visible v r.stamp ∧ r.subject = k := by
  simp [expectedRows,eligible]

theorem anyHigherSequenceExcluded (trusted later : List Observation) (v : View)
    (k : SubjectKey) (h : ∀ r, r ∈ later → v.watermark < r.stamp.sequence) :
    expectedRows (trusted ++ later) v k = expectedRows trusted v k := by
  have none : expectedRows later v k = [] := by
    apply List.eq_nil_iff_forall_not_mem.mpr
    intro r hm
    have ht := (exactVisibleObservation later v k r).mp hm
    exact (Nat.not_le_of_gt (h r ht.1)) ht.2.1.2.1
  unfold expectedRows at none ⊢
  simp [List.filter_append,none]

theorem anyHigherSequenceCannotChangeOriginal (trusted later submitted : List Observation) (v : View)
    (k : SubjectKey) (h : ∀ r, r ∈ later → v.watermark < r.stamp.sequence) :
    supports (trusted ++ later) submitted v k = supports trusted submitted v k := by
  simp only [supports,anyHigherSequenceExcluded trusted later v k h]

theorem closedGenesisNoObservationIsZeroNotFalse :
    supports [] [] freshView exampleKey = .supported ⟨false,false⟩ ∧
      supports [] [] freshView exampleKey ≠ .classical false := by
  decide

theorem positiveArtifactDoesNotSupplyItsOwnRoster :
    supports [firstObserved] [] freshView exampleKey = .nonknown .unknown := by
  decide

-- A nontrivial prospective witness without any previous accepted baseline:
-- seed fixes the subject/criterion population and the five first actions;
-- the new exact observation and closed result are scoped to that same frame.
theorem initialPositiveOnSameFrame :
    selectedRoot [exampleFullSeed] [] exampleContext exampleFullGrant freshView ∧
    (∀ a, a ∈ initialActions →
      atGenesisExercise [exampleFullSeed] exampleContext exampleFullGrant grantStamp
        (stepRequest a) closedExamplePolicies [stepPolicy a] []) ∧
    (firstObserved ∈ expectedRows [firstObserved] freshView exampleKey) ∧
    UIF.LogicalWarrant.qualifiesValue (supports [firstObserved] [firstObserved] freshView exampleKey) =
      true := by
  refine ⟨Or.inl exampleFullRoot, freshClosedExercise, ?_, ?_⟩ <;> decide

def examplePrior : PriorSelection := ⟨19,examplePin,exampleGrant,1⟩
def evolutionContext : Context := ⟨.evolution,some 19,examplePin⟩

theorem evolutionDifferentBasis :
    selectedRoot [] [examplePrior] evolutionContext exampleGrant freshView ∧
      ¬ selectedRoot [exampleSeed] [] evolutionContext exampleGrant freshView := by
  refine ⟨Or.inr ⟨examplePrior,by simp,by decide⟩, ?_⟩
  rw [evolutionRequiresPrior _ _ _ _ _ rfl]
  simp [priorRoot]

#print axioms eachInitialExercise
#print axioms narrowDoesNotMint
#print axioms priorWithdrawalBlocksGenesis
#print axioms freshClosedExercise
#print axioms exactVisibleObservation
#print axioms anyHigherSequenceExcluded
#print axioms anyHigherSequenceCannotChangeOriginal
#print axioms closedGenesisNoObservationIsZeroNotFalse
#print axioms positiveArtifactDoesNotSupplyItsOwnRoster
#print axioms initialPositiveOnSameFrame
#print axioms evolutionDifferentBasis
end UIF.BootstrapProspective

