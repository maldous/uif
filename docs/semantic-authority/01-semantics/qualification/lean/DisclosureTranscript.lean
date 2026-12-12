import DisclosureInformation

namespace UIF.DisclosureTranscript
open UIF.DisclosureDenotation UIF.DisclosureInformation

inductive Channel where
  | human | machine

structure Round where
  channel : Channel
  slots : List Slot

structure Published where
  channel : Channel
  replies : List Observation

abbrev Transcript := List Published
abbrev Strategy := Transcript → Option Round

/-- The client chooses a channel and queries using only published history.
The fuel is public. This model does not read time or hidden state for query selection. -/
noncomputable def replay (trusted : Request → Gate)
    (explicit : DerivedRequest → Prop) (choose : Strategy)
    (s : State) : Nat → Transcript → Transcript
  | 0, history => history
  | n+1, history =>
    match choose history with
    | none => history
    | some r =>
      replay trusted explicit choose s n
        (⟨r.channel, observeAll trusted explicit r.slots s⟩ :: history)

theorem adaptiveTranscriptNoninterference {trusted : Request → Gate}
    {explicit : DerivedRequest → Prop} {x y : State}
    (low : LowEq trusted explicit x y) (choose : Strategy)
    (n : Nat) (history : Transcript) :
    replay trusted explicit choose x n history =
    replay trusted explicit choose y n history := by
  induction n generalizing history with
  | zero => rfl
  | succ n ih =>
    cases h : choose history with
    | none => simp only [replay,h]
    | some r =>
      simp only [replay,h]
      rw [interfaceNoninterference low r.slots]
      exact ih _

theorem adaptiveInformationBound {B : Type} (admissible : State → Prop)
    (trusted : Request → Gate) (explicit : DerivedRequest → Prop)
    (choose : Strategy) (fuel : Nat) (history : Transcript) (fact : State → B)
    (inferred : Determines admissible
      (fun s => replay trusted explicit choose s fuel history) fact) :
    LowDetermines admissible trusted explicit fact := by
  intro x y hx hy low
  exact inferred x y hx hy (adaptiveTranscriptNoninterference low choose fuel history)

theorem hiddenFactNotLearnedAcrossViews {B : Type} (admissible : State → Prop)
    (trusted : Request → Gate) (explicit : DerivedRequest → Prop)
    (choose : Strategy) (fuel : Nat) (history : Transcript) (fact : State → B)
    (x y : State) (hx : admissible x) (hy : admissible y)
    (low : LowEq trusted explicit x y) (different : fact x ≠ fact y) :
    ¬ Determines admissible (fun s => replay trusted explicit choose s fuel history) fact := by
  intro inferred
  exact different (adaptiveInformationBound admissible trusted explicit choose fuel history fact inferred x y hx hy low)

def switchView (h : Transcript) : Option Round :=
  match h with
  | [] => some ⟨.human, [.direct (existenceRequest hiddenFrame)]⟩
  | p::_ =>
    match p.channel with
    | .human => some ⟨.machine, [.direct ⟨hiddenFrame,.cardinality⟩]⟩
    | .machine => none

theorem twoViewsCanActuallyRun :
    (replay denyAll (fun _ => False) switchView hiddenPresent 10 []).length = 2 := by
  simp [replay,switchView]

theorem twoViewsCannotConfirmHiddenCase :
    ¬ Determines (fun _ => True)
      (fun s => replay denyAll (fun _ => False) switchView s 10 [])
      (fun s => presence s hiddenFrame) := by
  apply hiddenFactNotLearnedAcrossViews _ _ _ _ _ _ _ hiddenPresent hiddenAbsent True.intro True.intro
  · exact denyAllLow _ _
  · decide

/-- Separate sufficiency checks are not a substitute for a joint release review.
Both projections can individually leave the hidden bit ambiguous while their
pair determines it. This is a synthetic two-bit model, not an implementation. -/
def firstView (p : Bool × Bool) : Bool := p.2
def secondView (p : Bool × Bool) : Bool := xor p.1 p.2

theorem firstViewAloneAmbiguous :
    ∃ x y : Bool × Bool, firstView x = firstView y ∧ x.1 ≠ y.1 := by
  exact ⟨(false,false),(true,false),by decide⟩

theorem secondViewAloneAmbiguous :
    ∃ x y : Bool × Bool, secondView x = secondView y ∧ x.1 ≠ y.1 := by
  exact ⟨(false,false),(true,true),by decide⟩

theorem combinedViewsCanDetermineHiddenBit (p : Bool × Bool) :
    xor (firstView p) (secondView p) = p.1 := by
  rcases p with ⟨a,b⟩
  cases a <;> cases b <;> decide

#print axioms adaptiveTranscriptNoninterference
#print axioms adaptiveInformationBound
#print axioms hiddenFactNotLearnedAcrossViews
#print axioms twoViewsCanActuallyRun
#print axioms twoViewsCannotConfirmHiddenCase
#print axioms firstViewAloneAmbiguous
#print axioms secondViewAloneAmbiguous
#print axioms combinedViewsCanDetermineHiddenBit
end UIF.DisclosureTranscript
