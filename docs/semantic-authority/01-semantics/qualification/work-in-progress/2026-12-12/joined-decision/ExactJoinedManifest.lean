import GreenfieldIntegratedWorld

/- Independently frozen *decoded semantic data*, not a cryptographic proof.
   The actual catalogue/digest decoder must preserve this equality. -/
namespace UIF.ExactJoinedManifest
open UIF.ProspectiveJoinedWorld
abbrev LeaseList := List Lease
def visibleSchedule (w : W) : LeaseList :=
  UIF.GreenfieldCapacity.Prospective.expected w

structure ExternalSelection where
  overlay : Nat
  fullSchedule : LeaseList

/-- For this concrete witness the initial decoded canonical schedule (including
    resource, quantity, unit, interval and fencing) is externally fixed.
    Equal IDs and equal timestamps alone do not identify it. -/
def publishedPremise : ExternalSelection := ⟨9001, visibleSchedule capWorld⟩

def exactDataBound (p : ExternalSelection) (w : W) : Prop :=
  definitionBinding w = true ∧
  (assuranceFrame w).view.overlayToken = p.overlay ∧
  visibleSchedule w = p.fullSchedule

def boundJoined (p : ExternalSelection) (w : W) : Prop :=
  exactDataBound p w ∧ joined w

theorem manifestsAgree (p : ExternalSelection) (left right : W)
    (hl : exactDataBound p left) (hr : exactDataBound p right) :
    visibleSchedule left = visibleSchedule right :=
  hl.2.2.trans hr.2.2.symm

theorem changedPayloadNotBound (p : ExternalSelection) (old new : W)
    (frozen : exactDataBound p old) (changed : visibleSchedule new ≠ visibleSchedule old) :
    ¬ boundJoined p new := fun admitted =>
      changed (manifestsAgree p new old admitted.1 frozen)

theorem exactSourceIsInhabited : boundJoined publishedPremise capWorld := by
  exact ⟨⟨by decide, rfl, rfl⟩, oneJointInitialWorld⟩

def underloadRow (l : Lease) : Lease :=
  if l.exactId = 402 then {l with quantity := some ⟨20,true,2⟩} else l

def substituted : W :=
  {capWorld with
    sourceJournal := capWorld.sourceJournal.map underloadRow
    submitted := capWorld.submitted.map underloadRow}

theorem sameKeysAndFrameDoNotProveManifest :
    definitionBinding substituted = true ∧
      visibleInitialSchedule substituted = visibleInitialSchedule capWorld ∧
      (visibleSchedule substituted).map (fun row => row.exactId) =
        (visibleSchedule capWorld).map (fun row => row.exactId) ∧
      (assuranceFrame substituted).view.overlayToken = (assuranceFrame capWorld).view.overlayToken ∧
      visibleSchedule substituted ≠ visibleSchedule capWorld := by decide

theorem candidateCannotReplaceTheFrozenManifest :
    ¬ boundJoined publishedPremise substituted :=
  changedPayloadNotBound publishedPremise capWorld substituted exactSourceIsInhabited.1 (by decide)

theorem laterInvisibleRowsKeepTheManifest (old : W) (later : LeaseList)
    (notVisible : ∀ l ∈ later, UIF.GreenfieldCapacity.Prospective.visible old.frame l = false) :
    visibleSchedule {old with sourceJournal := old.sourceJournal ++ later} = visibleSchedule old := by
  have empty : later.filter (UIF.GreenfieldCapacity.Prospective.visible old.frame) = [] := by
    apply List.filter_eq_nil_iff.mpr
    intro l hl
    simp [notVisible l hl]
  simp [visibleSchedule, UIF.GreenfieldCapacity.Prospective.expected, List.filter_append, empty]

#print axioms manifestsAgree
#print axioms changedPayloadNotBound
#print axioms exactSourceIsInhabited
#print axioms sameKeysAndFrameDoNotProveManifest
#print axioms candidateCannotReplaceTheFrozenManifest
#print axioms laterInvisibleRowsKeepTheManifest
end UIF.ExactJoinedManifest
