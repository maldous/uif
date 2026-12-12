import QualifiedJoinBoundary
namespace UIF.ExactWarrantRebinding
open UIF.QualifiedJoin

/-- Meaning preservation is a proof obligation, not an unchecked flag.
    In a real decoder it follows from independently pinned exact definition,
    method, assumptions, decomposition and conclusion bytes. -/
structure MeaningBinding {W : Type} (requested offered : Warrant W) : Prop where
  frame : requested.exactFrame = offered.exactFrame
  hypothesis : ∀ w, requested.hypothesis w ↔ offered.hypothesis w
  decomposition : ∀ w, requested.decomposition w ↔ offered.decomposition w
  conclusion : ∀ w, requested.conclusion w ↔ offered.conclusion w

theorem transferQualified {W : Type} (selected : Frame) (requested offered : Warrant W)
    (binding : MeaningBinding requested offered) (verified : qualified selected offered) :
    qualified selected requested := by
  refine ⟨binding.frame.trans verified.1, ?_, ?_⟩
  · obtain ⟨w,h,D⟩ := verified.2.1
    exact ⟨w,(binding.hypothesis w).mpr h,(binding.decomposition w).mpr D⟩
  · intro w proof
    exact (binding.conclusion w).mpr (verified.2.2 w
      ⟨(binding.hypothesis w).mp proof.1,(binding.decomposition w).mp proof.2⟩)

theorem admittedWarrantHasExactNonvacuityAndNoCounterexample {W : Type}
    (selected : Frame) (requested offered : Warrant W)
    (binding : MeaningBinding requested offered) (verified : qualified selected offered) :
    (∃ w, requested.hypothesis w ∧ requested.decomposition w) ∧
      (¬ ∃ w, requested.hypothesis w ∧ requested.decomposition w ∧ ¬ requested.conclusion w) := by
  have t := transferQualified selected requested offered binding verified
  exact ⟨t.2.1,fun ⟨w,h,d,neg⟩ => neg (t.2.2 w ⟨h,d⟩)⟩

def intended : Warrant (Bool × Bool) :=
  ⟨prospective, fun _ => True, (·.1 = true), fun w => w.1 = true ∧ w.2 = false⟩

def stronger : Warrant (Bool × Bool) :=
  ⟨prospective, (·.2 = false), (·.1 = true), fun w => w.1 = true ∧ w.2 = false⟩

theorem strongerVerified : qualified prospective stronger := by
  exact ⟨rfl, ⟨(true,false), rfl, rfl⟩, fun w hp => ⟨hp.2, hp.1⟩⟩

theorem sameFrameSameConclusionAndCommonWitness :
    intended.exactFrame = stronger.exactFrame ∧
    (∀ w, intended.conclusion w ↔ stronger.conclusion w) ∧
    ∃ w, (intended.hypothesis w ∧ intended.decomposition w) ∧
      (stronger.hypothesis w ∧ stronger.decomposition w) := by
  exact ⟨rfl, fun _ => Iff.rfl, ⟨(true,false), ⟨True.intro,rfl⟩, ⟨rfl,rfl⟩⟩⟩

theorem intendedNotWarranted : ¬ qualified prospective intended := by
  intro got
  have v := got.2.2 (true,true) ⟨True.intro,rfl⟩
  exact Bool.noConfusion v.2

theorem strongerNotAdmissibleForIntended : ¬ MeaningBinding intended stronger :=
  fun bad => intendedNotWarranted (transferQualified prospective intended stronger bad strongerVerified)

#print axioms transferQualified
#print axioms admittedWarrantHasExactNonvacuityAndNoCounterexample
#print axioms strongerVerified
#print axioms sameFrameSameConclusionAndCommonWitness
#print axioms intendedNotWarranted
#print axioms strongerNotAdmissibleForIntended
end UIF.ExactWarrantRebinding
