import SEM005BootstrapCataloguePins
import SEM005CatalogueProof
import SEM005FixedViewAuditControls

set_option warningAsError true

/- Prospective SEM-005 initial-only exemplar. This models feasibility and
   deductive sufficiency for the stated mathematical slice. It does not
   issue a BootstrapSeed, grant authority, assess any actual history or admit
   a baseline. The source alternatives are not issued CriterionSpecifications. -/
namespace UIF.SEM005BootstrapExemplar
open UIF.E67TypedScalar (Value)
open UIF.ValueInference (Support Status qualifies)
open UIF.LogicalWarrant (Polarity Disposition accumulate positiveExactly negativeExactly)
open UIF.E67ReferenceDenotation (Exact)
open UIF.SEM005BootstrapCataloguePins (sourceCommit catalogueBlob operatorSignatureDigest)
abbrev E60Value := UIF.LogicalWarrant.Value

structure SeedScope where
  tree : String
  catalogue : String
  operatorDigest : String
  parentName : String
  subject : Exact
  partition : Exact
  segmentFrom : Int
  segmentThrough : Int
  view : UIF.SEM005FixedViewAudit.ViewKey
  -- Synthetic local label for the prospective interpretation, not a real grant.
  interpretation : UIF.SEM005FixedViewAudit.Language
  deriving DecidableEq

def proposedScope : SeedScope :=
  ⟨sourceCommit,catalogueBlob,operatorSignatureDigest,
   UIF.SEM005BootstrapCataloguePins.requirementLabel,
   UIF.SEM005FixedViewAuditControls.p.identity,UIF.SEM005FixedViewAuditControls.idAt 6 1,
   0,20,UIF.SEM005FixedViewAuditControls.vk,
   ⟨"sem005-mathematical-exemplar-not-issued","rc4.2-proposed",
     UIF.SEM005BootstrapCataloguePins.sourceProfileDigest⟩⟩

def H (s : SeedScope) : Prop :=
  s.tree = sourceCommit ∧ s.catalogue = catalogueBlob ∧
  s.catalogue = UIF.SEM005CatalogueSlice.catalogueBlob ∧
  s.operatorDigest = operatorSignatureDigest ∧
  s.interpretation.contractDigest = UIF.SEM005BootstrapCataloguePins.sourceProfileDigest ∧
  s.parentName = "SEM-005" ∧
  s.subject = UIF.SEM005FixedViewAuditControls.p.identity ∧
  s.partition = UIF.SEM005FixedViewAuditControls.idAt 6 1 ∧
  s.segmentFrom ≤ s.view.validAt ∧ s.view.validAt < s.segmentThrough ∧
  s.view = UIF.SEM005FixedViewAuditControls.vk ∧
  UIF.SEM005BootstrapCataloguePins.operators = ["supports","qualifies","status","liftKnown"]

def classes : List E60Value :=
  [.nonknown .absent,.nonknown .unknown,.nonknown .withheld,.nonknown .invalid,
   .nonknown .notApplicable,.classical false,.classical true,.supported ⟨false,false⟩,
   .supported ⟨true,false⟩,.supported ⟨false,true⟩,.supported ⟨true,true⟩]

def statusOf : Disposition → Status
  | .absent => .absent
  | .unknown => .unknown
  | .withheld => .withheld
  | .invalid => .invalid
  | .notApplicable => .notApplicable

-- Names alone collide ("unknown" and "false"). Sort/facet tags do not.
def taggedName : E60Value → Nat × String
  | .nonknown d => (0,UIF.SEM005ActualCatalogue.encodeStatus (statusOf d))
  | .classical b => (1,if b then "true" else "false")
  | .supported n => (2,UIF.SEM005ActualCatalogue.encodeNotation n)

def nonknownInput : Disposition → Value Support
  | .absent => .absent
  | .unknown => .unknown
  | .withheld => .withheld
  | .invalid => .invalid
  | .notApplicable => .notApplicable

def strictResult : Disposition → Value Bool
  | .invalid => .invalid
  | .withheld => .withheld
  | _ => .unknown

open UIF.SEM005FixedViewAudit in
def frame (s : SeedScope) : Frame :=
  ⟨s.interpretation,UIF.SEM005FixedViewAuditControls.pPins,s.view,s.view.validAt,s.view.knownAt⟩

open UIF.SEM005FixedViewAudit in
def literal (s : SeedScope) (d : Exact) (v : Literal) : SourceTree :=
  .node ⟨UIF.SEM005CatalogueSlice.literalNode,none,d,s.interpretation,some ⟨d,v⟩,[]⟩ []

