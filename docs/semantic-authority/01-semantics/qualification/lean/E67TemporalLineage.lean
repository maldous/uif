import E67Policy

/- Scoped mathematical interpretation of C08/C13/C15/C38/C44.
   Identifiers abstract exact revision identity. Roots, journal populations,
   and evaluated constraints are independent inputs. This module proves
   lineage attenuation and temporal separation, not catalogue decoding,
   root authentication, or the complete denotation of constraint ASTs.
   Prior sequence for decision qualification is a proposed single-journal
   interpretation; retroactive effects do not rewrite pinned earlier views. -/
namespace UIF.E67TemporalLineage

structure Stamp where
  journal : Nat
  sequence : Nat
  recordedAt : Int
  deriving DecidableEq

structure View where
  journal : Nat
  watermark : Nat
  knownAt : Int
  validAt : Int

def visible (v : View) (s : Stamp) : Prop :=
  s.journal = v.journal ∧ s.sequence ≤ v.watermark ∧ s.recordedAt ≤ v.knownAt

def prior (decision candidate : Stamp) : Prop :=
  candidate.journal = decision.journal ∧
  candidate.sequence < decision.sequence ∧ candidate.recordedAt ≤ decision.recordedAt

instance (decision candidate : Stamp) : Decidable (prior decision candidate) := by
  unfold prior
  infer_instance

structure Interval where
  start : Int
  finish : Int
  deriving DecidableEq

def contains (i : Interval) (t : Int) : Prop := i.start ≤ t ∧ t < i.finish

def within (child parent : Interval) : Prop :=
  parent.start ≤ child.start ∧ child.finish ≤ parent.finish

structure Grant where
  identity : Nat
  principal : Nat
  issuer : Nat
  issuanceAuthority : Option Nat
  actions : List Nat
  scope : List Nat
  conditions : List Nat
  valid : Interval
  stamp : Stamp
  delegable : Bool
  issued : Bool
  deriving DecidableEq

structure Delegation where
  parentGrant : Nat
  childGrant : Nat
  delegator : Nat
  delegate : Nat
  valid : Interval
  stamp : Stamp
  deriving DecidableEq

structure Root where
  grant : Grant
  externalSeed : Bool

def rootOK (roots : List Root) (g : Grant) : Prop :=
  ∃ r, r ∈ roots ∧ r.grant = g ∧
    (r.externalSeed = true → g.delegable = false ∧ g.issuanceAuthority = none)

structure Link (p g : Grant) (d : Delegation) : Prop where
  parentId : d.parentGrant = p.identity
  childId : d.childGrant = g.identity
  distinct : p.identity ≠ g.identity
  issuer : g.issuer = p.principal
  delegator : d.delegator = p.principal
  delegate : d.delegate = g.principal
  issuance : g.issuanceAuthority = some p.identity
  canDelegate : p.delegable = true
  earlier : prior g.stamp p.stamp
  sameJournal : d.stamp.journal = g.stamp.journal
  delegationRecorded : d.stamp.sequence ≤ g.stamp.sequence
  delegationRecordedAt : d.stamp.recordedAt ≤ g.stamp.recordedAt
  actionsSubset : ∀ a, a ∈ g.actions → a ∈ p.actions
  scopeSubset : ∀ s, s ∈ g.scope → s ∈ p.scope
  conditionsRetained : ∀ c, c ∈ p.conditions → c ∈ g.conditions
  withinParent : within g.valid p.valid
  withinDelegation : within g.valid d.valid

inductive Lineage (roots : List Root) (ds : List Delegation) :
    Grant → List Grant → Prop where
  | root (g : Grant) (h : rootOK roots g) : Lineage roots ds g [g]
  | child (p g : Grant) (ancestors : List Grant) (d : Delegation)
      (hp : Lineage roots ds p ancestors) (hd : d ∈ ds)
      (hl : Link p g d) : Lineage roots ds g (g :: ancestors)

structure Revocation where
  target : Nat
  actor : Nat
  authority : Nat
  effectiveAt : Int
  stamp : Stamp
  deriving DecidableEq

-- A qualification judgment receives only the prior recorded population.
-- No judgment is made from a candidate's asserted success flag.
def priorPopulation (rows : List Revocation) (r : Revocation) : List Revocation :=
  rows.filter (fun x => decide (prior r.stamp x.stamp))

