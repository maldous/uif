import DisclosureAggregate

/- Supplemental exact finite population custody and D03 separately entitled
   detailed projection; no operational authority, presentation schema or
   generic transcript theorem. All witnesses use synthetic records. -/
namespace UIF.DisclosureBundleReview
open UIF.DisclosureAggregate

structure CertifiedClass (admissible : State → Prop) where
  -- Created from the trusted catalogue/authority boundary, never from an
  -- offered release. Proving that boundary is outside this finite model.
  selected : List State
  complete : ∀ s, admissible s ↔ s ∈ selected
  authority : TrustedBundle

def closedPublish {admissible : State → Prop}
    (fixedShape : Nat) (trust : Option (CertifiedClass admissible))
    (offer : Bundle) (s : State) : Common :=
  match trust with
  | none => ⟨s.decisionStatus,List.replicate fixedShape .withheld,.withheld,.withheld,true⟩
  | some p => if p.authority.publicSlots = fixedShape then publish p.selected p.authority offer s
    else ⟨s.decisionStatus,List.replicate fixedShape .withheld,.withheld,.withheld,true⟩

theorem completeBoundaryRefines (admissible : State → Prop) (fixedShape : Nat)
    (trust : Option (CertifiedClass admissible)) (offer : Bundle) :
    Refines admissible approvedBasis (closedPublish fixedShape trust offer) := by
  intro x y hx hy same
  have status : x.decisionStatus = y.decisionStatus := congrArg Prod.fst same
  cases trust with
  | none => simp [closedPublish,status]
  | some p =>
    by_cases h : p.authority.publicSlots = fixedShape
    · simpa [closedPublish,h] using publicationRefinesApproved
        p.selected p.authority offer x y ((p.complete x).mp hx) ((p.complete y).mp hy) same
    · simp [closedPublish,h,status]

theorem noCompleteClassNoRelease (admissible : State → Prop) (n : Nat) (o : Bundle) (s : State) :
    (closedPublish (admissible := admissible) n none o s).results = List.replicate n .withheld := rfl

-- Two individually reviewed projections compose only if "reviewed" means
-- refinement of the very same complete independently approved information.
theorem sameBasisComposition {S A B C : Type} (admissible : S → Prop)
    (basis : S → A) (one : S → B) (two : S → C) :
    Refines admissible basis (fun x => (one x,two x)) ↔
      Refines admissible basis one ∧ Refines admissible basis two := by
  constructor
  · intro h
    exact ⟨fun x y hx hy hs => congrArg Prod.fst (h x y hx hy hs),
      fun x y hx hy hs => congrArg Prod.snd (h x y hx hy hs)⟩
  · rintro ⟨h1,h2⟩ x y hx hy hs
    change (one x,two x) = (one y,two y)
    rw [h1 x y hx hy hs,h2 x y hx hy hs]

theorem untrustedSubpopulationCanMaskExcess :
    approve [onlySides] exactButExcessive extraPair = true ∧
    approve combinedClass exactButExcessive extraPair = false := by decide

def namedIdentity (s : State) : Bool := s.confidential.any (fun c => decide (c.key = 1))

theorem aggregateMayInherentlyRevealOnRestrictedClass :
    ∀ x y : State, x ∈ [noneCase,oneAlpha] → y ∈ [noneCase,oneAlpha] →
      approvedBasis x = approvedBasis y → namedIdentity x = namedIdentity y := by
  intro x y hx hy hs
  simp only [List.mem_cons,List.not_mem_nil,or_false] at hx hy
  rcases hx with h | h <;> rcases hy with k | k <;> subst x <;> subst y
  · rfl
  · exact False.elim ((by decide : approvedBasis noneCase ≠ approvedBasis oneAlpha) hs)
  · exact False.elim ((by decide : approvedBasis oneAlpha ≠ approvedBasis noneCase) hs)
  · rfl

structure DirectPermit where
  frame : Frame
  independentlySelectedKeys : List Nat
  closed : Bool
  existence : Decision
  identity : Decision
  payload : Decision
  deriving DecidableEq

