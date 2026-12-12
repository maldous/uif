import DisclosureDenotation

/- Information entailment for the entire fixed observer interface, not just
   a preselected facet dependency graph. The admissible state population is
   independently supplied. Actual catalogue observation functions and trust
   authenticity still require correspondence. -/
namespace UIF.DisclosureInformation
open UIF.DisclosureDenotation

def Determines {A B : Type} (admissible : State → Prop)
    (information : State → A) (fact : State → B) : Prop :=
  ∀ x y, admissible x → admissible y → information x = information y → fact x = fact y

def LowDetermines {B : Type} (admissible : State → Prop)
    (trusted : Request → Gate) (declass : DerivedRequest → Prop) (fact : State → B) : Prop :=
  ∀ x y, admissible x → admissible y → LowEq trusted declass x y → fact x = fact y

-- Every functionally entailed fact of the WHOLE public interface is already
-- entailed by independently permitted inputs and exact authorized releases.
-- This handles simultaneous outputs and arbitrary combinations of metadata.
theorem jointInformationBound {B : Type} (admissible : State → Prop)
    (trusted : Request → Gate) (declass : DerivedRequest → Prop)
    (slots : List Slot) (fact : State → B)
    (inferred : Determines admissible (observeAll trusted declass slots) fact) :
    LowDetermines admissible trusted declass fact := by
  intro x y hx hy low
  exact inferred x y hx hy (interfaceNoninterference low slots)

-- A hidden distinction is not reconstructible when an admissible pair
-- differs on it but agrees on all independently permitted information.
theorem hiddenDistinctionNotDetermined {B : Type} (admissible : State → Prop)
    (trusted : Request → Gate) (declass : DerivedRequest → Prop)
    (slots : List Slot) (fact : State → B)
    (x y : State) (hx : admissible x) (hy : admissible y)
    (low : LowEq trusted declass x y) (different : fact x ≠ fact y) :
    ¬ Determines admissible (observeAll trusted declass slots) fact := by
  intro inferred
  exact different (jointInformationBound admissible trusted declass slots fact inferred x y hx hy low)

-- All postprocessing that reads only published outputs (including an
-- audit summary or projection) inherits noninterference.
theorem publicPostprocessingNoninterference {B : Type}
    (trusted : Request → Gate) (declass : DerivedRequest → Prop) (slots : List Slot)
    (post : List Observation → B) (x y : State) (low : LowEq trusted declass x y) :
    post (observeAll trusted declass slots x) = post (observeAll trusted declass slots y) :=
  congrArg post (interfaceNoninterference low slots)

-- The observer interface must be independently fixed, not determined by
-- hidden record existence; otherwise even output count may disclose.
def denyAll (_r : Request) : Gate :=
  ⟨false,false,false,false,false,false,false⟩

theorem denyAllNoGate (r : Request) : ¬ gateOK (denyAll r) := by
  simp [gateOK,denyAll]

theorem denyAllLow (x y : State) : LowEq denyAll (fun _ => False) x y := by
  constructor
  · intro f h
    exact False.elim (denyAllNoGate (existenceRequest f) h)
  · intro r h
    exact False.elim (denyAllNoGate r h.1.1)
  · intro d h _
    exact False.elim h

def hiddenFrame : Frame := ⟨1,2,3,4,5,6,[]⟩
def hiddenPresent : State := ⟨fun _ => true,fun _ => true,fun _ => 42⟩
def hiddenAbsent : State := ⟨fun _ => false,fun _ => true,fun _ => 0⟩

theorem deniedExistenceNotDetermined :
    ¬ Determines (fun _ => True)
      (observeAll denyAll (fun _ => False) [.direct (existenceRequest hiddenFrame)])
      (fun s => presence s hiddenFrame) := by
  apply hiddenDistinctionNotDetermined _ _ _ _ _ hiddenPresent hiddenAbsent True.intro True.intro
  · exact denyAllLow _ _
  · decide

theorem fixedSlotCannotRevealPresence :
    observeAll denyAll (fun _ => False) [.direct (existenceRequest hiddenFrame)] hiddenPresent =
    observeAll denyAll (fun _ => False) [.direct (existenceRequest hiddenFrame)] hiddenAbsent :=
  interfaceNoninterference (denyAllLow _ _) _

-- Counterexample: candidate-selected slot inventory leaks existence even
-- when every actual slot is denied. Hence fixed public shape is necessary.
def candidateSlots (s : State) : List Slot :=
  if s.found hiddenFrame then [.direct (existenceRequest hiddenFrame)] else []

theorem variableSlotInventoryLeaks :
    (observeAll denyAll (fun _ => False) (candidateSlots hiddenPresent) hiddenPresent).length ≠
    (observeAll denyAll (fun _ => False) (candidateSlots hiddenAbsent) hiddenAbsent).length := by
  rw [fixedPublicShape,fixedPublicShape]
  decide

#print axioms jointInformationBound
#print axioms hiddenDistinctionNotDetermined
#print axioms publicPostprocessingNoninterference
#print axioms denyAllNoGate
#print axioms denyAllLow
#print axioms deniedExistenceNotDetermined
#print axioms fixedSlotCannotRevealPresence
#print axioms variableSlotInventoryLeaks
end UIF.DisclosureInformation
