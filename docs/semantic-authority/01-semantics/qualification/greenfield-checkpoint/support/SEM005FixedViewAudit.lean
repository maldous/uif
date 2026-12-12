import SEM005CatalogueSlice
import LogicalWarrant
import E67ReferenceDenotation

/- RC4.2 source vocabulary to typed SEM-005 slice. SourceJson decoding,
   serializer correspondence, canonical proposition construction and trusted
   record selection are outside the demonstrated fragment. -/
namespace UIF.SEM005FixedViewAudit

open UIF.SEM005CatalogueSlice (supportsCode qualifiesCode statusCode applyNode literalNode)
open UIF.E67TypedScalar (Value strictOne strictTwo)
open UIF.E67ReferenceDenotation (Exact)
open UIF.E67TemporalLineage (Stamp View Interval visible contains)
open UIF.LogicalWarrant (Polarity accumulate)
open UIF.ValueInference (Support qualifies)

structure Language where
  id : String
  edition : String
  contractDigest : String
  deriving DecidableEq

structure DomainPins where
  key : Exact
  propositionRef : Exact
  context : Exact
  baseline : Exact
  instant : Exact
  support : Exact
  boolean : Exact
  status : Exact
  propositionKind : Nat
  contextKind : Nat
  baselineKind : Nat
  deriving DecidableEq

def distinctPins (p : DomainPins) : Bool :=
  decide ([p.key,p.propositionRef,p.context,p.baseline,p.instant,p.support,p.boolean,p.status].Nodup)

-- Each term token denotes an independently checked canonical typed value.
-- This is not an implementation of makeProposition or generic Value decoding.
structure TypedTerm where
  domain : Exact
  canonicalPayload : Nat
  deriving DecidableEq

structure PropositionKey where
  predicate : Exact
  arguments : List TypedTerm
  qualifiers : List (Exact × TypedTerm)
  deriving DecidableEq

inductive PropositionOperand where
  | key : PropositionKey → PropositionOperand
  | exactProposition : Exact → PropositionOperand
  deriving DecidableEq

inductive Literal where
  | key : Value PropositionKey → Literal
  | propositionRef : Value Exact → Literal
  | context : Value Exact → Literal
  | baseline : Value Exact → Literal
  | instant : Value Int → Literal
  deriving DecidableEq

structure LiteralRecord where
  domain : Exact -- Value.domain, separately checked against Expression.resultDomain
  value : Literal
  deriving DecidableEq

structure Header where
  kind : String
  operator : Option String
  resultDomain : Exact
  language : Language
  literal : Option LiteralRecord
  -- Nonempty records any present unsupported field (e.g. variable/binder/range/
  -- body/countUnit/feature/parameters/predicate/qualifierTerms). No silent erasure.
  unsupportedFields : List String := []
  deriving DecidableEq

inductive SourceTree where
  | node : Header → List SourceTree → SourceTree

def applyOK (lang : Language) (code : String) (d : Exact) (h : Header) : Bool :=
  decide (h.kind = applyNode ∧ h.operator = some code ∧ h.language = lang ∧
    h.resultDomain = d ∧ h.literal = none ∧ h.unsupportedFields = [])

def literalAt (lang : Language) (d : Exact) : SourceTree → Option Literal
  | .node h [] =>
    if h.kind = literalNode ∧ h.operator = none ∧ h.language = lang ∧
          h.resultDomain = d ∧ h.unsupportedFields = [] then do
      let rec ← h.literal
      if rec.domain = d then some rec.value else none
    else none
  | _ => none

def mapLiteral {α β : Type} (f : α → β) : Value α → Value β
  | .known a => .known (f a)
  | .invalid => .invalid
  | .withheld => .withheld
  | .unknown => .unknown
  | .absent => .absent
  | .notApplicable => .notApplicable

def checkKind (k : Nat) (v : Value Exact) : Value Exact :=
  match v with
  | .known x => if x.subject.kind = k then .known x else .invalid
  | x => x

def propAt (l : Language) (p : DomainPins) (x : SourceTree) : Option (Value PropositionOperand) :=
  match literalAt l p.key x, literalAt l p.propositionRef x with
  | some (.key k), _ => some (mapLiteral .key k)
  | _, some (.propositionRef v) => some (mapLiteral .exactProposition (checkKind p.propositionKind v))
  | _, _ => none

structure SupportsExpr where
  proposition : Value PropositionOperand
  context : Value Exact
  baseline : Value Exact
  instant : Value Int

structure QualifiesExpr where
  operand : SupportsExpr

