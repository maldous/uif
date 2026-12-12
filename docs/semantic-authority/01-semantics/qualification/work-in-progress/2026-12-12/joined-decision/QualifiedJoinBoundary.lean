import Init
namespace UIF.QualifiedJoin

/-- These names denote exact normalized identity/revision pins rather than content chosen by
    any submitted result. Decode and authentication are independent input obligations. -/
structure Frame where
  candidate : Nat
  baseline : Nat
  interpretation : Nat
  temporalCut : Nat
  context : Nat
  profile : Nat
  deriving DecidableEq, Repr

structure Warrant (World : Type) where
  exactFrame : Frame
  hypothesis : World → Prop
  decomposition : World → Prop
  conclusion : World → Prop

/-- A single model must inhabit the very premises that entail this conclusion. -/
def qualified {W : Type} (selected : Frame) (proof : Warrant W) : Prop :=
  proof.exactFrame = selected ∧
    (∃ w, proof.hypothesis w ∧ proof.decomposition w) ∧
    (∀ w, proof.hypothesis w ∧ proof.decomposition w → proof.conclusion w)

def join {W : Type} (left right : Warrant W) : Warrant W where
  exactFrame := left.exactFrame
  hypothesis := fun w => left.hypothesis w ∧ right.hypothesis w
  decomposition := fun w => left.decomposition w ∧ right.decomposition w
  conclusion := fun w => left.conclusion w ∧ right.conclusion w

theorem combineRequiresSameModel {W : Type} (selected : Frame)
    (left right : Warrant W) (a : qualified selected left) (b : qualified selected right)
    (common : ∃ w, (left.hypothesis w ∧ left.decomposition w) ∧
                   (right.hypothesis w ∧ right.decomposition w)) :
    qualified selected (join left right) := by
  refine ⟨a.1, ?_, ?_⟩
  · obtain ⟨w, hl, hr⟩ := common
    exact ⟨w, ⟨hl.1, hr.1⟩, ⟨hl.2, hr.2⟩⟩
  · intro w h
    exact ⟨a.2.2 w ⟨h.1.1,h.2.1⟩, b.2.2 w ⟨h.1.2,h.2.2⟩⟩

theorem qualificationExtractsCommonModel {W : Type} (selected : Frame)
    (left right : Warrant W) (h : qualified selected (join left right)) :
    ∃ w, (left.hypothesis w ∧ left.decomposition w) ∧
         (right.hypothesis w ∧ right.decomposition w) := by
  obtain ⟨w, hp, hd⟩ := h.2.1
  exact ⟨w, ⟨hp.1,hd.1⟩, ⟨hp.2,hd.2⟩⟩

/-- Preserve independent frame pins; never substitute an equal-looking
    outcome for the right proof at the selected temporal cut. -/
def qualifiedJoin {W : Type} (selected : Frame) (l r : Warrant W) : Prop :=
  r.exactFrame = selected ∧ qualified selected (join l r)

theorem wrongRightFrameBlocks {W : Type} (selected : Frame) (l r : Warrant W)
    (h : r.exactFrame ≠ selected) : ¬ qualifiedJoin selected l r := by
  intro got
  exact h got.1

theorem checkedJoin {W : Type} (selected : Frame) (l r : Warrant W)
    (hL : qualified selected l) (hR : qualified selected r) :
    qualifiedJoin selected l r ↔
      ∃ w, (l.hypothesis w ∧ l.decomposition w) ∧ (r.hypothesis w ∧ r.decomposition w) := by
  constructor
  · intro got
    exact qualificationExtractsCommonModel selected l r got.2
  · intro common
    exact ⟨hR.1,combineRequiresSameModel selected l r hL hR common⟩

def prospective : Frame := ⟨8,0,902,13,87,1⟩
def positive (f : Frame) : Warrant Bool := ⟨f, fun _ => True, (· = true), (· = true)⟩
def opposite (f : Frame) : Warrant Bool := ⟨f, fun _ => True, (· = false), (· = false)⟩
theorem positiveQualifies : qualified prospective (positive prospective) := by
  refine ⟨rfl, ⟨true, True.intro, rfl⟩, ?_⟩
  intro w h; exact h.2
theorem oppositeQualifies : qualified prospective (opposite prospective) := by
  refine ⟨rfl, ⟨false, True.intro, rfl⟩, ?_⟩
  intro w h; exact h.2

theorem twoPassingSlicesNeedNotJoin : ¬ qualifiedJoin prospective (positive prospective) (opposite prospective) := by
  intro got
  obtain ⟨w, hp, hn⟩ := (checkedJoin prospective (positive prospective) (opposite prospective)
    positiveQualifies oppositeQualifies).mp got
  have a : w = true := hp.2
  have b : w = false := hn.2
  have impossible : true = false := a.symm.trans b
  cases impossible

theorem matchingSlicesHaveAJoin : qualifiedJoin prospective (positive prospective) (positive prospective) :=
  (checkedJoin prospective (positive prospective) (positive prospective) positiveQualifies positiveQualifies).mpr
    ⟨true, ⟨True.intro,rfl⟩, ⟨True.intro,rfl⟩⟩

example : ¬ qualifiedJoin prospective (positive prospective)
    (positive {prospective with temporalCut := 14}) := by
  apply wrongRightFrameBlocks
  decide

#print axioms combineRequiresSameModel
#print axioms qualificationExtractsCommonModel
#print axioms wrongRightFrameBlocks
#print axioms checkedJoin
#print axioms positiveQualifies
#print axioms oppositeQualifies
#print axioms twoPassingSlicesNeedNotJoin
#print axioms matchingSlicesHaveAJoin
end UIF.QualifiedJoin