open UIF.SEM005FixedViewAudit in
def apply (s : SeedScope) (code : String) (d : Exact) (xs : List SourceTree) : SourceTree :=
  .node ⟨UIF.SEM005CatalogueSlice.applyNode,some code,d,s.interpretation,none,[]⟩ xs

open UIF.SEM005FixedViewAudit in
def sourceSupports (s : SeedScope) : SourceTree :=
  let pins := UIF.SEM005FixedViewAuditControls.pPins
  apply s UIF.SEM005CatalogueSlice.supportsCode pins.support
    [literal s pins.propositionRef (.propositionRef (.known s.subject)),
     literal s pins.context (.context (.known s.view.context)),
     literal s pins.baseline (.baseline (.known s.view.baseline)),
     literal s pins.instant (.instant (.known s.view.validAt))]

open UIF.SEM005FixedViewAudit in
def sourceQualifies (s : SeedScope) : SourceTree :=
  apply s UIF.SEM005CatalogueSlice.qualifiesCode UIF.SEM005FixedViewAuditControls.pPins.boolean
    [sourceSupports s]

-- A fixed synthetic source declaration, independent from the offered rows
-- and their test outcomes. No actual signed observation is claimed.
open UIF.SEM005FixedViewAudit in
open UIF.SEM005FixedViewAuditControls (idAt) in
def fixedExpectedPositive : AssertionRow :=
  ⟨idAt 5 50,idAt 1 40,idAt 2 30,⟨0,.finite 20⟩,⟨7,4,20⟩,.positive⟩

open UIF.SEM005FixedViewAudit in
open UIF.SEM005FixedViewAuditControls (p pAlias pos) in
def positiveSelection (s : SeedScope) : Selection :=
  ⟨s.view,[p,pAlias],[p,pAlias],[fixedExpectedPositive],[pos],.known ()⟩

inductive Slot where
  | taggedCarrier | exactOperators | emptyControl | independentBits | strictNonknown | witnessExtraction
  deriving DecidableEq

-- Independent list of mandatory specification identifiers in the experiment:
-- populated before computing outcome, no additional or dropped spec.
def mandatory : List Slot :=
  [.taggedCarrier,.exactOperators,.emptyControl,.independentBits,.strictNonknown,.witnessExtraction]

open UIF.SEM005ActualCatalogue in
open UIF.SEM005FixedViewAudit (lowerQualifies evalSelection) in
def holds (s : SeedScope) : Slot → Prop
  | .taggedCarrier => (classes.map taggedName).Nodup
  | .exactOperators =>
    (∀ c xs, evalSupports (populationArgument c xs) =
      if c then .known (accumulate xs) else .unknown) ∧
    (∀ p n, evalQualifies (.known ⟨p,n⟩) = .known (p && !n)) ∧
    (∀ v : Value Support, evalStatus v = .known (UIF.E67ScalarStatusCorrespondence.status v)) ∧
    (∀ b : Bool, evalLiftKnown (.known b) = .known ⟨b,!b⟩)
  | .emptyControl =>
    evalSupports (populationArgument true []) = .known ⟨false,false⟩ ∧
    evalSupports (populationArgument false []) = .unknown
  | .independentBits =>
    ∀ xs, ((accumulate xs).positive = true ↔ Polarity.positive ∈ xs) ∧
          ((accumulate xs).negative = true ↔ Polarity.negative ∈ xs)
  | .strictNonknown => ∀ d, evalQualifies (nonknownInput d) = strictResult d
  | .witnessExtraction =>
    ∃ x, lowerQualifies (frame s).language (frame s).pins (sourceQualifies s) = some x ∧
      evalSelection (frame s) (positiveSelection s) x.operand = .known [.positive]

def D (s : SeedScope) (submitted : List Slot) : Prop :=
  submitted.Perm mandatory ∧ ∀ slot, slot ∈ submitted → holds s slot

theorem exactSixSlotPopulation : mandatory.length = 6 ∧ mandatory.Nodup := by decide

theorem missingMandatoryBlocks (s : SeedScope) (submitted : List Slot) (slot : Slot)
    (h : slot ∈ mandatory) (omitted : slot ∉ submitted) : ¬ D s submitted :=
  fun d => omitted (d.1.mem_iff.mpr h)

theorem oneScopePinWitness : H proposedScope := by unfold H; decide

open UIF.SEM005FixedViewAudit (lowerQualifies evalSelection) in
theorem loweredPositiveWitness : holds proposedScope .witnessExtraction := by
  change ∃ x : UIF.SEM005FixedViewAudit.QualifiesExpr,
    lowerQualifies (frame proposedScope).language (frame proposedScope).pins
      (sourceQualifies proposedScope) = some x ∧
    evalSelection (frame proposedScope) (positiveSelection proposedScope) x.operand
      = .known [.positive]
  let x : UIF.SEM005FixedViewAudit.QualifiesExpr :=
    ⟨⟨.known (.exactProposition proposedScope.subject),.known proposedScope.view.context,
      .known proposedScope.view.baseline,.known proposedScope.view.validAt⟩⟩
  exact ⟨x,rfl,by decide⟩

