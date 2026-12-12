import Std

/- RC4.2 C51 / P0-DISC-001 D01–D03, NDR-112 and NDR-128.
   Scoped mathematical interpretation, with protected independently fixed
   authority and admissible population. The code is not an authorization
   implementation or an observation of any real policy or record. -/
namespace UIF.DisclosureAggregate

def Refines {S A B : Type} (admissible : S → Prop)
    (approved : S → A) (published : S → B) : Prop :=
  ∀ x y, admissible x → admissible y → approved x = approved y → published x = published y

def census {S A B : Type} [DecidableEq A] [DecidableEq B]
    (independent : List S) (approved : S → A) (published : S → B) : Bool :=
  independent.all (fun x => independent.all (fun y =>
    if approved x = approved y then decide (published x = published y) else true))

theorem censusExact {S A B : Type} [DecidableEq A] [DecidableEq B]
    (independent : List S) (approved : S → A) (published : S → B) :
    census independent approved published = true ↔
      Refines (fun s => s ∈ independent) approved published := by
  constructor
  · intro hc x y hx hy same
    have h1 := List.all_eq_true.mp hc x hx
    have h2 := List.all_eq_true.mp h1 y hy
    simpa [same] using h2
  · intro h
    apply List.all_eq_true.mpr
    intro x hx
    apply List.all_eq_true.mpr
    intro y hy
    by_cases same : approved x = approved y
    · simp [same,h x y hx hy same]
    · simp [same]

theorem independentCompleteClass {S A B : Type} [DecidableEq A] [DecidableEq B]
    (independent : List S) (admissible : S → Prop)
    (complete : ∀ x, admissible x ↔ x ∈ independent)
    (approved : S → A) (published : S → B) :
    census independent approved published = true ↔ Refines admissible approved published := by
  rw [censusExact]
  unfold Refines
  simp only [complete]

theorem forbiddenDistinctionRejects {S A B : Type} [DecidableEq A] [DecidableEq B]
    (independent : List S) (approved : S → A) (published : S → B)
    (x y : S) (hx : x ∈ independent) (hy : y ∈ independent)
    (same : approved x = approved y) (different : published x ≠ published y) :
    census independent approved published = false := by
  apply Bool.eq_false_iff.mpr
  intro h
  exact different ((censusExact independent approved published).mp h x y hx hy same)

-- C51 exact structural tokens, not hashes, locators or implicitly global names.
structure Exact where
  namespaceId : Nat
  kind : Nat
  logical : Nat
  revision : Nat
  deriving DecidableEq, Repr

structure Cut where
  journal : Exact
  watermark : Nat
  knownAt : Int
  validAt : Int
  -- Private exact overlay pin, never emitted with a public result.
  sealedOverlay : Exact
  deriving DecidableEq, Repr

structure Frame where
  observer : Exact
  action : Exact
  sourceScope : Exact
  destinationScope : Exact
  decision : Exact
  baseline : Exact
  context : Exact
  cut : Cut
  deriving DecidableEq, Repr

inductive Group where | allCases | leftCohort | rightCohort
  deriving DecidableEq, Repr
inductive Expr where | count (group : Group)
  deriving DecidableEq, Repr

structure DerivedKey where
  frame : Frame
  expressionId : Exact
  expression : Expr
  languageProfile : Exact
  -- This pins the complete scoped input declaration (not emitted records).
  inputPins : List Exact
  resultDomain : Exact
  deriving DecidableEq, Repr

structure Bundle where
  frame : Frame
  orderedKeys : List DerivedKey
  deriving DecidableEq, Repr

inductive Decision where | permit | deny | unknown | conflict | incomplete | missing
  deriving DecidableEq, Repr

structure TrustedBundle where
  manifest : Bundle
  decision : Decision
  policyClosed : Bool
  permittedExact : List DerivedKey
  -- Externally fixed slot budget, not the internal result cardinality.
  publicSlots : Nat
  deriving DecidableEq, Repr

def bindingOK (trusted : TrustedBundle) (offer : Bundle) : Bool :=
  decide (trusted.decision = .permit ∧ trusted.policyClosed = true ∧
    offer = trusted.manifest ∧ offer.orderedKeys.Nodup ∧
    offer.orderedKeys.length = trusted.publicSlots) &&
  offer.orderedKeys.all (fun k => decide (k.frame = offer.frame ∧ k ∈ trusted.permittedExact))

