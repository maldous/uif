import E67FieldDetermination

/- Scoped shared-model witness, including an actual authorised replacement
   and a nonempty field population. The selected authority predicate is
   explicit: this is not a proof of catalogue-derived authority. -/
namespace UIF.E67DeterminationWitness
open UIF.DeterminationSelection (Frame Record Key)
open UIF.DeterminationFieldPopulation (FieldRow RawEdge complete effective)
open UIF.E67FieldDetermination (determine indexedDetermine)

def key : Key := ⟨1,2,3,4,5,6,7⟩
def frame : Frame := ⟨1,2,2,2,key⟩
def old : Record := ⟨1,key,1,1,1,1,0,5,.fail⟩
def newer : Record := ⟨2,key,1,2,2,2,0,5,.pass⟩
def journal : List Record := [old,newer]
def rows : List FieldRow := [⟨old,[],none⟩,⟨newer,[1],some 2⟩]
def edge : RawEdge := ⟨newer,1,some 2⟩
def q (r : Record) (target : Nat) (boundary : Int) : Prop :=
  r = newer ∧ target = 1 ∧ boundary = 2

theorem journalClosed : UIF.DeterminationSelection.journalOK journal := by
  constructor
  · simp [journal,old,newer]
  · intro a b ha hb hj hs
    simp only [journal,List.mem_cons,List.not_mem_nil,or_false] at ha hb
    rcases ha with ha | ha <;> rcases hb with hb | hb <;>
      subst a <;> subst b
    all_goals first | rfl | simp [old,newer] at hs

theorem fieldsClosed : UIF.DeterminationFieldPopulation.fieldRowsOK rows journal := by
  refine ⟨journalClosed,?_,?_,?_⟩
  · simp [rows,old,newer]
  · intro r
    simp [rows,journal,eq_comm]
  · intro r hr
    simp only [rows,List.mem_cons,List.not_mem_nil,or_false] at hr
    rcases hr with hr | hr <;> subst r <;> simp

theorem exactEdgePopulation (e : RawEdge) :
    UIF.DeterminationFieldPopulation.derived frame rows e ↔ e = edge := by
  constructor
  · intro h
    obtain ⟨r,hr,hv,hs,ht,hb⟩ := h
    simp only [rows,List.mem_cons,List.not_mem_nil,or_false] at hr
    rcases hr with hr | hr
    · subst r
      simp at ht
    · subst r
      have he : e.target = 1 := List.mem_singleton.mp ht
      cases e
      simp_all [edge]
  · intro h
    subst e
    exact ⟨⟨newer,[1],some 2⟩,by simp [rows],by
      simp [UIF.DeterminationSelection.relevant,UIF.DeterminationSelection.visible,frame,newer],
      rfl,by simp [edge],rfl⟩

theorem validEdgeWitness :
    UIF.DeterminationFieldPopulation.validEdge frame journal q edge := by
  refine ⟨old,2,by simp [journal],?_,rfl,rfl,?_⟩
  · simp [UIF.DeterminationSelection.relevant,UIF.DeterminationSelection.visible,frame,old]
  · simp [UIF.DeterminationSelection.linkOK,q,edge,old,newer]

theorem completeWitness : complete frame rows journal q [edge] := by
  refine ⟨by simp,?_,?_,fieldsClosed⟩
  · intro e
    exact (exactEdgePopulation e).trans List.mem_singleton.symm
  · intro e h
    have he := (exactEdgePopulation e).mp h
    subst e
    exact validEdgeWitness

theorem oldSuppressed :
    UIF.DeterminationFieldPopulation.suppressed frame rows journal q old :=
  ⟨edge,2,(exactEdgePopulation edge).mpr rfl,validEdgeWitness,rfl,rfl,by decide⟩

theorem newEffective : effective frame rows journal q newer := by
  refine ⟨by simp [journal],?_,?_⟩
  · simp [UIF.DeterminationSelection.current,UIF.DeterminationSelection.relevant,
      UIF.DeterminationSelection.visible,frame,newer]
  · intro h
    obtain ⟨e,b,hd,hv,ht,hb,he⟩ := h
    have h' := (exactEdgePopulation e).mp hd
    subst e
    simp [edge,newer] at ht

theorem noOldEffective : ¬ effective frame rows journal q old :=
  fun h => h.2.2 oldSuppressed

theorem passedWitness : determine frame rows journal q [edge] = .passed := by
  apply (UIF.E67FieldDetermination.passedIff _ _ _ _ _).mpr
  refine ⟨completeWitness,⟨newer,newEffective,rfl⟩,?_,?_⟩
  · rintro ⟨r,hr,hv⟩
    have hm := hr.1
    simp only [journal,List.mem_cons,List.not_mem_nil,or_false] at hm
    rcases hm with hm | hm
    · subst r
      exact noOldEffective hr
    · subst r
      cases hv
  · rintro ⟨r,hr,hv⟩
    have hm := hr.1
    simp only [journal,List.mem_cons,List.not_mem_nil,or_false] at hm
    rcases hm with hm | hm <;> subst r <;> cases hv

theorem indexedPassedWitness :
    indexedDetermine frame rows journal q [edge] = .passed :=
  (UIF.E67FieldDetermination.resultCorrespondence _ _ _ _ _).symm.trans passedWitness

theorem omittedEdgeIncomplete : determine frame rows journal q [] = .incomplete :=
  UIF.E67FieldDetermination.missingReplacementBlocks _ _ _ _ _ edge
    ((exactEdgePopulation edge).mpr rfl) (by simp)

#print axioms journalClosed
#print axioms fieldsClosed
#print axioms exactEdgePopulation
#print axioms validEdgeWitness
#print axioms completeWitness
#print axioms oldSuppressed
#print axioms newEffective
#print axioms noOldEffective
#print axioms passedWitness
#print axioms indexedPassedWitness
#print axioms omittedEdgeIncomplete
end UIF.E67DeterminationWitness
