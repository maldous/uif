import C51Authority
import C51DetailedViewProjection

/- Scoped join: connect the derived direct authority gate to both checked
view projections. Explicit aggregate release is deliberately empty here.
This is not an admission or an implementation of either view. -/
namespace UIF.C51DirectViewBridge
open UIF.DisclosureDenotation UIF.C51DetailedViewProjection

abbrev Authority := UIF.C51Authority.Env
abbrev Submission := UIF.C51Authority.Submission

def selected (env : Authority) (submit : Request → Submission) : SelectedRelease :=
  ⟨UIF.C51Authority.gate env submit, []⟩

def humanReadback (h : HumanView) : Option (List Observation) :=
  (h.rows.mapM humanMeaning).map (List.map (fun cell => modelMeaning cell.meaning))

def machineReadback (m : MachineView) : Option (List Observation) :=
  (m.records.mapM machineMeaning).map (List.map (fun cell => modelMeaning cell.meaning))

theorem authorisedDirectViewsReadBack (p : Inventory) (env : Authority)
    (submit : Request → Submission) (s : State) (h : HumanView) (m : MachineView)
    (ok : verify p (selected env submit) s h m = true) :
    let observed := observeAll (UIF.C51Authority.gate env submit) (fun _ => False)
      (p.cells.map PublicSlot.internal) s
    humanReadback h = some observed ∧ machineReadback m = some observed := by
  simpa [humanReadback,machineReadback,selected] using
    bothViewsReadBackExactModelObservations p (selected env submit) s h m ok

theorem authorityAndViewsComposeForDirectDisclosure (p : Inventory) (env : Authority)
    (submit : Request → Submission) (x y : State) (xh yh : HumanView) (xm ym : MachineView)
    (low : LowEq (UIF.C51Authority.gate env submit) (fun _ => False) x y)
    (okX : verify p (selected env submit) x xh xm = true)
    (okY : verify p (selected env submit) y yh ym = true) :
    (humanReadback xh, machineReadback xm) = (humanReadback yh, machineReadback ym) := by
  obtain ⟨hx,mx⟩ := authorisedDirectViewsReadBack p env submit x xh xm okX
  obtain ⟨hy,my⟩ := authorisedDirectViewsReadBack p env submit y yh ym okY
  rw [hx,mx,hy,my,interfaceNoninterference low]

#print axioms authorisedDirectViewsReadBack
#print axioms authorityAndViewsComposeForDirectDisclosure
end UIF.C51DirectViewBridge