theorem qualifiedPinsExact (t : TrustedBundle) (o : Bundle)
    (h : bindingOK t o = true) :
    t.decision = .permit ∧ t.policyClosed = true ∧ o = t.manifest := by
  have ha := of_decide_eq_true (Bool.and_eq_true_iff.mp h).1
  exact ⟨ha.1,ha.2.1,ha.2.2.1⟩

theorem invalidPermitNeverBinds (t : TrustedBundle) (o : Bundle)
    (bad : t.decision ≠ .permit) : bindingOK t o = false := by
  apply Bool.eq_false_iff.mpr
  exact fun h => bad (qualifiedPinsExact t o h).1

theorem matchWholeManifest (t : TrustedBundle) (o : Bundle)
    (bad : o ≠ t.manifest) : bindingOK t o = false := by
  apply Bool.eq_false_iff.mpr
  exact fun h => bad (qualifiedPinsExact t o h).2.2

inductive Stage where | partialResult | approvedToProceed | proved
  deriving DecidableEq, Repr
structure Case where
  key : Nat
  privateDetail : Nat
  leftCohort : Bool
  rightCohort : Bool
  deriving DecidableEq, Repr
structure State where
  decisionStatus : Stage
  confidential : List Case
  deriving DecidableEq, Repr

def inGroup (g : Group) (c : Case) : Bool :=
  match g with
  | .allCases => true
  | .leftCohort => c.leftCohort
  | .rightCohort => c.rightCohort

def evaluate (s : State) : Expr → Nat
  | .count g => (s.confidential.filter (inGroup g)).length

def results (o : Bundle) (s : State) : List Nat :=
  o.orderedKeys.map (fun k => evaluate s k.expression)

-- Chosen exact policy: permit this one aggregate plus already public status.
-- Authenticated selection of such a basis is external to this model.
def approvedBasis (s : State) : Stage × Nat := (s.decisionStatus,evaluate s (.count .allCases))

inductive SlotValue where | withheld | known (n : Nat)
  deriving DecidableEq, Repr
structure Common where
  status : Stage
  results : List SlotValue
  caseIdentity : SlotValue
  caseDetails : SlotValue
  fixedFilteredNotice : Bool
  deriving DecidableEq, Repr

def approve (admissible : List State) (t : TrustedBundle) (o : Bundle) : Bool :=
  bindingOK t o && census admissible approvedBasis (results o)

def publish (admissible : List State) (t : TrustedBundle) (o : Bundle) (s : State) : Common :=
  ⟨s.decisionStatus,
    if approve admissible t o then (results o s).map .known
    else List.replicate t.publicSlots .withheld,
    .withheld,.withheld,true⟩

theorem publicationRefinesApproved (independent : List State) (t : TrustedBundle)
    (o : Bundle) (x y : State) (hx : x ∈ independent) (hy : y ∈ independent)
    (same : approvedBasis x = approvedBasis y) :
    publish independent t o x = publish independent t o y := by
  have status := congrArg Prod.fst same
  change x.decisionStatus = y.decisionStatus at status
  cases ha : approve independent t o with
  | false => simp [publish,ha,status]
  | true =>
    have hc := (Bool.and_eq_true_iff.mp ha).2
    have hr := (censusExact independent approvedBasis (results o)).mp hc x y hx hy same
    simp [publish,ha,status,hr]

theorem fixedPublicSlotCount (independent : List State) (t : TrustedBundle)
    (o : Bundle) (s : State) : (publish independent t o s).results.length = t.publicSlots := by
  cases ha : approve independent t o with
  | false => simp [publish,ha]
  | true =>
    have h1 := (Bool.and_eq_true_iff.mp ha).1
    have h2 := (Bool.and_eq_true_iff.mp h1).1
    have h3 := of_decide_eq_true h2
    simp [publish,ha,results,h3.2.2.2.2]

theorem deniedBundleDoesNotInspectHigh (independent : List State) (t : TrustedBundle)
    (o : Bundle) (x y : State) (sameStatus : x.decisionStatus = y.decisionStatus)
    (bad : t.decision ≠ .permit) : publish independent t o x = publish independent t o y := by
  have hb := invalidPermitNeverBinds t o bad
  simp [publish,approve,hb,sameStatus]