theorem scopedMandatoryWitness : D proposedScope mandatory := by
  refine ⟨List.Perm.refl _,?_⟩
  intro slot _
  cases slot with
  | taggedCarrier => unfold holds; decide
  | exactOperators =>
    refine ⟨?_,?_,?_,?_⟩
    · intro c xs
      cases c <;> rfl
    · intro p n
      rfl
    · intro v
      rfl
    · intro b
      rfl
  | emptyControl => unfold holds; decide
  | independentBits => exact fun xs => ⟨positiveExactly xs,negativeExactly xs⟩
  | strictNonknown =>
    intro d
    cases d <;> rfl
  | witnessExtraction => exact loweredPositiveWitness

theorem premisesNonvacuous : ∃ s slots, H s ∧ D s slots :=
  ⟨proposedScope,mandatory,oneScopePinWitness,scopedMandatoryWitness⟩

private theorem suppliedSlot (s : SeedScope) (xs : List Slot) (d : D s xs)
    (slot : Slot) (h : slot ∈ mandatory) : holds s slot :=
  d.2 slot (d.1.mem_iff.mpr h)

open UIF.SEM005ActualCatalogue in
private theorem typedQualification (s : SeedScope) (slots : List Slot) (d : D s slots)
    (c : Bool) (xs : List Polarity) :
    evalQualifies (evalSupports (populationArgument c xs)) = .known true ↔
    c = true ∧ Polarity.positive ∈ xs ∧ Polarity.negative ∉ xs := by
  have hOp := suppliedSlot s slots d .exactOperators (by decide)
  have hb := suppliedSlot s slots d .independentBits (by decide)
  have hn := suppliedSlot s slots d .strictNonknown (by decide)
  cases c
  · have h0 : evalSupports (populationArgument false xs) = .unknown := hOp.1 false xs
    rw [h0]
    have hu : evalQualifies (.unknown : Value Support) = .unknown := hn .unknown
    simp [hu]
  · have h1 : evalSupports (populationArgument true xs) = .known (accumulate xs) := hOp.1 true xs
    rw [h1]
    have h2 := hOp.2.1 (accumulate xs).positive (accumulate xs).negative
    rw [h2]
    obtain ⟨hp,hn⟩ := hb xs
    simp only [Value.known.injEq, Bool.and_eq_true, true_and]
    constructor
    · rintro ⟨hpos,hneg⟩
      exact ⟨hp.mp hpos,fun e => by rw [hn.mpr e] at hneg; contradiction⟩
    · rintro ⟨hpos,hneg⟩
      refine ⟨hp.mpr hpos,?_⟩
      cases h : (accumulate xs).negative
      · rfl
      · exact False.elim (hneg (hn.mp h))

open UIF.SEM005ActualCatalogue in
private theorem toE60Qualification (c : Bool) (xs : List Polarity) :
    evalQualifies (evalSupports (populationArgument c xs)) = .known true ↔
    UIF.LogicalWarrant.qualifiesValue (UIF.LogicalWarrant.supports c xs) = true := by
  rw [qualJudgementCorresponds,scopedSupportsCorresponds]

open UIF.SEM005FixedViewAudit (evalSource evalSupports evalSelection lowerQualifies) in
theorem sourceWitnessQualifies (s : SeedScope) (slots : List Slot) (d : D s slots) :
    evalSource (frame s) (positiveSelection s) (sourceQualifies s) = .known true ∧
    UIF.SEM005ActualCatalogue.evalQualifies
      (UIF.SEM005ActualCatalogue.evalSupports
        (UIF.SEM005ActualCatalogue.populationArgument true [.positive])) = .known true := by
  obtain ⟨x,hx,hpop⟩ := suppliedSlot s slots d .witnessExtraction (by decide)
  have e : evalSource (frame s) (positiveSelection s) (sourceQualifies s) =
      UIF.SEM005ActualCatalogue.evalQualifies
      (UIF.SEM005ActualCatalogue.evalSupports
        (UIF.SEM005ActualCatalogue.populationArgument true [.positive])) := by
    rw [evalSource,hx]
    change UIF.E67TypedScalar.strictOne qualifies (UIF.E67TypedScalar.strictOne accumulate
      (evalSelection (frame s) (positiveSelection s) x.operand)) = _
    rw [hpop]
    rfl
  have hp := (typedQualification s slots d true [.positive]).mpr (by decide)
  exact ⟨e.trans hp,hp⟩

