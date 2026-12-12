import E67TemporalLineage

/- C13/C38 scoped mathematical root evidence. Independently selected
   seed and prior-admission rows stand for authenticated external axioms;
   no candidate can derive them from its own payload. This is not an
   operational authorization system or complete issuance denotation.
   Exact catalogue projection and trust-anchor authenticity remain open. -/
namespace UIF.E67RootEvidence
open UIF.E67TemporalLineage

structure Seed where
  author : Nat
  namespaceId : Nat
  scope : List Nat
  interpretation : Nat
  packages : List Nat
  trustAnchor : Nat
  profile : Nat
  populationManifest : Nat
  candidate : Nat
  selectionManifest : Nat
  grant : Nat
  actions : List Nat
  validity : Interval
  deriving DecidableEq

structure Admission where
  candidate : Nat
  profile : Nat
  trustAnchor : Nat
  stamp : Stamp
  acceptedGrant : Grant
  deriving DecidableEq

structure Context where
  candidate : Nat
  profile : Nat
  trustAnchor : Nat
  priorBaseline : Option Nat
  populationManifest : Nat
  selectionManifest : Nat
  decisionStamp : Stamp
  decisionAt : Int

def seedMatches (c : Context) (s : Seed) (g : Grant) : Prop :=
  c.priorBaseline = none ∧
  s.candidate = c.candidate ∧ s.profile = c.profile ∧
  s.trustAnchor = c.trustAnchor ∧ s.populationManifest = c.populationManifest ∧
  s.selectionManifest = c.selectionManifest ∧
  s.grant = g.identity ∧ s.author = g.principal ∧
  g.actions = s.actions ∧ g.scope = s.scope ∧ g.valid = s.validity ∧
  g.delegable = false ∧ g.issuanceAuthority = none ∧
  g.issued = true ∧ s.packages ≠ [] ∧ s.actions ≠ [] ∧
  contains s.validity c.decisionAt ∧ prior c.decisionStamp g.stamp

def priorMatches (c : Context) (a : Admission) (g : Grant) : Prop :=
  c.priorBaseline = some a.candidate ∧ a.candidate ≠ c.candidate ∧
  a.profile = c.profile ∧ a.trustAnchor = c.trustAnchor ∧
  prior c.decisionStamp a.stamp ∧ a.acceptedGrant = g ∧
  g.issued = true ∧ prior c.decisionStamp g.stamp

def justifiedRoot (seeds : List Seed) (admissions : List Admission)
    (c : Context) (g : Grant) : Prop :=
  (∃ s, s ∈ seeds ∧ seedMatches c s g) ∨
  (∃ a, a ∈ admissions ∧ priorMatches c a g)

theorem seedNoEvolution (c : Context) (s : Seed) (g : Grant)
    (h : c.priorBaseline ≠ none) : ¬ seedMatches c s g :=
  fun hs => h hs.1

theorem seedNondelegable (c : Context) (s : Seed) (g : Grant)
    (h : seedMatches c s g) : g.delegable = false := by
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,hd,_,_,_,_,_,_⟩ := h
  exact hd

theorem seedCannotParent (c : Context) (s : Seed) (g child : Grant)
    (d : Delegation) (h : seedMatches c s g) :
    ¬ Link g child d := by
  intro hl
  have hf := seedNondelegable c s g h
  have ht : false = true := hf.symm.trans hl.canDelegate
  cases ht

theorem priorCandidateDistinct (c : Context) (a : Admission) (g : Grant)
    (h : priorMatches c a g) : a.candidate ≠ c.candidate := h.2.1

theorem noSelfAdmission (c : Context) (a : Admission) (g : Grant)
    (h : a.candidate = c.candidate) : ¬ priorMatches c a g :=
  fun hp => hp.2.1 h

theorem priorAdmissionEarlier (c : Context) (a : Admission) (g : Grant)
    (h : priorMatches c a g) : a.stamp.sequence < c.decisionStamp.sequence :=
  h.2.2.2.2.1.2.1

theorem evolutionRequiresPrior (seeds : List Seed) (admissions : List Admission)
    (c : Context) (g : Grant) (hn : c.priorBaseline ≠ none)
    (h : justifiedRoot seeds admissions c g) :
    ∃ a, a ∈ admissions ∧ priorMatches c a g := by
  rcases h with hs | ha
  · obtain ⟨s,_,hm⟩ := hs
    exact False.elim (seedNoEvolution c s g hn hm)
  · exact ha

theorem bootstrapRequiresSeed (seeds : List Seed) (admissions : List Admission)
    (c : Context) (g : Grant) (hn : c.priorBaseline = none)
    (h : justifiedRoot seeds admissions c g) :
    ∃ s, s ∈ seeds ∧ seedMatches c s g := by
  rcases h with hs | ha
  · exact hs
  · obtain ⟨a,_,hm⟩ := ha
    have hx := hm.1
    rw [hn] at hx
    contradiction

theorem noFabricatedRoot (c : Context) (g : Grant) :
    ¬ justifiedRoot [] [] c g := by
  simp [justifiedRoot]

#print axioms seedNoEvolution
#print axioms seedNondelegable
#print axioms seedCannotParent
#print axioms priorCandidateDistinct
#print axioms noSelfAdmission
#print axioms priorAdmissionEarlier
#print axioms evolutionRequiresPrior
#print axioms bootstrapRequiresSeed
#print axioms noFabricatedRoot
end UIF.E67RootEvidence