inductive Details where
  | withheld
  | explicitlyKnown (caseIdAndPermittedPayload : List (Nat × Nat))
  deriving DecidableEq

def releaseDetails (trusted : DirectPermit) (want : Frame) (s : State) : Details :=
  if trusted.frame = want ∧ trusted.closed = true ∧ trusted.existence = .permit ∧
      trusted.identity = .permit ∧ trusted.payload = .permit then
    .explicitlyKnown ((s.confidential.filter (fun c =>
      decide (c.key ∈ trusted.independentlySelectedKeys))).map (fun c => (c.key,c.privateDetail)))
  else .withheld

theorem countAuthorityCannotMintPayload (d : DirectPermit) (want : Frame) (s : State)
    (bad : d.payload ≠ .permit) : releaseDetails d want s = .withheld := by
  simp [releaseDetails,bad]

structure Detailed where
  headlineStatus : Stage
  aggregateCells : List SlotValue
  caseData : Details
  filteredNotice : Bool
  deriving DecidableEq

def detailed (p : List State) (trusted : TrustedBundle) (o : Bundle)
    (permission : DirectPermit) (s : State) : Detailed :=
  let c := publish p trusted o s
  ⟨c.status,c.results,releaseDetails permission o.frame s,c.fixedFilteredNotice⟩

def detailFrame : Frame := {selectedFrame with observer := ref 1 42}
def detailCountKey : DerivedKey := {countKey with frame := detailFrame}
def detailCountBundle : Bundle := ⟨detailFrame,[detailCountKey]⟩
def allowedDetailedCount : TrustedBundle :=
  ⟨detailCountBundle,.permit,true,[detailCountKey],1⟩
def separateDetails : DirectPermit := ⟨detailFrame,[1],true,.permit,.permit,.permit⟩

theorem separatelyEntitledDetailAndExecutiveAgreeOnlyOnSharedMeaning :
    (human (publish admittedStates pinnedCount authorisedCount oneAlpha)).headlineStatus =
      (detailed admittedStates allowedDetailedCount detailCountBundle separateDetails oneAlpha).headlineStatus ∧
    (human (publish admittedStates pinnedCount authorisedCount oneAlpha)).aggregateCells =
      (detailed admittedStates allowedDetailedCount detailCountBundle separateDetails oneAlpha).aggregateCells ∧
    (detailed admittedStates allowedDetailedCount detailCountBundle separateDetails oneAlpha).caseData =
      .explicitlyKnown [(1,11)] ∧
    (detailed admittedStates pinnedCount authorisedCount separateDetails oneAlpha).caseData = .withheld := by
  decide

theorem filteredDetailCannotDistinguishHiddenRecords :
    detailed admittedStates pinnedCount authorisedCount separateDetails oneAlpha =
      detailed admittedStates pinnedCount authorisedCount separateDetails oneBeta := by decide

theorem pairDeterminesDesignatedFactInFiniteClass :
    ∀ x y : State, x ∈ combinedClass → y ∈ combinedClass →
      results extraPair x = results extraPair y → withheldOverlap x = withheldOverlap y := by
  intro x y hx hy hs
  simp only [combinedClass,List.mem_cons,List.not_mem_nil,or_false] at hx hy
  rcases hx with hx | hx | hx <;> rcases hy with hy | hy | hy <;> subst x <;> subst y
  all_goals revert hs; decide

#print axioms completeBoundaryRefines
#print axioms noCompleteClassNoRelease
#print axioms sameBasisComposition
#print axioms untrustedSubpopulationCanMaskExcess
#print axioms aggregateMayInherentlyRevealOnRestrictedClass
#print axioms countAuthorityCannotMintPayload
#print axioms separatelyEntitledDetailAndExecutiveAgreeOnlyOnSharedMeaning
#print axioms filteredDetailCannotDistinguishHiddenRecords
#print axioms pairDeterminesDesignatedFactInFiniteClass
end UIF.DisclosureBundleReview
