import E67Correspondence

/- Finite enumeration is constructed from the source lists. It is not
   supplied by the candidate. The field payload and journal trust boundary
   remains separate. -/
namespace UIF.E67Enumeration
open UIF.DeterminationSelection
open UIF.DeterminationFieldPopulation (FieldRow RawEdge)
open UIF.E67Correspondence

def enumerate {α : Type} : (xs : List α) → Fin xs.length → α
  | [], i => Fin.elim0 i
  | a :: xs, i => Fin.cases a (enumerate xs) i

theorem exactEnumeration {α : Type} (xs : List α) (x : α) :
    x ∈ xs ↔ ∃ i, enumerate xs i = x := by
  induction xs with
  | nil =>
    constructor
    · intro h
      simp at h
    · rintro ⟨i,_⟩
      exact Fin.elim0 i
  | cons a xs ih =>
    constructor
    · intro h
      rcases List.mem_cons.mp h with he | hm
      · exact ⟨0,he.symm⟩
      · obtain ⟨i,hi⟩ := ih.mp hm
        exact ⟨i.succ,hi⟩
    · rintro ⟨i,hi⟩
      cases i using Fin.cases with
      | zero => exact List.mem_cons.mpr (Or.inl hi.symm)
      | succ i => exact List.mem_cons.mpr (Or.inr (ih.mpr ⟨i,hi⟩))

def declaredEdges (rows : List FieldRow) : List RawEdge :=
  rows.flatMap (fun row => row.supersedes.map
    (fun t => ⟨row.source,t,row.boundary⟩))

theorem declaredEdgesIff (rows : List FieldRow) (e : RawEdge) :
    e ∈ declaredEdges rows ↔ declared rows e := by
  constructor
  · intro h
    obtain ⟨row,hr,hm⟩ := List.mem_flatMap.mp h
    obtain ⟨t,ht,he⟩ := List.mem_map.mp hm
    subst e
    exact ⟨row,hr,rfl,ht,rfl⟩
  · intro h
    obtain ⟨row,hr,hs,ht,hb⟩ := h
    apply List.mem_flatMap.mpr
    refine ⟨row,hr,List.mem_map.mpr ⟨e.target,ht,?_⟩⟩
    cases e
    simp_all

theorem constructedCompleteIff (f : Frame) (rows : List FieldRow)
    (journal : List Record) (submitted : List RawEdge)
    (q : Record → Nat → Int → Prop) :
    UIF.DeterminationFieldPopulation.complete f rows journal q submitted ↔
      indexedComplete f rows journal submitted
        (enumerate (declaredEdges rows)) (enumerate journal) (enumerate submitted) q := by
  apply completeIff
  · intro e
    exact (declaredEdgesIff rows e).symm.trans (exactEnumeration (declaredEdges rows) e)
  · exact exactEnumeration journal
  · exact exactEnumeration submitted

theorem constructedEffectiveIff (f : Frame) (rows : List FieldRow)
    (journal : List Record) (q : Record → Nat → Int → Prop) (r : Record) :
    UIF.DeterminationFieldPopulation.effective f rows journal q r ↔
      indexedEffective f (enumerate (declaredEdges rows)) (enumerate journal) q r := by
  apply effectiveIff
  · intro e
    exact (declaredEdgesIff rows e).symm.trans (exactEnumeration (declaredEdges rows) e)
  · exact exactEnumeration journal

#print axioms exactEnumeration
#print axioms declaredEdgesIff
#print axioms constructedCompleteIff
#print axioms constructedEffectiveIff
end UIF.E67Enumeration
