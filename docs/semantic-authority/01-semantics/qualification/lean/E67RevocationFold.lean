import E67TemporalLineage

/- Scoped C38 prior-state revocation denotation. No supplied revocation
   qualification oracle: acceptance is derived by a finite prefix fold.
   The authority roots, typed conditions, revoke action, scope mapping,
   and policy evaluation remain independently qualified inputs.
   This proposed single-journal interpretation requires a closed,
   strictly ordered immutable event population. No runtime access
   control or operational implementation is asserted. -/
namespace UIF.E67RevocationFold
open UIF.E67TemporalLineage

structure Event where
  record : Revocation
  decisionAt : Int
  deriving DecidableEq

structure Env where
  roots : List Root
  grants : List Grant
  delegations : List Delegation
  revokeAction : Nat
  targetScope : Grant → Nat
  condition : Event → Nat → Prop
  policiesComplete : Event → Bool
  policies : Event → List UIF.E67Policy.Decision

def priorEffect (accepted : List Event) (event : Event) (g : Grant) : Prop :=
  ∃ r, r ∈ accepted ∧ prior event.record.stamp r.record.stamp ∧
    r.record.target = g.identity ∧ r.record.effectiveAt ≤ event.decisionAt

def preUsable (env : Env) (accepted : List Event) (event : Event) (g : Grant) : Prop :=
  g ∈ env.grants ∧ prior event.record.stamp g.stamp ∧
    contains g.valid event.decisionAt ∧ g.issued = true ∧
    (∀ c, c ∈ g.conditions → env.condition event c) ∧
    ¬ priorEffect accepted event g

def eligible (env : Env) (accepted : List Event) (event : Event) : Prop :=
  ∃ target grant path,
    target ∈ env.grants ∧ prior event.record.stamp target.stamp ∧
    target.identity = event.record.target ∧ grant.identity = event.record.authority ∧
    grant.principal = event.record.actor ∧ env.revokeAction ∈ grant.actions ∧
    env.targetScope target ∈ grant.scope ∧
    UIF.E67Policy.core (env.policiesComplete event) (env.policies event) = .permit ∧
    Lineage env.roots env.delegations grant path ∧
    (∀ g, g ∈ path → preUsable env accepted event g)

noncomputable def step (env : Env) (accepted : List Event) (event : Event) : List Event := by
  classical
  exact if eligible env accepted event then accepted ++ [event] else accepted

noncomputable def replay (env : Env) (accepted rows : List Event) : List Event :=
  rows.foldl (step env) accepted

def ordered (rows : List Event) : Prop :=
  rows.Pairwise (fun a b => prior b.record.stamp a.record.stamp)

noncomputable def visibleRows (v : View) (rows : List Event) : List Event := by
  classical
  exact rows.filter (fun r => decide (visible v r.record.stamp))

noncomputable def acceptedAt (env : Env) (v : View) (rows : List Event) : List Event :=
  replay env [] (visibleRows v rows)

def effective (env : Env) (v : View) (rows : List Event) (g : Grant) : Prop :=
  ∃ r, r ∈ acceptedAt env v rows ∧ r.record.target = g.identity ∧
    r.record.effectiveAt ≤ v.validAt

theorem stepAccept (env : Env) (accepted : List Event) (e : Event)
    (h : eligible env accepted e) :
    step env accepted e = accepted ++ [e] := by
  classical
  simp [step,h]

theorem stepReject (env : Env) (accepted : List Event) (e : Event)
    (h : ¬ eligible env accepted e) :
    step env accepted e = accepted := by
  classical
  simp [step,h]

theorem stepMembership (env : Env) (accepted : List Event) (e x : Event) :
    x ∈ step env accepted e ↔ x ∈ accepted ∨ (x = e ∧ eligible env accepted e) := by
  classical
  by_cases h : eligible env accepted e
  · simp [step,h]
  · simp [step,h]

theorem stepPreserves (env : Env) (accepted : List Event) (e x : Event)
    (h : x ∈ accepted) : x ∈ step env accepted e :=
  (stepMembership env accepted e x).mpr (Or.inl h)

theorem stepNoFabrication (env : Env) (accepted : List Event) (e x : Event)
    (h : x ∈ step env accepted e) : x ∈ accepted ∨ x = e := by
  rcases (stepMembership env accepted e x).mp h with h | h
  · exact Or.inl h
  · exact Or.inr h.1

theorem replayAppend (env : Env) (accepted a b : List Event) :
    replay env accepted (a ++ b) = replay env (replay env accepted a) b := by
  simp [replay,List.foldl_append]

theorem replayNoFabrication (env : Env) (rows accepted : List Event) (x : Event)
    (h : x ∈ replay env accepted rows) : x ∈ accepted ∨ x ∈ rows := by
  induction rows generalizing accepted with
  | nil => exact Or.inl h
  | cons a rows ih =>
    change x ∈ replay env (step env accepted a) rows at h
    rcases ih (step env accepted a) h with hp | ht
    · rcases stepNoFabrication env accepted a x hp with hx | he
      · exact Or.inl hx
      · exact Or.inr (List.mem_cons.mpr (Or.inl he))
    · exact Or.inr (List.mem_cons.mpr (Or.inr ht))

