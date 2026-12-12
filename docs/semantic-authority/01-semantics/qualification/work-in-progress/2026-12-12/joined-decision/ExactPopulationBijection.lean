import ExactJoinedManifest
namespace UIF.ExactPopulationBijection
open UIF.ExactJoinedManifest
open UIF.ProspectiveJoinedWorld

/-- An exact decoded population is a bag of full values, not IDs or a token.
    This isolates semantic order-independence from storage normalization. -/
def semanticMatch (p : ExternalSelection) (w : W) : Prop :=
  (visibleSchedule w).Perm p.fullSchedule

theorem acceptedPopulationsAgree (p : ExternalSelection) (a b : W)
    (ha : semanticMatch p a) (hb : semanticMatch p b) :
    (visibleSchedule a).Perm (visibleSchedule b) :=
  ha.trans hb.symm

theorem countPreserved {α : Type} [BEq α] (a b : List α) (h : a.Perm b) (row : α) :
    a.count row = b.count row := h.count_eq row

theorem fullRowSubstitutionRejected (p : ExternalSelection) (w : W) (row : Lease)
    (actual : row ∈ visibleSchedule w) (notPinned : row ∉ p.fullSchedule) :
    ¬ semanticMatch p w := fun h => notPinned (h.mem_iff.mp actual)

theorem fullRowOmissionRejected (p : ExternalSelection) (w : W) (row : Lease)
    (pinned : row ∈ p.fullSchedule) (notVisible : row ∉ visibleSchedule w) :
    ¬ semanticMatch p w := fun h => notVisible (h.mem_iff.mpr pinned)

theorem permutationsOfVisibleSourcePreserveMatch (p : ExternalSelection) (w : W)
    (reordered : LeaseList) (perm : reordered.Perm w.sourceJournal) :
    semanticMatch p {w with sourceJournal := reordered} ↔ semanticMatch p w := by
  let h := perm.filter (UIF.GreenfieldCapacity.Prospective.visible w.frame)
  exact ⟨fun r => h.symm.trans r, fun r => h.trans r⟩

theorem matchedScopesCannotLoseDuplicateDiscipline (p : ExternalSelection) (w : W)
    (simple : p.fullSchedule.Nodup) (matched : semanticMatch p w) :
    (visibleSchedule w).Nodup := matched.nodup_iff.mpr simple

theorem fixedModelLives : semanticMatch publishedPremise capWorld := List.Perm.refl _

theorem hiddenAdditionsPreserveExactMatch (p : ExternalSelection) (w : W) (later : LeaseList)
    (invisible : ∀ row ∈ later, UIF.GreenfieldCapacity.Prospective.visible w.frame row = false) :
    semanticMatch p {w with sourceJournal := w.sourceJournal ++ later} ↔ semanticMatch p w := by
  unfold semanticMatch
  rw [laterInvisibleRowsKeepTheManifest w later invisible]

#print axioms acceptedPopulationsAgree
#print axioms countPreserved
#print axioms fullRowSubstitutionRejected
#print axioms fullRowOmissionRejected
#print axioms permutationsOfVisibleSourcePreserveMatch
#print axioms matchedScopesCannotLoseDuplicateDiscipline
#print axioms fixedModelLives
#print axioms hiddenAdditionsPreserveExactMatch
end UIF.ExactPopulationBijection
