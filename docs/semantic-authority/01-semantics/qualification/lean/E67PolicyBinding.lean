import E67PolicyPopulation

/- Scoped mathematical composition of C47 policy population with the
   C38 prior-state revocation denotation. Request identities are abstract
   exact identifiers; the context projection and authentication of source
   records remain independent obligations. This is not a runtime system. -/
namespace UIF.E67PolicyBinding
open UIF.E67PolicyPopulation
open UIF.E67RevocationFold (Env Event eligible)
open UIF.E67TemporalLineage (View prior priorIrreflexive)

structure Inputs where
  policies : List PolicyRow
  rules : List RuleRow
  context : Event → Nat
  submittedPolicies : Event → List PolicyRow
  submittedRules : Event → PolicyRow → List RuleRow

def decisionView (e : Event) : View :=
  ⟨e.record.stamp.journal,e.record.stamp.sequence,
    e.record.stamp.recordedAt,e.decisionAt⟩

def requestKey (env : Env) (input : Inputs) (e : Event) : RequestKey :=
  ⟨env.revokeAction,e.record.target,e.record.actor,input.context e⟩

def priorPolicies (input : Inputs) (e : Event) : List PolicyRow :=
  input.policies.filter (fun p => decide (prior e.record.stamp p.stamp))

def priorRules (input : Inputs) (e : Event) : List RuleRow :=
  input.rules.filter (fun r => decide (prior e.record.stamp r.stamp))

noncomputable def populationComplete (env : Env) (input : Inputs) (e : Event) : Prop :=
  complete (decisionView e) (requestKey env input e)
    (priorPolicies input e) (priorRules input e)
    (input.submittedPolicies e) (input.submittedRules e)

noncomputable def checkedFor (env : Env) (input : Inputs) (e : Event) :
    UIF.E67Policy.Decision :=
  checkedDecision (decisionView e) (requestKey env input e)
    (priorPolicies input e) (priorRules input e)
    (input.submittedPolicies e) (input.submittedRules e)

noncomputable def bindPolicies (env : Env) (input : Inputs) : Env := by
  classical
  exact { env with
    policiesComplete := fun e => decide (populationComplete env input e)
    policies := fun e => decisions (decisionView e) (requestKey env input e)
      (priorPolicies input e) (priorRules input e) }

theorem priorPolicyMembership (input : Inputs) (e : Event) (p : PolicyRow) :
    p ∈ priorPolicies input e ↔
      p ∈ input.policies ∧ prior e.record.stamp p.stamp := by
  simp [priorPolicies]

theorem priorRuleMembership (input : Inputs) (e : Event) (r : RuleRow) :
    r ∈ priorRules input e ↔
      r ∈ input.rules ∧ prior e.record.stamp r.stamp := by
  simp [priorRules]

theorem sameStampPolicyExcluded (input : Inputs) (e : Event) (p : PolicyRow)
    (h : p.stamp = e.record.stamp) : p ∉ priorPolicies input e := by
  intro hm
  have hp := ((priorPolicyMembership input e p).mp hm).2
  rw [h] at hp
  exact priorIrreflexive e.record.stamp hp

theorem coreEqualsChecked (env : Env) (input : Inputs) (e : Event) :
    UIF.E67Policy.core ((bindPolicies env input).policiesComplete e)
      ((bindPolicies env input).policies e) = checkedFor env input e := by
  classical
  by_cases hc : populationComplete env input e
  · have hc' := hc
    unfold populationComplete at hc'
    simp [bindPolicies,UIF.E67Policy.core,checkedFor,checkedDecision,hc,hc']
  · have hc' := hc
    unfold populationComplete at hc'
    simp [bindPolicies,UIF.E67Policy.core,checkedFor,checkedDecision,hc,hc']

theorem eligibleRequiresComplete (env : Env) (input : Inputs)
    (accepted : List Event) (e : Event)
    (h : eligible (bindPolicies env input) accepted e) :
    populationComplete env input e := by
  obtain ⟨_,_,_,_,_,_,_,_,_,_,hp,_,_⟩ := h
  rw [coreEqualsChecked] at hp
  exact permitRequiresComplete _ _ _ _ _ _ hp

theorem incompleteBlocks (env : Env) (input : Inputs) (accepted : List Event)
    (e : Event) (h : ¬ populationComplete env input e) :
    ¬ eligible (bindPolicies env input) accepted e :=
  fun he => h (eligibleRequiresComplete env input accepted e he)

#print axioms priorPolicyMembership
#print axioms priorRuleMembership
#print axioms sameStampPolicyExcluded
#print axioms coreEqualsChecked
#print axioms eligibleRequiresComplete
#print axioms incompleteBlocks
end UIF.E67PolicyBinding
