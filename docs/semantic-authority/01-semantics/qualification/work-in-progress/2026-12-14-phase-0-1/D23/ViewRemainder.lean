import Refinement
namespace UIF.ViewRemainder
open Shared ApprovedViews
set_option autoImplicit false

structure Measure where
  amount : Int
  unit : String
  atTime : Int
  deriving DecidableEq
structure Item where
  revision : Key
  effective : Int
  amounts : List Measure
  text : String
  deriving DecidableEq
structure Seal where
  selection : Watermark.Pin
  index : Population.Index
  edition : Key
  grant : Gov.Grant
  first : Nat
  stop : Nat
  recorded : Nat
  -- Independent content commitment. Exact values keep multiplicity.
  inventory : List Item
  deriving DecidableEq
structure Register where
  held : Seal
  edition : Key
  entries : List Item
  deriving DecidableEq

def valid (a : Spine.Trial) (r : Register) : Prop :=
  let f := Spine.cut a
  r.held.selection = a.file.pin ∧ r.held.index = a.file.index ∧
  r.held.grant = a.file.model.gov.grant ∧ r.held.grant = Gov.grantAt f ∧
  f.actor ≠ f.assessor ∧ f.prior ≠ f.target ∧
  r.held.first ≤ f.valid ∧ f.valid < r.held.stop ∧ r.held.recorded ≤ f.known ∧
  r.edition = r.held.edition ∧ r.entries = r.held.inventory

instance (a : Spine.Trial) (r : Register) : Decidable (valid a r) := by
  unfold valid; dsimp only; infer_instance

def amount (x : Measure) : Quantity := ⟨x.amount,x.unit,x.atTime⟩
def unAmount (x : Quantity) : Measure := ⟨x.value,x.unitCode,x.effectiveAt⟩
def entry (i : Item) : ReviewEntry :=
  ⟨⟨i.revision.ns,i.revision.subject,i.revision.rev⟩,
    i.effective,i.amounts.map amount,i.text⟩
def readEntry (e : ReviewEntry) : Item :=
  ⟨⟨e.reference.owner,e.reference.logicalId,e.reference.revision⟩,
    e.effectiveAt,e.quantities.map unAmount,e.statement⟩

-- The raw projection is only interpreted under valid. Failure to obtain a
-- current seal gives no list at the checked interface, never a certified zero.
def residuals (_a : Spine.Trial) (r : Register) : List ReviewEntry :=
  r.entries.map entry
def selected (a : Spine.Trial) (r : Register) : Option (List ReviewEntry) :=
  if valid a r then some (residuals a r) else none

theorem inverse (xs : List Item) : (xs.map entry).map readEntry = xs := by
  have h (i : Item) : readEntry (entry i) = i := by
    have q : unAmount ∘ amount = id := by funext x; rfl
    simp [readEntry,entry,List.map_map,q]
  simp only [List.map_map,show readEntry ∘ entry = id from funext h,List.map_id_fun,id_eq]

theorem roundTrip (a : Spine.Trial) (r : Register) (ok : valid a r) :
    (residuals a r).map readEntry = r.held.inventory :=
  (inverse r.entries).trans ok.2.2.2.2.2.2.2.2.2.2

theorem correspondence (a : Spine.Trial) (r : Register) (xs : List ReviewEntry) :
    selected a r = some xs ↔ valid a r ∧ xs = r.held.inventory.map entry := by
  by_cases ok : valid a r
  · simp [selected,ok,residuals,ok.2.2.2.2.2.2.2.2.2.2,eq_comm]
  · simp [selected,ok]

theorem positions (a : Spine.Trial) (r : Register) (ok : valid a r) (n : Nat) :
    (residuals a r)[n]?.map readEntry = r.held.inventory[n]? := by
  rw [← roundTrip a r ok,List.getElem?_map]

theorem absence (a : Spine.Trial) (r : Register) :
    selected a r = some [] ↔ valid a r ∧ r.held.inventory = [] := by
  rw [correspondence]
  simp [eq_comm]

theorem rendered (a : Spine.Trial) (r : Register) (ok : valid a r) (facts : ReviewFacts)
    (linked : facts.residuals = residuals a r) :
    (recoverReview (explainReview facts)).map (fun f => f.residuals.map readEntry) =
      some r.held.inventory := by
  rw [reviewerRoundTrip]
  exact congrArg some ((congrArg (List.map readEntry) linked).trans (roundTrip _ _ ok))

def x : Item := ⟨⟨1,310,2⟩,11,[⟨2,"hour",10⟩,⟨2,"hour",10⟩,⟨1,"hour",11⟩],
  "Outstanding review time"⟩
def y : Item := ⟨⟨1,311,1⟩,12,[⟨125,"AUD",12⟩],"Unreconciled amount"⟩
def sample : Register :=
  ⟨⟨Spine.sample.file.pin,Spine.sample.file.index,⟨1,309,7⟩,Gov.grantAt frame,
      10,20,14,[x,y,x]⟩,⟨1,309,7⟩,[x,y,x]⟩
theorem live : valid Spine.sample sample := by unfold valid; decide +kernel
def emptyRecord : Register :=
  ⟨{sample.held with edition := ⟨1,309,8⟩,inventory := []},⟨1,309,8⟩,[]⟩
theorem independent :
    Crosswalk.check Spine.sample = true ∧
    selected Spine.sample sample = some [entry x,entry y,entry x] ∧
    selected Spine.sample emptyRecord = some [] :=
  ⟨Crosswalk.live,by decide +kernel⟩

theorem noAutomaticAbsence :
    ¬∀ a r, Crosswalk.check a = true → valid a r → residuals a r = [] := by
  intro derive
  exact (by decide : residuals Spine.sample sample ≠ []) (derive _ _ Crosswalk.live live)

def tryRows (xs : List Item) := selected Spine.sample {sample with entries := xs}
def trySeal (s : Seal) := selected Spine.sample {sample with held := s}
theorem controls :
    tryRows [] = none ∧ tryRows [x,y] = none ∧ tryRows [y,x,x] = none ∧
    tryRows [{x with amounts := x.amounts.reverse},y,x] = none ∧
    tryRows [x,{y with amounts := [⟨125,"EUR",12⟩]},x] = none ∧
    tryRows [x,{y with revision := {y.revision with rev := 2}},x] = none ∧
    trySeal {sample.held with edition := {sample.edition with rev := 8}} = none ∧
    trySeal {sample.held with grant := {sample.held.grant with issuer := frame.target}} = none ∧
    trySeal {sample.held with grant := {sample.held.grant with scope := 4}} = none ∧
    trySeal {sample.held with stop := frame.valid} = none ∧
    trySeal {sample.held with recorded := frame.known + 1} = none ∧
    trySeal {sample.held with selection := {sample.held.selection with cut :=
      {frame with known := 14}}} = none := by decide +kernel
end UIF.ViewRemainder
#print axioms UIF.ViewRemainder.inverse
#print axioms UIF.ViewRemainder.roundTrip
#print axioms UIF.ViewRemainder.correspondence
#print axioms UIF.ViewRemainder.positions
#print axioms UIF.ViewRemainder.absence
#print axioms UIF.ViewRemainder.rendered
#print axioms UIF.ViewRemainder.live
#print axioms UIF.ViewRemainder.independent
#print axioms UIF.ViewRemainder.noAutomaticAbsence
#print axioms UIF.ViewRemainder.controls