-- Synthetic case geometry, deliberately independent of real systems/data.
def ref (k n : Nat) : Exact := ⟨1,k,n,1⟩
def selectedCut : Cut := ⟨ref 7 1,16,2,4,ref 8 9⟩
def selectedFrame : Frame :=
  ⟨ref 1 1,ref 2 1,ref 3 1,ref 3 2,ref 4 8,ref 5 2,ref 6 1,selectedCut⟩
def exactRequest (n : Nat) (g : Group) : DerivedKey :=
  ⟨selectedFrame,ref 9 n,.count g,ref 10 1,[ref 11 1],ref 12 1⟩
def countKey : DerivedKey := exactRequest 1 .allCases
def leftKey : DerivedKey := exactRequest 2 .leftCohort
def rightKey : DerivedKey := exactRequest 3 .rightCohort

def authorisedCount : Bundle := ⟨selectedFrame,[countKey]⟩
def pinnedCount : TrustedBundle := ⟨authorisedCount,.permit,true,[countKey],1⟩

def noneCase : State := ⟨.partialResult,[]⟩
def alpha : Case := ⟨1,11,true,false⟩
def beta : Case := ⟨2,22,false,true⟩
def overlap : Case := ⟨3,33,true,true⟩
def oneAlpha : State := ⟨.partialResult,[alpha]⟩
def oneBeta : State := ⟨.partialResult,[beta]⟩
def admittedStates : List State := [noneCase,oneAlpha,oneBeta]

theorem d01WithheldNotAbsent :
    publish admittedStates {pinnedCount with decision := .deny} authorisedCount noneCase =
      publish admittedStates {pinnedCount with decision := .deny} authorisedCount oneAlpha ∧
    (publish admittedStates {pinnedCount with decision := .deny} authorisedCount oneAlpha).results =
      [.withheld] := by decide

theorem d02CountCanVaryWithoutRawRelease :
    (publish admittedStates pinnedCount authorisedCount noneCase).results = [.known 0] ∧
    (publish admittedStates pinnedCount authorisedCount oneAlpha).results = [.known 1] ∧
    publish admittedStates pinnedCount authorisedCount oneAlpha =
      publish admittedStates pinnedCount authorisedCount oneBeta ∧
    oneAlpha.confidential ≠ oneBeta.confidential ∧
    (publish admittedStates pinnedCount authorisedCount oneAlpha).caseIdentity = .withheld ∧
    (publish admittedStates pinnedCount authorisedCount oneAlpha).caseDetails = .withheld := by decide

theorem wrongObserverActionScopeDecisionRejected :
    let o := authorisedCount
    bindingOK pinnedCount {o with frame := {o.frame with observer := ref 1 2}} = false ∧
    bindingOK pinnedCount {o with frame := {o.frame with action := ref 2 2}} = false ∧
    bindingOK pinnedCount {o with frame := {o.frame with sourceScope := ref 3 5}} = false ∧
    bindingOK pinnedCount {o with frame := {o.frame with destinationScope := ref 3 5}} = false ∧
    bindingOK pinnedCount {o with frame := {o.frame with decision := ref 4 9}} = false := by decide

theorem wrongExprProfileInputsOrCutRejected :
    let o := authorisedCount
    bindingOK pinnedCount {o with orderedKeys := [{countKey with expression := .count .leftCohort}]} = false ∧
    bindingOK pinnedCount {o with orderedKeys := [{countKey with languageProfile := ref 10 9}]} = false ∧
    bindingOK pinnedCount {o with orderedKeys := [{countKey with inputPins := [ref 11 9]}]} = false ∧
    bindingOK pinnedCount {o with frame := {o.frame with cut := {selectedCut with watermark := 17}}} = false := by decide

theorem unclosedUncertainOrDuplicateBundleWithholds :
    bindingOK {pinnedCount with policyClosed := false} authorisedCount = false ∧
    bindingOK {pinnedCount with decision := .unknown} authorisedCount = false ∧
    bindingOK {pinnedCount with decision := .conflict} authorisedCount = false ∧
    bindingOK {pinnedCount with decision := .incomplete} authorisedCount = false ∧
    bindingOK {pinnedCount with decision := .missing} authorisedCount = false ∧
    bindingOK pinnedCount {authorisedCount with orderedKeys := [countKey,countKey]} = false := by decide