open UIF.SEM005ActualCatalogue in
theorem withinScopeEntailsE60 (s : SeedScope) (slots : List Slot)
    (premises : H s ∧ D s slots) :
    UIF.LogicalWarrant.SEM005 := by
  obtain ⟨_,d⟩ := premises
  have tags := suppliedSlot s slots d .taggedCarrier (by decide)
  have zeros := suppliedSlot s slots d .emptyControl (by decide)
  have nonknown := suppliedSlot s slots d .strictNonknown (by decide)
  have exactE60 (c : Bool) (xs : List Polarity) :
      UIF.LogicalWarrant.qualifiesValue (UIF.LogicalWarrant.supports c xs) = true ↔
      c = true ∧ Polarity.positive ∈ xs ∧ Polarity.negative ∉ xs :=
    (toE60Qualification c xs).symm.trans (typedQualification s slots d c xs)
  refine ⟨?_,exactE60,?_,?_,?_,?_⟩
  · change classes.Pairwise (· ≠ ·)
    have ht : classes.Pairwise (fun a b => taggedName a ≠ taggedName b) :=
      List.pairwise_map.mp tags
    exact ht.imp (fun h eq => h (congrArg taggedName eq))
  · intro c
    rw [← scopedSupportsCorresponds c []]
    cases c with
    | false =>
      rw [zeros.2]
      decide
    | true =>
      rw [zeros.1]
      decide
  · intro c xs _ hp
    cases h : UIF.LogicalWarrant.qualifiesValue (UIF.LogicalWarrant.supports c xs)
    · rfl
    · exact False.elim (((exactE60 c xs).mp h).2.2 hp)
  · intro disp
    have hproj : projectSupport (nonknownInput disp) = .nonknown disp := by
      cases disp <;> rfl
    have hno : evalQualifies (nonknownInput disp) ≠ .known true := by
      rw [nonknown disp]
      cases disp <;> decide
    rw [← hproj]
    cases h : UIF.LogicalWarrant.qualifiesValue (projectSupport (nonknownInput disp))
    · rfl
    · exact False.elim (hno ((qualJudgementCorresponds (nonknownInput disp)).mpr h))
  · exact (toE60Qualification true [.positive]).mp (sourceWitnessQualifies s slots d).2

open UIF.SEM005FixedViewAudit (evalSource) in
theorem prospectiveExemplar :
    H proposedScope ∧ D proposedScope mandatory ∧
    evalSource (frame proposedScope) (positiveSelection proposedScope)
      (sourceQualifies proposedScope) = .known true ∧ UIF.LogicalWarrant.SEM005 :=
  ⟨oneScopePinWitness,scopedMandatoryWitness,
   (sourceWitnessQualifies proposedScope mandatory scopedMandatoryWitness).1,
   withinScopeEntailsE60 proposedScope mandatory ⟨oneScopePinWitness,scopedMandatoryWitness⟩⟩


theorem noCounterexampleWithinDeclaredScope :
    ¬ ∃ s slots, (H s ∧ D s slots) ∧ ¬ UIF.LogicalWarrant.SEM005 := by
  rintro ⟨s,slots,h,neg⟩
  exact neg (withinScopeEntailsE60 s slots h)

open UIF.SEM005FixedViewAudit (evalSource) in
theorem declaredScopeEntailment (s : SeedScope) (slots : List Slot) (h : H s ∧ D s slots) :
    s.catalogue = catalogueBlob ∧ s.operatorDigest = operatorSignatureDigest ∧
    evalSource (frame s) (positiveSelection s) (sourceQualifies s) = .known true ∧
    UIF.LogicalWarrant.SEM005 :=
  ⟨h.1.2.1,h.1.2.2.2.1,(sourceWitnessQualifies s slots h.2).1,withinScopeEntailsE60 s slots h⟩

open UIF.SEM005FixedViewAudit in
open UIF.SEM005FixedViewAuditControls (neg pos) in
theorem fixedScopeConflictAndOmission :
    let base := positiveSelection proposedScope
    let actualConflict := { base with
      expectedAssertions := [fixedExpectedPositive,neg], assertionRows := [pos,neg] }
    let omission := { actualConflict with assertionRows := [pos] }
    evalSource (frame proposedScope) actualConflict (sourceQualifies proposedScope) = .known false ∧
    evalSource (frame proposedScope) omission (sourceQualifies proposedScope) = .unknown := by decide

theorem fixtureMissingSixthRejected : ¬ D proposedScope
    [.taggedCarrier,.exactOperators,.emptyControl,.independentBits,.strictNonknown] := by
  exact missingMandatoryBlocks _ _ .witnessExtraction (by decide) (by decide)

end UIF.SEM005BootstrapExemplar
