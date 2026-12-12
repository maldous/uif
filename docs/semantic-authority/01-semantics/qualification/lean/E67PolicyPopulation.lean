import E67RevocationFold

/- C47 scoped exact policy-population denotation. Selector rows carry an
   independently established request-key projection; these are not
   assertions that Policy itself has these catalogue fields. Expression
   evaluation and authentication of the independent source remain open.
   Selection precedes applicability: unknown clauses/policies never vanish.
   The submitted population must preserve the canonical independent order. -/
namespace UIF.E67PolicyPopulation
open UIF.E67Policy
open UIF.E67TemporalLineage (Stamp View visible)

structure RequestKey where
  action : Nat
  subject : Nat
  principal : Nat
  context : Nat
  deriving DecidableEq

structure PolicyRow where
  identity : Nat
  key : RequestKey
  stamp : Stamp
  applicability : Truth
  combining : Combiner
  deriving DecidableEq

structure RuleRow where
  identity : Nat
  owner : Nat
  stamp : Stamp
  clause : Clause
  deriving DecidableEq

def selectedPolicy (v : View) (key : RequestKey) (p : PolicyRow) : Prop :=
  p.key = key ∧ visible v p.stamp

def selectedRule (v : View) (p : PolicyRow) (r : RuleRow) : Prop :=
  r.owner = p.identity ∧ visible v r.stamp

noncomputable def policyRows (v : View) (key : RequestKey) (ps : List PolicyRow) : List PolicyRow := by
  classical
  exact ps.filter (fun p => decide (selectedPolicy v key p))

noncomputable def ruleRows (v : View) (p : PolicyRow) (rs : List RuleRow) : List RuleRow := by
  classical
  exact rs.filter (fun r => decide (selectedRule v p r))

noncomputable def policyResult (v : View) (rs : List RuleRow) (p : PolicyRow) : Decision :=
  match p.applicability with
  | .no => .notApplicable
  | .unresolved => .indeterminate
  | .yes => evaluate p.combining ((ruleRows v p rs).map RuleRow.clause)

noncomputable def decisions (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow) : List Decision :=
  (policyRows v key ps).map (policyResult v rs)

noncomputable def complete (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow)
    (submittedP : List PolicyRow) (submittedR : PolicyRow → List RuleRow) : Prop :=
  (ps.map PolicyRow.identity).Nodup ∧ (rs.map RuleRow.identity).Nodup ∧
    submittedP = policyRows v key ps ∧
    (∀ p, p ∈ submittedP → submittedR p = ruleRows v p rs)

noncomputable def checkedDecision (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow)
    (submittedP : List PolicyRow) (submittedR : PolicyRow → List RuleRow) : Decision := by
  classical
  exact if complete v key ps rs submittedP submittedR
    then combine (decisions v key ps rs) else .indeterminate

theorem policyMembership (v : View) (key : RequestKey) (ps : List PolicyRow) (p : PolicyRow) :
    p ∈ policyRows v key ps ↔ p ∈ ps ∧ selectedPolicy v key p := by
  classical
  simp [policyRows]

theorem ruleMembership (v : View) (p : PolicyRow) (rs : List RuleRow) (r : RuleRow) :
    r ∈ ruleRows v p rs ↔ r ∈ rs ∧ selectedRule v p r := by
  classical
  simp [ruleRows]

theorem permitRequiresComplete (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow)
    (submittedP : List PolicyRow) (submittedR : PolicyRow → List RuleRow)
    (h : checkedDecision v key ps rs submittedP submittedR = .permit) :
    complete v key ps rs submittedP submittedR := by
  classical
  by_cases hc : complete v key ps rs submittedP submittedR
  · exact hc
  · simp [checkedDecision,hc] at h

theorem omittedPolicyBlocks (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow)
    (submittedP : List PolicyRow) (submittedR : PolicyRow → List RuleRow)
    (p : PolicyRow) (hp : p ∈ ps) (hs : selectedPolicy v key p)
    (hm : p ∉ submittedP) :
    checkedDecision v key ps rs submittedP submittedR ≠ .permit := by
  intro h
  have hc := permitRequiresComplete v key ps rs submittedP submittedR h
  apply hm
  rw [hc.2.2.1]
  exact (policyMembership v key ps p).mpr ⟨hp,hs⟩

theorem omittedRuleBlocks (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow)
    (submittedP : List PolicyRow) (submittedR : PolicyRow → List RuleRow)
    (p : PolicyRow) (r : RuleRow) (hp : p ∈ submittedP)
    (hr : r ∈ rs) (hs : selectedRule v p r) (hm : r ∉ submittedR p) :
    checkedDecision v key ps rs submittedP submittedR ≠ .permit := by
  intro h
  have hc := permitRequiresComplete v key ps rs submittedP submittedR h
  apply hm
  rw [hc.2.2.2 p hp]
  exact (ruleMembership v p rs r).mpr ⟨hr,hs⟩

theorem unknownPolicyIncluded (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow) (p : PolicyRow)
    (hp : p ∈ ps) (hs : selectedPolicy v key p) (hu : p.applicability = .unresolved) :
    Decision.indeterminate ∈ decisions v key ps rs := by
  apply List.mem_map.mpr
  exact ⟨p,(policyMembership v key ps p).mpr ⟨hp,hs⟩,by simp [policyResult,hu]⟩

theorem exactDecision (v : View) (key : RequestKey)
    (ps : List PolicyRow) (rs : List RuleRow)
    (submittedP : List PolicyRow) (submittedR : PolicyRow → List RuleRow)
    (hc : complete v key ps rs submittedP submittedR) :
    checkedDecision v key ps rs submittedP submittedR = combine (decisions v key ps rs) := by
  classical
  simp [checkedDecision,hc]

#print axioms policyMembership
#print axioms ruleMembership
#print axioms permitRequiresComplete
#print axioms omittedPolicyBlocks
#print axioms omittedRuleBlocks
#print axioms unknownPolicyIncluded
#print axioms exactDecision
end UIF.E67PolicyPopulation