theorem replayPreserves (env : Env) (rows accepted : List Event) (x : Event)
    (h : x ∈ accepted) : x ∈ replay env accepted rows := by
  induction rows generalizing accepted with
  | nil => exact h
  | cons a rows ih =>
    change x ∈ replay env (step env accepted a) rows
    exact ih (step env accepted a) (stepPreserves env accepted a x h)

theorem noPriorSelfEffect (_accepted : List Event) (e : Event) :
    ¬ prior e.record.stamp e.record.stamp :=
  priorIrreflexive e.record.stamp

theorem priorEffectOwnAppendIff (accepted : List Event) (e : Event) (g : Grant) :
    priorEffect (accepted ++ [e]) e g ↔ priorEffect accepted e g := by
  constructor
  · intro h
    obtain ⟨r,hm,hp,ht,he⟩ := h
    rcases List.mem_append.mp hm with ha | hs
    · exact ⟨r,ha,hp,ht,he⟩
    · have hr := List.mem_singleton.mp hs
      subst r
      exact False.elim (priorIrreflexive e.record.stamp hp)
  · intro h
    obtain ⟨r,hm,hp,ht,he⟩ := h
    exact ⟨r,List.mem_append.mpr (Or.inl hm),hp,ht,he⟩

theorem noPolicyBlocks (env : Env) (accepted : List Event) (e : Event)
    (h : UIF.E67Policy.core (env.policiesComplete e) (env.policies e) ≠ .permit) :
    ¬ eligible env accepted e := by
  intro he
  obtain ⟨_,_,_,_,_,_,_,_,_,_,hp,_,_⟩ := he
  exact h hp

theorem wrongActorBlocks (env : Env) (accepted : List Event) (e : Event)
    (h : ∀ g : Grant, g.identity = e.record.authority → g.principal ≠ e.record.actor) :
    ¬ eligible env accepted e := by
  intro he
  obtain ⟨_,g,_,_,_,_,hi,ha,_,_,_,_,_⟩ := he
  exact h g hi ha

theorem beforeBoundaryNotEffective (env : Env) (v : View) (rows : List Event) (g : Grant)
    (h : ∀ r, r ∈ acceptedAt env v rows → r.record.target = g.identity →
      v.validAt < r.record.effectiveAt) : ¬ effective env v rows g := by
  intro he
  obtain ⟨r,hm,ht,hb⟩ := he
  exact Int.not_lt_of_ge hb (h r hm ht)

-- Exact equality to the independently selected ordered event list,
-- not a candidate supplied completeness flag. Authenticity of the
-- independent source and catalogue projection are separate obligations.
def closedPopulation (env : Env) (expected rows : List Event) : Prop :=
  expected = rows ∧ ordered rows ∧
    (env.grants.map Grant.identity).Nodup

noncomputable def checkedAcceptedAt (env : Env) (v : View)
    (expected rows : List Event) : Option (List Event) := by
  classical
  exact if closedPopulation env expected rows then some (acceptedAt env v rows)
    else none

theorem checkedRequiresClosure (env : Env) (v : View) (expected rows out : List Event)
    (h : checkedAcceptedAt env v expected rows = some out) :
    closedPopulation env expected rows := by
  classical
  by_cases hc : closedPopulation env expected rows
  · exact hc
  · simp [checkedAcceptedAt,hc] at h

theorem omissionOrReorderBlocks (env : Env) (v : View) (expected rows : List Event)
    (h : expected ≠ rows) : checkedAcceptedAt env v expected rows = none := by
  classical
  have hn : ¬ closedPopulation env expected rows := fun hc => h hc.1
  simp [checkedAcceptedAt,hn]

theorem unorderedBlocks (env : Env) (v : View) (expected rows : List Event)
    (h : ¬ ordered rows) : checkedAcceptedAt env v expected rows = none := by
  classical
  have hn : ¬ closedPopulation env expected rows := fun hc => h hc.2.1
  simp [checkedAcceptedAt,hn]

theorem preUsableOwnAppendIff (env : Env) (accepted : List Event) (e : Event) (g : Grant) :
    preUsable env (accepted ++ [e]) e g ↔ preUsable env accepted e g := by
  simp only [preUsable,priorEffectOwnAppendIff]

theorem eligibleOwnAppendIff (env : Env) (accepted : List Event) (e : Event) :
    eligible env (accepted ++ [e]) e ↔ eligible env accepted e := by
  simp only [eligible,preUsableOwnAppendIff]

#print axioms checkedRequiresClosure
#print axioms omissionOrReorderBlocks
#print axioms unorderedBlocks
#print axioms preUsableOwnAppendIff
#print axioms eligibleOwnAppendIff
#print axioms stepAccept
#print axioms stepReject
#print axioms stepMembership
#print axioms stepPreserves
#print axioms stepNoFabrication
#print axioms replayAppend
#print axioms replayNoFabrication
#print axioms replayPreserves
#print axioms noPriorSelfEffect
#print axioms priorEffectOwnAppendIff
#print axioms noPolicyBlocks
#print axioms wrongActorBlocks
#print axioms beforeBoundaryNotEffective
end UIF.E67RevocationFold