def qualified (rows : List Revocation)
    (judge : List Revocation → Revocation → Prop) (r : Revocation) : Prop :=
  r ∈ rows ∧ judge (priorPopulation rows r) r

def withdrawn (v : View) (rows : List Revocation)
    (judge : List Revocation → Revocation → Prop) (g : Grant) : Prop :=
  ∃ r, qualified rows judge r ∧ visible v r.stamp ∧
    r.target = g.identity ∧ r.effectiveAt ≤ v.validAt

def usable (v : View) (rows : List Revocation)
    (judge : List Revocation → Revocation → Prop)
    (condition : Nat → Prop) (g : Grant) : Prop :=
  visible v g.stamp ∧ contains g.valid v.validAt ∧ g.issued = true ∧
    (∀ c, c ∈ g.conditions → condition c) ∧ ¬ withdrawn v rows judge g

def warranted (roots : List Root) (grants : List Grant) (ds : List Delegation) (v : View)
    (rows : List Revocation) (judge : List Revocation → Revocation → Prop)
    (condition : Nat → Prop) (policiesComplete : Bool)
    (policies : List UIF.E67Policy.Decision)
    (principal action scope : Nat) (g : Grant) : Prop :=
  g.principal = principal ∧ action ∈ g.actions ∧ scope ∈ g.scope ∧
    UIF.E67Policy.core policiesComplete policies = .permit ∧
    ∃ path, Lineage roots ds g path ∧
      ∀ a, a ∈ path → a ∈ grants ∧ usable v rows judge condition a

theorem halfOpenEnd (i : Interval) : ¬ contains i i.finish :=
  fun h => (Int.lt_irrefl _) h.2

theorem watermarkExcludes (v : View) (s : Stamp)
    (h : v.watermark < s.sequence) : ¬ visible v s :=
  fun hv => Nat.not_lt_of_ge hv.2.1 h

theorem futureKnowledgeExcludes (v : View) (s : Stamp)
    (h : v.knownAt < s.recordedAt) : ¬ visible v s :=
  fun hv => Int.not_lt_of_ge hv.2.2 h

theorem priorIrreflexive (s : Stamp) : ¬ prior s s :=
  fun h => Nat.lt_irrefl _ h.2.1

theorem priorPopulationEarlier (rows : List Revocation) (r x : Revocation)
    (h : x ∈ priorPopulation rows r) : prior r.stamp x.stamp := by
  have hf := (List.mem_filter.mp h).2
  exact of_decide_eq_true hf

theorem ownEffectNotInPriorPopulation (rows : List Revocation) (r : Revocation) :
    r ∉ priorPopulation rows r :=
  fun h => priorIrreflexive r.stamp (priorPopulationEarlier rows r r h)

theorem futureEffectNotInPriorPopulation (rows : List Revocation) (r x : Revocation)
    (h : r.stamp.sequence ≤ x.stamp.sequence) :
    x ∉ priorPopulation rows r :=
  fun hm => Nat.not_lt_of_ge h (priorPopulationEarlier rows r x hm).2.1

theorem ancestorActions {roots : List Root} {ds : List Delegation}
    {g : Grant} {path : List Grant} (h : Lineage roots ds g path)
    (action : Nat) (ha : action ∈ g.actions) :
    ∀ a, a ∈ path → action ∈ a.actions := by
  induction h with
  | root g _ =>
    intro a hm
    have he := List.mem_singleton.mp hm
    subst a
    exact ha
  | child p g ancestors d hp hd hl ih =>
    intro a hm
    rcases List.mem_cons.mp hm with he | ht
    · subst a
      exact ha
    · exact ih (hl.actionsSubset action ha) a ht

theorem ancestorScopes {roots : List Root} {ds : List Delegation}
    {g : Grant} {path : List Grant} (h : Lineage roots ds g path)
    (scope : Nat) (hs : scope ∈ g.scope) :
    ∀ a, a ∈ path → scope ∈ a.scope := by
  induction h with
  | root g _ =>
    intro a hm
    have he := List.mem_singleton.mp hm
    subst a
    exact hs
  | child p g ancestors d hp hd hl ih =>
    intro a hm
    rcases List.mem_cons.mp hm with he | ht
    · subst a
      exact hs
    · exact ih (hl.scopeSubset scope hs) a ht

