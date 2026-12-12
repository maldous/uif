import E67Enumeration

/- Scoped C18/C24/C44/C50 mathematical determination result for the
   field-derived population. Previously the field-level model stopped
   at the effective-record predicate. This module derives the outcome
   from that population and proves its exact result conditions.
   Authority qualification, authenticated source decoding and complete
   assessment/evidence semantics remain independent obligations. -/
namespace UIF.E67FieldDetermination
open UIF.DeterminationSelection (Frame Record Verdict Result current)
open UIF.DeterminationFieldPopulation (FieldRow RawEdge complete effective)
open UIF.E67Correspondence (indexedComplete indexedEffective)
open UIF.E67Enumeration (enumerate declaredEdges)

abbrev Qualification := Record → Nat → Int → Prop

def present (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (v : Verdict) : Prop :=
  ∃ r, effective f rows j q r ∧ r.verdict = v

noncomputable def determine (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge) : Result := by
  classical
  exact if ¬ complete f rows j q submitted then .incomplete
    else if present f rows j q .pass ∧ present f rows j q .fail then .conflict
    else if present f rows j q .unknown then .incomplete
    else if present f rows j q .pass then .passed
    else if present f rows j q .fail then .failed
    else .incomplete

def indexedPresent (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (v : Verdict) : Prop :=
  ∃ i : Fin j.length,
    indexedEffective f (enumerate (declaredEdges rows)) (enumerate j) q (enumerate j i) ∧
    (enumerate j i).verdict = v

theorem presentIff (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (v : Verdict) :
    present f rows j q v ↔ indexedPresent f rows j q v := by
  constructor
  · rintro ⟨r,he,hv⟩
    obtain ⟨i,hi⟩ := (UIF.E67Enumeration.exactEnumeration j r).mp he.1
    subst r
    exact ⟨i,(UIF.E67Enumeration.constructedEffectiveIff f rows j q _).mp he,hv⟩
  · rintro ⟨i,he,hv⟩
    exact ⟨enumerate j i,(UIF.E67Enumeration.constructedEffectiveIff f rows j q _).mpr he,hv⟩

noncomputable def indexedDetermine (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge) : Result := by
  classical
  exact if ¬ indexedComplete f rows j submitted
      (enumerate (declaredEdges rows)) (enumerate j) (enumerate submitted) q then .incomplete
    else if indexedPresent f rows j q .pass ∧ indexedPresent f rows j q .fail then .conflict
    else if indexedPresent f rows j q .unknown then .incomplete
    else if indexedPresent f rows j q .pass then .passed
    else if indexedPresent f rows j q .fail then .failed
    else .incomplete

theorem resultCorrespondence (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge) :
    determine f rows j q submitted = indexedDetermine f rows j q submitted := by
  classical
  simp only [determine,indexedDetermine,
    UIF.E67Enumeration.constructedCompleteIff,presentIff]

theorem incompleteBlocks (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge)
    (h : ¬ complete f rows j q submitted) :
    determine f rows j q submitted = .incomplete := by
  classical
  simp [determine,h]

theorem passedIff (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge) :
    determine f rows j q submitted = .passed ↔
      complete f rows j q submitted ∧ present f rows j q .pass ∧
      ¬ present f rows j q .fail ∧ ¬ present f rows j q .unknown := by
  classical
  by_cases hc : complete f rows j q submitted <;>
    by_cases hp : present f rows j q .pass <;>
    by_cases hf : present f rows j q .fail <;>
    by_cases hu : present f rows j q .unknown <;>
    simp [determine,hc,hp,hf,hu]

theorem failedIff (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge) :
    determine f rows j q submitted = .failed ↔
      complete f rows j q submitted ∧ present f rows j q .fail ∧
      ¬ present f rows j q .pass ∧ ¬ present f rows j q .unknown := by
  classical
  by_cases hc : complete f rows j q submitted <;>
    by_cases hp : present f rows j q .pass <;>
    by_cases hf : present f rows j q .fail <;>
    by_cases hu : present f rows j q .unknown <;>
    simp [determine,hc,hp,hf,hu]

theorem conflictIff (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge) :
    determine f rows j q submitted = .conflict ↔
      complete f rows j q submitted ∧ present f rows j q .pass ∧
      present f rows j q .fail := by
  classical
  by_cases hc : complete f rows j q submitted <;>
    by_cases hp : present f rows j q .pass <;>
    by_cases hf : present f rows j q .fail <;>
    by_cases hu : present f rows j q .unknown <;>
    simp [determine,hc,hp,hf,hu]

theorem noEffectiveNeverPasses (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge)
    (h : ∀ r, ¬ effective f rows j q r) :
    determine f rows j q submitted ≠ .passed := by
  intro hp
  obtain ⟨_,⟨r,he,_⟩,_,_⟩ := (passedIff f rows j q submitted).mp hp
  exact h r he

theorem missingReplacementBlocks (f : Frame) (rows : List FieldRow) (j : List Record)
    (q : Qualification) (submitted : List RawEdge) (e : RawEdge)
    (hd : UIF.DeterminationFieldPopulation.derived f rows e) (hm : e ∉ submitted) :
    determine f rows j q submitted = .incomplete :=
  incompleteBlocks f rows j q submitted
    (UIF.DeterminationFieldPopulation.omissionBlocks f rows j q submitted e hd hm)

#print axioms presentIff
#print axioms resultCorrespondence
#print axioms incompleteBlocks
#print axioms passedIff
#print axioms failedIff
#print axioms conflictIff
#print axioms noEffectiveNeverPasses
#print axioms missingReplacementBlocks
end UIF.E67FieldDetermination