def lowerSupports (l : Language) (p : DomainPins) : SourceTree → Option SupportsExpr
  | .node h [arg,ctx,base,time] => do
    if !(applyOK l supportsCode p.support h) then none else
    let prop ← propAt l p arg
    let .context c ← literalAt l p.context ctx | none
    let .baseline b ← literalAt l p.baseline base | none
    let .instant t ← literalAt l p.instant time | none
    some ⟨prop,checkKind p.contextKind c,checkKind p.baselineKind b,t⟩
  | _ => none

def lowerQualifies (l : Language) (p : DomainPins) : SourceTree → Option QualifiesExpr
  | .node h [arg] =>
    if distinctPins p && applyOK l qualifiesCode p.boolean h then
      (lowerSupports l p arg).map QualifiesExpr.mk else none
  | _ => none

structure ViewKey where
  baseline : Exact
  context : Exact
  validAt : Int
  knownAt : Int
  journal : Nat
  watermark : Nat
  overlayDigest : String
  deriving DecidableEq

def viewOf (v : ViewKey) : View := ⟨v.journal,v.watermark,v.knownAt,v.validAt⟩

structure Frame where
  language : Language
  pins : DomainPins
  view : ViewKey
  -- Duplicate named catalogue fields must agree with the exact TemporalView.
  validAt : Int
  recordedThrough : Int

structure PropositionRevision where
  identity : Exact
  key : PropositionKey
  deriving DecidableEq

inductive IntervalEnd where
  | finite : Int → IntervalEnd
  | unbounded
  deriving DecidableEq

structure Validity where
  start : Int
  finish : IntervalEnd
  deriving DecidableEq

def validExtent (v : Validity) : Bool :=
  match v.finish with
  | .finite t => decide (v.start < t)
  | .unbounded => true

def inValidity (v : Validity) (t : Int) : Prop :=
  v.start ≤ t ∧ match v.finish with
    | .finite e => t < e
    | .unbounded => True

instance (v : Validity) (t : Int) : Decidable (inValidity v t) := by
  unfold inValidity
  cases v.finish <;> infer_instance

theorem finiteValidityMatchesCore (i : Interval) (t : Int) :
    inValidity ⟨i.start,.finite i.finish⟩ t ↔ contains i t := Iff.rfl

-- Scoped projection of exact assertion occurrences: stamps come from revisions,
-- and membership in the pinned baseline is supplied by the independent selection.
-- Assertion itself has no synthetic baseline field.
structure AssertionRow where
  identity : Exact
  proposition : Exact
  context : Exact
  valid : Validity
  stamp : Stamp
  polarity : Polarity
  deriving DecidableEq

structure Selection where
  forView : ViewKey
  expectedPropositions : List PropositionRevision
  propositionRows : List PropositionRevision
  expectedAssertions : List AssertionRow
  assertionRows : List AssertionRow
  -- Established independent snapshot/eligibility/completeness, not an assertion
  -- inferred from no matches, a matching digest or submitted rows. Record
  -- authenticity, effective supersession and admissibility are external here.
  completion : Value Unit

def relevant (v : ViewKey) (a : AssertionRow) : Prop :=
  a.context = v.context ∧ visible (viewOf v) a.stamp ∧ inValidity a.valid v.validAt

instance (v : ViewKey) (a : AssertionRow) : Decidable (relevant v a) := by
  unfold relevant visible viewOf
  infer_instance

def resolveExact (id : Exact) (ps : List PropositionRevision) : Value PropositionKey :=
  match ps.filter (fun p => decide (p.identity = id)) with
  | [p] => .known p.key
  | [] => .unknown
  | _ => .invalid

def resolveProp (p : PropositionOperand) (ps : List PropositionRevision) : Value PropositionKey :=
  match p with
  | .key k => .known k
  | .exactProposition id => resolveExact id ps

def selectedPolarities (k : PropositionKey) (s : Selection) (v : ViewKey) :
    List AssertionRow → Value (List Polarity)
  | [] => .known []
  | a :: rest =>
    if relevant v a then
      let x := strictOne (fun key => if k = key then [a.polarity] else [])
        (resolveExact a.proposition s.propositionRows)
      strictTwo List.append x (selectedPolarities k s v rest)
    else selectedPolarities k s v rest

def atView (f : Frame) (c b : Exact) (t : Int) (s : Selection) : Prop :=
  c = f.view.context ∧ b = f.view.baseline ∧ t = f.view.validAt ∧
    f.validAt = f.view.validAt ∧ f.recordedThrough = f.view.knownAt ∧ s.forView = f.view

instance (f : Frame) (c b : Exact) (t : Int) (s : Selection) :
    Decidable (atView f c b t s) := by unfold atView; infer_instance

