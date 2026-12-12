import E67RootEvidence

/- Mathematical root selection from independent evidence, connected to
   the existing structural lineage interpretation. Authenticity of the
   independent evidence and competence at every actual issuance event
   remain separate. -/
namespace UIF.E67RootBinding
open UIF.E67TemporalLineage
open UIF.E67RootEvidence

noncomputable def rootsFrom (seeds : List Seed) (admissions : List Admission)
    (c : Context) (grants : List Grant) : List Root := by
  classical
  exact (grants.filter (fun g => decide (justifiedRoot seeds admissions c g))).map
    (fun g => ⟨g,decide (c.priorBaseline = none)⟩)

theorem rootMembership (seeds : List Seed) (admissions : List Admission)
    (c : Context) (grants : List Grant) (r : Root) :
    r ∈ rootsFrom seeds admissions c grants ↔
      r.grant ∈ grants ∧ justifiedRoot seeds admissions c r.grant ∧
      r.externalSeed = decide (c.priorBaseline = none) := by
  classical
  constructor
  · intro h
    unfold rootsFrom at h
    obtain ⟨g,hg,he⟩ := List.mem_map.mp h
    have hf := List.mem_filter.mp hg
    subst r
    exact ⟨hf.1,of_decide_eq_true hf.2,rfl⟩
  · rintro ⟨hg,hj,he⟩
    unfold rootsFrom
    apply List.mem_map.mpr
    refine ⟨r.grant,List.mem_filter.mpr ⟨hg,decide_eq_true hj⟩,?_⟩
    cases r
    simp_all

theorem selectedRootSound (seeds : List Seed) (admissions : List Admission)
    (c : Context) (grants : List Grant) (g : Grant)
    (h : rootOK (rootsFrom seeds admissions c grants) g) :
    g ∈ grants ∧ justifiedRoot seeds admissions c g := by
  obtain ⟨r,hr,he,_⟩ := h
  have h' := (rootMembership seeds admissions c grants r).mp hr
  rw [he] at h'
  exact ⟨h'.1,h'.2.1⟩

theorem selectedRootComplete (seeds : List Seed) (admissions : List Admission)
    (c : Context) (grants : List Grant) (g : Grant)
    (hg : g ∈ grants) (hj : justifiedRoot seeds admissions c g) :
    rootOK (rootsFrom seeds admissions c grants) g := by
  classical
  let r : Root := ⟨g,decide (c.priorBaseline = none)⟩
  refine ⟨r,(rootMembership seeds admissions c grants r).mpr ⟨hg,hj,rfl⟩,rfl,?_⟩
  intro he
  have hc : c.priorBaseline = none := of_decide_eq_true he
  obtain ⟨s,_,hs⟩ := bootstrapRequiresSeed seeds admissions c g hc hj
  have hd := seedNondelegable c s g hs
  obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,hi,_,_,_,_,_⟩ := hs
  exact ⟨hd,hi⟩

theorem rootCorrespondence (seeds : List Seed) (admissions : List Admission)
    (c : Context) (grants : List Grant) (g : Grant) :
    rootOK (rootsFrom seeds admissions c grants) g ↔
      g ∈ grants ∧ justifiedRoot seeds admissions c g :=
  ⟨selectedRootSound seeds admissions c grants g,
    fun h => selectedRootComplete seeds admissions c grants g h.1 h.2⟩

theorem lineageHasJustifiedRoot (seeds : List Seed) (admissions : List Admission)
    (c : Context) (grants : List Grant) (ds : List Delegation)
    (g : Grant) (path : List Grant)
    (h : Lineage (rootsFrom seeds admissions c grants) ds g path) :
    ∃ r, r ∈ path ∧ r ∈ grants ∧ justifiedRoot seeds admissions c r := by
  induction h with
  | root g hr =>
    have hs := selectedRootSound seeds admissions c grants g hr
    exact ⟨g,by simp,hs.1,hs.2⟩
  | child p g path d hp hd hl ih =>
    obtain ⟨r,hr,hg,hj⟩ := ih
    exact ⟨r,List.mem_cons.mpr (Or.inr hr),hg,hj⟩

theorem emptyEvidenceNoLineage (c : Context) (grants : List Grant)
    (ds : List Delegation) (g : Grant) (path : List Grant) :
    ¬ Lineage (rootsFrom [] [] c grants) ds g path := by
  intro h
  obtain ⟨r,_,_,hr⟩ := lineageHasJustifiedRoot [] [] c grants ds g path h
  exact noFabricatedRoot c r hr

theorem evolutionLineagePrior (seeds : List Seed) (admissions : List Admission)
    (c : Context) (grants : List Grant) (ds : List Delegation)
    (g : Grant) (path : List Grant)
    (hc : c.priorBaseline ≠ none)
    (h : Lineage (rootsFrom seeds admissions c grants) ds g path) :
    ∃ r a, r ∈ path ∧ r ∈ grants ∧ a ∈ admissions ∧ priorMatches c a r := by
  obtain ⟨r,hr,hg,hj⟩ := lineageHasJustifiedRoot seeds admissions c grants ds g path h
  obtain ⟨a,ha,hp⟩ := evolutionRequiresPrior seeds admissions c r hc hj
  exact ⟨r,a,hr,hg,ha,hp⟩

#print axioms rootMembership
#print axioms selectedRootSound
#print axioms selectedRootComplete
#print axioms rootCorrespondence
#print axioms lineageHasJustifiedRoot
#print axioms emptyEvidenceNoLineage
#print axioms evolutionLineagePrior
end UIF.E67RootBinding