theorem ancestorSequence {roots : List Root} {ds : List Delegation}
    {g : Grant} {path : List Grant} (h : Lineage roots ds g path) :
    ∀ a, a ∈ path → a.stamp.sequence ≤ g.stamp.sequence := by
  induction h with
  | root g _ =>
    intro a hm
    have he := List.mem_singleton.mp hm
    subst a
    exact Nat.le_refl _
  | child p g ancestors d hp hd hl ih =>
    intro a hm
    rcases List.mem_cons.mp hm with he | ht
    · subst a
      exact Nat.le_refl _
    · exact Nat.le_trans (ih a ht) (Nat.le_of_lt hl.earlier.2.1)

theorem priorAncestorStrict {roots : List Root} {ds : List Delegation}
    {p g : Grant} {path : List Grant} {d : Delegation}
    (hp : Lineage roots ds p path) (hl : Link p g d) (a : Grant)
    (ha : a ∈ path) : a.stamp.sequence < g.stamp.sequence :=
  Nat.lt_of_le_of_lt (ancestorSequence hp a ha) hl.earlier.2.1

theorem revokedAncestorBlocks (v : View) (rows : List Revocation)
    (judge : List Revocation → Revocation → Prop) (condition : Nat → Prop)
    (path : List Grant) (a : Grant) (ha : a ∈ path)
    (hr : withdrawn v rows judge a) :
    ¬ (∀ x, x ∈ path → usable v rows judge condition x) :=
  fun h => (h a ha).2.2.2.2 hr

theorem futureRevocationNotEffective (v : View) (r : Revocation)
    (h : v.validAt < r.effectiveAt) : ¬ r.effectiveAt ≤ v.validAt :=
  Int.not_le_of_gt h

theorem delegationVisibleOfChild (v : View) (p g : Grant) (d : Delegation)
    (hl : Link p g d) (hv : visible v g.stamp) : visible v d.stamp :=
  ⟨hl.sameJournal.trans hv.1, Nat.le_trans hl.delegationRecorded hv.2.1,
    Int.le_trans hl.delegationRecordedAt hv.2.2⟩

theorem noPermitBlocks (roots : List Root) (grants : List Grant)
    (ds : List Delegation) (v : View) (rows : List Revocation)
    (judge : List Revocation → Revocation → Prop) (condition : Nat → Prop)
    (b : Bool) (policies : List UIF.E67Policy.Decision)
    (principal action scope : Nat) (g : Grant)
    (hn : UIF.E67Policy.core b policies ≠ .permit) :
    ¬ warranted roots grants ds v rows judge condition b policies principal action scope g :=
  fun h => hn h.2.2.2.1

theorem priorPopulationAppendStable (rows later : List Revocation) (r : Revocation)
    (h : ∀ x, x ∈ later → r.stamp.sequence ≤ x.stamp.sequence) :
    priorPopulation (rows ++ later) r = priorPopulation rows r := by
  have empty : priorPopulation later r = [] := by
    induction later with
    | nil => rfl
    | cons a tail ih =>
      have hn : ¬ prior r.stamp a.stamp :=
        fun hp => Nat.not_lt_of_ge (h a (by simp)) hp.2.1
      have ht := ih (fun x hx => h x (List.mem_cons_of_mem a hx))
      unfold priorPopulation at ht ⊢
      simp [hn,ht]
  unfold priorPopulation at empty ⊢
  rw [List.filter_append,empty,List.append_nil]

#print axioms delegationVisibleOfChild
#print axioms noPermitBlocks
#print axioms priorPopulationAppendStable
#print axioms halfOpenEnd
#print axioms watermarkExcludes
#print axioms futureKnowledgeExcludes
#print axioms priorIrreflexive
#print axioms priorPopulationEarlier
#print axioms ownEffectNotInPriorPopulation
#print axioms futureEffectNotInPriorPopulation
#print axioms ancestorActions
#print axioms ancestorScopes
#print axioms ancestorSequence
#print axioms priorAncestorStrict
#print axioms revokedAncestorBlocks
#print axioms futureRevocationNotEffective
end UIF.E67TemporalLineage