-- All three states agree on independently allowed total and decision status.
-- A single coarse cohort observation does not determine the overlap bit in
-- this class; the joint output does, so local ambiguity checks are insufficient.
def onlySides : State := ⟨.partialResult,[alpha,beta]⟩
def overlapRight : State := ⟨.partialResult,[overlap,beta]⟩
def overlapLeft : State := ⟨.partialResult,[overlap,alpha]⟩
def combinedClass : List State := [onlySides,overlapRight,overlapLeft]
def withheldOverlap (s : State) : Bool := s.confidential.any (fun c => c.leftCohort && c.rightCohort)
def extraPair : Bundle := ⟨selectedFrame,[leftKey,rightKey]⟩
def exactButExcessive : TrustedBundle := ⟨extraPair,.permit,true,[leftKey,rightKey],2⟩

theorem eachViewAmbiguousInIsolation :
    evaluate onlySides (.count .leftCohort) = evaluate overlapRight (.count .leftCohort) ∧
    evaluate onlySides (.count .rightCohort) = evaluate overlapLeft (.count .rightCohort) ∧
    withheldOverlap onlySides ≠ withheldOverlap overlapRight ∧
    withheldOverlap onlySides ≠ withheldOverlap overlapLeft := by decide

theorem pairAddsWithheldDistinction :
    approvedBasis onlySides = approvedBasis overlapRight ∧
    results extraPair onlySides ≠ results extraPair overlapRight := by decide

theorem jointExactRequestStillRejected :
    bindingOK exactButExcessive extraPair = true ∧
    approve combinedClass exactButExcessive extraPair = false ∧
    (publish combinedClass exactButExcessive extraPair overlapRight).results = [.withheld,.withheld] := by decide

structure Executive where
  headlineStatus : Stage
  aggregateCells : List SlotValue
  fixedFilteredNotice : Bool
  deriving DecidableEq, Repr
structure Machine where
  exactStatus : Stage
  aggregateValues : List SlotValue
  privateIdentity : SlotValue
  privateDetails : SlotValue
  deriving DecidableEq, Repr

def human (c : Common) : Executive := ⟨c.status,c.results,c.fixedFilteredNotice⟩
def machine (c : Common) : Machine := ⟨c.status,c.results,c.caseIdentity,c.caseDetails⟩

theorem d03CommonMeaningPreserved (p : List State) (t : TrustedBundle) (o : Bundle) (s : State) :
    (human (publish p t o s)).headlineStatus = s.decisionStatus ∧
    (machine (publish p t o s)).exactStatus = s.decisionStatus ∧
    (human (publish p t o s)).aggregateCells = (machine (publish p t o s)).aggregateValues := by
  exact ⟨rfl,rfl,rfl⟩

theorem statusDimensionsNotPromoted :
    (human (publish admittedStates pinnedCount authorisedCount oneAlpha)).headlineStatus ≠ .proved ∧
    (machine (publish admittedStates pinnedCount authorisedCount
        {oneAlpha with decisionStatus := .approvedToProceed})).exactStatus ≠ .proved := by decide

#print axioms censusExact
#print axioms independentCompleteClass
#print axioms forbiddenDistinctionRejects
#print axioms qualifiedPinsExact
#print axioms invalidPermitNeverBinds
#print axioms matchWholeManifest
#print axioms publicationRefinesApproved
#print axioms fixedPublicSlotCount
#print axioms deniedBundleDoesNotInspectHigh
#print axioms d01WithheldNotAbsent
#print axioms d02CountCanVaryWithoutRawRelease
#print axioms wrongObserverActionScopeDecisionRejected
#print axioms wrongExprProfileInputsOrCutRejected
#print axioms unclosedUncertainOrDuplicateBundleWithholds
#print axioms eachViewAmbiguousInIsolation
#print axioms pairAddsWithheldDistinction
#print axioms jointExactRequestStillRejected
#print axioms d03CommonMeaningPreserved
#print axioms statusDimensionsNotPromoted
end UIF.DisclosureAggregate