-- status is an explicit enum introspection, not Boolean coercion.
inductive ValueStatus where
  | known | unknown | absent | withheld | notApplicable | invalid
  deriving DecidableEq

def evalStatus {α : Type} : Value α → Value ValueStatus
  | .known _ => .known .known
  | .unknown => .known .unknown
  | .absent => .known .absent
  | .withheld => .known .withheld
  | .notApplicable => .known .notApplicable
  | .invalid => .known .invalid

def queryValues (x : SupportsExpr) :
    Value ((PropositionOperand × Exact) × (Exact × Int)) :=
  strictTwo Prod.mk (strictTwo Prod.mk x.proposition x.context)
    (strictTwo Prod.mk x.baseline x.instant)

def evalKnownSelection (f : Frame) (s : Selection) (p : PropositionOperand)
    (c b : Exact) (t : Int) : Value (List Polarity) :=
  if ¬ atView f c b t s then .invalid
  else if ¬ (s.propositionRows.map PropositionRevision.identity).Nodup ∨
          ¬ (s.assertionRows.map AssertionRow.identity).Nodup ∨
          s.assertionRows.any (fun x => !(validExtent x.valid)) then .invalid
  else
    let population : Value Unit := if s.propositionRows.Perm s.expectedPropositions ∧
      s.assertionRows.Perm s.expectedAssertions then .known () else .unknown
    match strictTwo (fun _ _ => ()) s.completion population with
    | .known _ =>
      match resolveProp p s.propositionRows with
      | .known key => selectedPolarities key s f.view s.assertionRows
      | other => strictOne (fun _ => []) other
    | other => strictOne (fun _ => []) other

def evalSelection (f : Frame) (s : Selection) (x : SupportsExpr) : Value (List Polarity) :=
  match queryValues x with
  | .known ((p,c),(b,t)) => evalKnownSelection f s p c b t
  | other => strictOne (fun _ => []) other

def evalSupports (f : Frame) (s : Selection) (x : SupportsExpr) : Value Support :=
  strictOne accumulate (evalSelection f s x)

def evalQualifies (f : Frame) (s : Selection) (x : QualifiesExpr) : Value Bool :=
  strictOne qualifies (evalSupports f s x.operand)

def evalSource (f : Frame) (s : Selection) (tree : SourceTree) : Value Bool :=
  match lowerQualifies f.language f.pins tree with
  | some x => evalQualifies f s x
  | none => .invalid

inductive StatusExpr where
  | onSupports : SupportsExpr → StatusExpr
  | onQualifies : QualifiesExpr → StatusExpr

def lowerStatus (l : Language) (p : DomainPins) : SourceTree → Option StatusExpr
  | .node h [arg] =>
    if distinctPins p && applyOK l statusCode p.status h then
      match lowerSupports l p arg, lowerQualifies l p arg with
      | some x, _ => some (.onSupports x)
      | _, some x => some (.onQualifies x)
      | _, _ => none
    else none
  | _ => none

def evalSourceStatus (f : Frame) (s : Selection) (tree : SourceTree) : Value ValueStatus :=
  match lowerStatus f.language f.pins tree with
  | some (.onSupports x) => evalStatus (evalSupports f s x)
  | some (.onQualifies x) => evalStatus (evalQualifies f s x)
  | none => .invalid

theorem onlyLoweredCanBeKnown (f : Frame) (s : Selection) (tree : SourceTree) (b : Bool)
    (h : evalSource f s tree = .known b) :
    ∃ x, lowerQualifies f.language f.pins tree = some x ∧ evalQualifies f s x = .known b := by
  unfold evalSource at h
  cases he : lowerQualifies f.language f.pins tree with
  | none => simp [he] at h
  | some x => exact ⟨x,rfl,by simpa [he] using h⟩

theorem typedQualifiesExact (f : Frame) (s : Selection) (x : QualifiesExpr) :
    evalQualifies f s x = .known true ↔
      ∃ xs, evalSelection f s x.operand = .known xs ∧
        Polarity.positive ∈ xs ∧ Polarity.negative ∉ xs := by
  unfold evalQualifies evalSupports
  cases h : evalSelection f s x.operand with
  | known xs =>
    have hw := UIF.LogicalWarrant.qualifyExactly true xs
    simpa [strictOne, UIF.LogicalWarrant.supports, UIF.LogicalWarrant.qualifiesValue] using hw
  | invalid => simp [strictOne]
  | withheld => simp [strictOne]
  | unknown => simp [strictOne]
  | absent => simp [strictOne]
  | notApplicable => simp [strictOne]

theorem catalogueComposition (f : Frame) (s : Selection) (tree : SourceTree) :
    evalSource f s tree = .known true ↔
      ∃ x, lowerQualifies f.language f.pins tree = some x ∧
        ∃ xs, evalSelection f s x.operand = .known xs ∧
          Polarity.positive ∈ xs ∧ Polarity.negative ∉ xs := by
  constructor
  · intro h
    obtain ⟨x,hx,hq⟩ := onlyLoweredCanBeKnown f s tree true h
    exact ⟨x,hx,(typedQualifiesExact f s x).mp hq⟩
  · rintro ⟨x,hx,hq⟩
    simpa [evalSource,hx] using (typedQualifiesExact f s x).mpr hq

theorem missingClosureNeverKnown (f : Frame) (s : Selection) (x : SupportsExpr)
    (h : s.completion ≠ .known ()) (ss : List Polarity) :
    evalSelection f s x ≠ .known ss := by
  unfold evalSelection
  cases hv : queryValues x with
  | known a =>
    rcases a with ⟨⟨p,c⟩,⟨b,t⟩⟩
    change evalKnownSelection f s p c b t ≠ .known ss
    rw [evalKnownSelection]
    by_cases ha : atView f c b t s
    · simp only [ha, not_true_eq_false, ite_false]
      split
      · simp
      by_cases hp : s.propositionRows.Perm s.expectedPropositions ∧
          s.assertionRows.Perm s.expectedAssertions
      all_goals
        cases hc : s.completion with
        | known u => cases u; exact False.elim (h hc)
        | invalid => simp [strictOne,strictTwo]
        | withheld => simp [strictOne,strictTwo,hp]
        | unknown => simp [strictOne,strictTwo,hp]
        | absent => simp [strictOne,strictTwo,hp]
        | notApplicable => simp [strictOne,strictTwo,hp]
    · simp [ha]
  | invalid => simp [strictOne]
  | withheld => simp [strictOne]
  | unknown => simp [strictOne]
  | absent => simp [strictOne]
  | notApplicable => simp [strictOne]

theorem knownSourceRequiresExactPopulation (f : Frame) (s : Selection) (x : SupportsExpr)
    (xs : List Polarity) (h : evalSelection f s x = .known xs) :
    s.completion = .known () ∧ s.propositionRows.Perm s.expectedPropositions ∧
    s.assertionRows.Perm s.expectedAssertions ∧
    ∃ c b t, atView f c b t s := by
  have hc : s.completion = .known () := by
    by_cases hz : s.completion = .known ()
    · exact hz
    · exact False.elim (missingClosureNeverKnown f s x hz xs h)
  refine ⟨hc,?_⟩
  unfold evalSelection at h
  cases hv : queryValues x with
  | known a =>
    rcases a with ⟨⟨p,c⟩,⟨b,t⟩⟩
    rw [hv] at h
    change evalKnownSelection f s p c b t = .known xs at h
    by_cases ha : atView f c b t s
    · by_cases hp : s.propositionRows.Perm s.expectedPropositions ∧
            s.assertionRows.Perm s.expectedAssertions
      · exact ⟨hp.1,hp.2,c,b,t,ha⟩
      · rw [evalKnownSelection] at h
        simp only [ha, not_true_eq_false, ite_false, hc, hp, strictTwo, strictOne] at h
        split at h <;> contradiction
    · simp [evalKnownSelection,ha] at h
  | invalid => simp [hv,strictOne] at h
  | withheld => simp [hv,strictOne] at h
  | unknown => simp [hv,strictOne] at h
  | absent => simp [hv,strictOne] at h
  | notApplicable => simp [hv,strictOne] at h

-- Raw real snapshots have no qualified end-to-end path in this experiment.
inductive OpenLink where | catalogueInstanceDecoder | serializerCorrespondence | independentRecordTrust
  deriving DecidableEq
def rawAdmission (_catalogueBytes _astBytes _recordBytes : ByteArray) : List OpenLink :=
  [.catalogueInstanceDecoder,.serializerCorrespondence,.independentRecordTrust]
theorem rawCannotAuthorize (c a r : ByteArray) : rawAdmission c a r ≠ [] := by
  simp [rawAdmission]

#print axioms onlyLoweredCanBeKnown
#print axioms typedQualifiesExact
#print axioms catalogueComposition
#print axioms missingClosureNeverKnown
#print axioms knownSourceRequiresExactPopulation
#print axioms finiteValidityMatchesCore
#print axioms rawCannotAuthorize

end UIF.SEM005FixedViewAudit
