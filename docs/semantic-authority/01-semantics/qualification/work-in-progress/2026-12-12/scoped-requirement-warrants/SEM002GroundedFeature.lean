import SEM002CataloguePins
import E67ReferenceDenotation
import FeatureContracts

set_option warningAsError true
/- Selected RC4.2 ordinary entity attributes. A single exact root and its
   directly refining occurrences; integer, exactRevision reference, and
   one nested integer-list sort; scalar or list occurrence representation.
   Independently selected typed rows and one pinned view are inputs.
   This does not assert catalogue decoding, authenticated history, issuance,
   global inverse-count/ownership constraints or a full Q/O acceptance. -/
namespace UIF.SEM002GroundedFeature
open UIF.E67ReferenceDenotation (Exact sole soleIff)
open UIF.E67TemporalLineage (View Stamp Interval visible contains)
open UIF.E67TypedScalar (Value strictOne)
open UIF.ValueInference (Status)
open UIF.FeatureContracts (Rep)
open UIF.SEM002CataloguePins (sourceCommit catalogueBlob profileDigest)

structure FrameKey where
  subject : Exact
  baseline : Exact
  context : Exact
  partition : Exact
  journal : Nat
  watermark : Nat
  knownAt : Int
  validAt : Int
  interpretingLanguage : Exact
  deriving DecidableEq

def view (f : FrameKey) : View := ⟨f.journal,f.watermark,f.knownAt,f.validAt⟩

structure Param where
  key : Exact
  domain : Exact
  value : Value Int
  deriving DecidableEq

inductive BoolCode where
  | literal : Value Bool → BoolCode
  | lessNamed : Exact → Int → BoolCode
  | lessValue : Int → BoolCode
  deriving DecidableEq

structure Formula where
  language : Exact
  resultDomain : Exact
  code : BoolCode
  deriving DecidableEq

structure Frame where
  key : FrameKey
  intDomain : Exact
  boolDomain : Exact
  parameters : List Param
  deriving DecidableEq

def lookup {α : Type} (f : α → Exact) (k : Exact) (rows : List α) : Option α :=
  sole (rows.filter (fun a => decide (f a = k)))

theorem lookupExact {α : Type} (f : α → Exact) (k : Exact) (rows : List α) (a : α)
    (h : lookup f k rows = some a) : a ∈ rows ∧ f a = k := by
  have hm : a ∈ rows.filter (fun x => decide (f x = k)) := by
    rw [(soleIff _ _).mp h]
    simp
  exact ⟨(List.mem_filter.mp hm).1,of_decide_eq_true (List.mem_filter.mp hm).2⟩

def interpret (f : Frame) (expr : Formula) (boundValue : Option Int := none) : Value Bool :=
  if expr.language ≠ f.key.interpretingLanguage ∨ expr.resultDomain ≠ f.boolDomain then .invalid
  else match expr.code with
  | .literal b => b
  | .lessNamed name limit =>
    match lookup Param.key name f.parameters with
    | some b =>
      if b.domain = f.intDomain then strictOne (fun n => decide (n < limit)) b.value else .invalid
    | none => .invalid
  | .lessValue limit =>
    match boundValue with
    | some n => .known (decide (n < limit))
    | none => .invalid

inductive TypeKind where
  | entity | interface
  deriving DecidableEq

structure TypeRow where
  identity : Exact
  kind : TypeKind
  abstract : Bool
  parents : List Exact
  rank : Nat
  deriving DecidableEq

def parentCompatible (child parent : TypeRow) : Prop :=
  parent.rank < child.rank ∧
    ((child.kind = .entity ∧ parent.kind = .entity) ∨
      (parent.kind = .interface ∧ parent.abstract = true))

instance (child parent : TypeRow) : Decidable (parentCompatible child parent) := by
  unfold parentCompatible
  infer_instance

def ancestryCheck (types : List TypeRow) : Nat → Exact → Exact → Bool
  | 0,_,_ => false
  | fuel+1, child, target =>
    match lookup TypeRow.identity child types with
    | none => false
    | some c =>
      if child = target then true
      else c.parents.any (fun key =>
        match lookup TypeRow.identity key types with
        | none => false
        | some p => decide (parentCompatible c p) && ancestryCheck types fuel key target)

inductive Ancestry (types : List TypeRow) : Exact → Exact → Prop where
  | self {r : TypeRow} : r ∈ types → Ancestry types r.identity r.identity
  | inherited {c p : TypeRow} {target : Exact} :
      c ∈ types → p ∈ types → p.identity ∈ c.parents → parentCompatible c p →
      Ancestry types p.identity target → Ancestry types c.identity target

theorem ancestrySound (types : List TypeRow) (fuel : Nat) (c t : Exact)
    (h : ancestryCheck types fuel c t = true) : Ancestry types c t := by
  induction fuel generalizing c with
  | zero => simp [ancestryCheck] at h
  | succ n ih =>
    cases hc : lookup TypeRow.identity c types with
    | none => simp [ancestryCheck,hc] at h
    | some child =>
      obtain ⟨hm,he⟩ := lookupExact _ _ _ _ hc
      by_cases ce : c = t
      · subst t
        simpa only [he] using Ancestry.self hm
      · simp only [ancestryCheck,hc,ce,ite_false,List.any_eq_true] at h
        obtain ⟨k,hk,ht⟩ := h
        cases hp : lookup TypeRow.identity k types with
        | none => simp [hp] at ht
        | some parent =>
          simp only [hp,Bool.and_eq_true] at ht
          obtain ⟨hs,heP⟩ := lookupExact _ _ _ _ hp
          have step := Ancestry.inherited hm hs (heP.symm ▸ hk)
            (of_decide_eq_true ht.1) (heP.symm ▸ ih k ht.2)
          simpa only [he] using step

structure TargetRow where
  identity : Exact
  concreteType : Exact
  baseline : Exact
  partition : Exact
  stamp : Stamp
  interval : Interval
  deriving DecidableEq

def active (f : FrameKey) (m : TargetRow) : Prop :=
  m.baseline = f.baseline ∧ m.partition = f.partition ∧
  visible (view f) m.stamp ∧ contains m.interval f.validAt
instance (f : FrameKey) (m : TargetRow) : Decidable (active f m) := by
  unfold active visible contains
  infer_instance

def resolveTarget (f : FrameKey) (key : Exact) (rows : List TargetRow) : Option TargetRow :=
  lookup TargetRow.identity key (rows.filter (fun r => decide (active f r)))

theorem targetExactlyActive (f : FrameKey) (id : Exact) (rows : List TargetRow) (r : TargetRow)
    (h : resolveTarget f id rows = some r) : r ∈ rows ∧ active f r ∧ r.identity = id := by
  obtain ⟨hm,he⟩ := lookupExact _ _ _ _ h
  obtain ⟨hr,ha⟩ := List.mem_filter.mp hm
  exact ⟨hr,of_decide_eq_true ha,he⟩

inductive DomainForm where
  | integer
  | reference : Exact → DomainForm
  | list : Exact → DomainForm
  deriving DecidableEq

structure DomainRow where
  identity : Exact
  form : DomainForm
  predicate : Formula
  deriving DecidableEq

inductive ReferenceMode where
  | exactRevision | logicalAtBaseline | externalQualified
  deriving DecidableEq

structure ReferenceRow where
  identity : Exact
  target : Exact
  mode : ReferenceMode
  scope : Formula
  validity : Formula
  applicability : Formula
  deriving DecidableEq

inductive BoundTag where
  | finite | unbounded
  deriving DecidableEq

structure BoundFields where
  tag : BoundTag
  maximum : Option Int
  deriving DecidableEq

def upperHolds (b : BoundFields) (n : Nat) : Prop :=
  match b.tag,b.maximum with
  | .finite,some u => (n : Int) ≤ u
  | .unbounded,none => True
  | _,_ => False
instance (b : BoundFields) (n : Nat) : Decidable (upperHolds b n) := by
  unfold upperHolds
  cases b with | mk k m => cases k <;> cases m <;> infer_instance

structure AttributeRow where
  identity : Exact
  owner : Exact
  featureOrigin : Option Exact
  refines : List Exact
  domain : Exact
  occurrenceDomain : Exact
  minimum : Int
  maximum : BoundFields
  representation : Rep
  isOrdered : Bool
  distinct : Bool
  applicability : Formula
  referenceContract : Option Exact
  deriving DecidableEq

structure IntOccurrence where
  domain : Exact
  value : Value Int
  deriving DecidableEq

inductive Payload where
  | integer : Int → Payload
  | exactReference : Exact → Payload
  | oneNestedIntList : List IntOccurrence → Payload
  deriving DecidableEq

structure Occurrence where
  domain : Exact
  payload : Value Payload
  deriving DecidableEq

structure FeatureRow where
  frame : FrameKey
  feature : Exact
  populationStatus : Status
  occurrences : List Occurrence
  deriving DecidableEq

structure World where
  tree : String
  catalogue : String
  interpretationDigest : String
  frame : Frame
  sourceType : Exact
  root : AttributeRow
  declarations : List AttributeRow
  domains : List DomainRow
  references : List ReferenceRow
  types : List TypeRow
  targets : List TargetRow
  deriving DecidableEq

def exactModes (w : World) (r : ReferenceRow) (target : Exact) : Prop :=
  r.mode = .exactRevision ∧ r.target = target ∧
  interpret w.frame r.scope = .known true ∧
  interpret w.frame r.validity = .known true ∧
  interpret w.frame r.applicability = .known true
instance (w : World) (r : ReferenceRow) (t : Exact) : Decidable (exactModes w r t) := by
  unfold exactModes
  infer_instance

def referenceCheck (w : World) (refKey : Option Exact) (target id : Exact) : Bool :=
  match refKey with
  | none => false
  | some rc =>
    match lookup ReferenceRow.identity rc w.references, resolveTarget w.frame.key id w.targets with
    | some policy,some record =>
      match lookup TypeRow.identity record.concreteType w.types with
      | some runtimeType =>
        decide (exactModes w policy target ∧ runtimeType.abstract = false ∧
          runtimeType.kind = .entity) &&
        ancestryCheck w.types w.types.length record.concreteType target
      | none => false
    | _,_ => false

def resolvesPermitted (w : World) (refKey : Option Exact) (target id : Exact) : Prop :=
  ∃ rc policy record runtimeType,
    refKey = some rc ∧ policy ∈ w.references ∧ policy.identity = rc ∧
    exactModes w policy target ∧ record ∈ w.targets ∧ record.identity = id ∧
    active w.frame.key record ∧ runtimeType ∈ w.types ∧
    runtimeType.identity = record.concreteType ∧ runtimeType.abstract = false ∧
    runtimeType.kind = .entity ∧ Ancestry w.types record.concreteType target

theorem referenceTypeFromExactSource (w : World) (rc : Option Exact) (permitted ref : Exact)
    (h : referenceCheck w rc permitted ref = true) : resolvesPermitted w rc permitted ref := by
  cases rc with
  | none => simp [referenceCheck] at h
  | some key =>
    cases hp : lookup ReferenceRow.identity key w.references with
    | none => simp [referenceCheck,hp] at h
    | some p =>
      cases hm : resolveTarget w.frame.key ref w.targets with
      | none => simp [referenceCheck,hp,hm] at h
      | some m =>
        cases ht : lookup TypeRow.identity m.concreteType w.types with
        | none => simp [referenceCheck,hp,hm,ht] at h
        | some t =>
          simp only [referenceCheck,hp,hm,ht,Bool.and_eq_true] at h
          obtain ⟨he,hab,hk⟩ := of_decide_eq_true h.1
          obtain ⟨hpMem,hpId⟩ := lookupExact _ _ _ _ hp
          obtain ⟨hmMem,hmActive,hmId⟩ := targetExactlyActive _ _ _ _ hm
          obtain ⟨htMem,htId⟩ := lookupExact _ _ _ _ ht
          exact ⟨key,p,m,t,rfl,hpMem,hpId,he,hmMem,hmId,hmActive,
            htMem,htId,hab,hk,ancestrySound _ _ _ _ h.2⟩

def integerMember (w : World) (d : Exact) (v : IntOccurrence) : Bool :=
  match lookup DomainRow.identity d w.domains,v.value with
  | some row,.known n =>
    decide (row.form = .integer ∧ v.domain = d ∧ interpret w.frame row.predicate (some n) = .known true)
  | _,_ => false

def valueCheck (w : World) (d : DomainRow) (rc : Option Exact) (v : Occurrence) : Bool :=
  if v.domain ≠ d.identity then false
  else match d.form,v.payload with
  | .integer,.known (.integer n) =>
    decide (rc = none ∧ interpret w.frame d.predicate (some n) = .known true)
  | .reference ty,.known (.exactReference key) =>
    decide (interpret w.frame d.predicate = .known true) && referenceCheck w rc ty key
  | .list element,.known (.oneNestedIntList items) =>
    decide (rc = none ∧ interpret w.frame d.predicate = .known true) &&
    items.all (integerMember w element)
  | _,_ => false

theorem wrongValueTagRejects (w d rc v) (h : v.domain ≠ d.identity) :
    valueCheck w d rc v = false := by simp [valueCheck,h]

theorem wrongPayloadSortRejects (w d rc v) (h : d.form = .integer)
    (key : Exact) (hv : v.payload = .known (.exactReference key)) :
    valueCheck w d rc v = false := by
  by_cases he : v.domain = d.identity <;> simp [valueCheck,he,h,hv]

theorem checkedReferenceIsExact (w d rc v permitted ref)
    (hd : d.form = .reference permitted) (hv : v.payload = .known (.exactReference ref))
    (h : valueCheck w d rc v = true) :
    v.domain = d.identity ∧ resolvesPermitted w rc permitted ref := by
  by_cases he : v.domain = d.identity
  · have hh : interpret w.frame d.predicate = .known true ∧
        referenceCheck w rc permitted ref = true := by simpa [valueCheck,he,hd,hv] using h
    exact ⟨he,referenceTypeFromExactSource w rc permitted ref hh.2⟩
  · simp [valueCheck,he] at h

theorem checkedNestedNoFlatten (w d v element items)
    (hd : d.form = .list element) (hv : v.payload = .known (.oneNestedIntList items))
    (h : valueCheck w d none v = true) :
    ∀ a, a ∈ items → integerMember w element a = true := by
  by_cases he : v.domain = d.identity
  · have hh : decide (interpret w.frame d.predicate = .known true) &&
        items.all (integerMember w element) = true := by simpa [valueCheck,he,hd,hv] using h
    exact List.all_eq_true.mp (Bool.and_eq_true_iff.mp hh).2
  · simp [valueCheck,he] at h

def stableAccessDomain (w : World) (a : AttributeRow) : Prop :=
  match a.representation with
  | .scalar => a.occurrenceDomain = a.domain ∧ a.isOrdered = false ∧
      (∃ n, a.maximum = ⟨.finite,some n⟩ ∧ 0 ≤ n ∧ n ≤ 1)
  | .list => a.isOrdered = true ∧
      ∃ d, lookup DomainRow.identity a.occurrenceDomain w.domains = some d ∧
        d.form = .list a.domain
  | _ => False

def domainWiring (w : World) (a : AttributeRow) (d : DomainRow) : Prop :=
  match d.form with
  | .integer => a.referenceContract = none
  | .list e =>
    a.referenceContract = none ∧
    ∃ element, lookup DomainRow.identity e w.domains = some element ∧ element.form = .integer
  | .reference target =>
    ∃ key policy ty, a.referenceContract = some key ∧
      lookup ReferenceRow.identity key w.references = some policy ∧ policy.target = target ∧
      policy.mode = .exactRevision ∧ lookup TypeRow.identity target w.types = some ty

def prepared (w : World) (a : AttributeRow) : Prop :=
  (if a.identity = w.root.identity then a = w.root ∧ a.featureOrigin = none ∧ a.refines = []
   else a.featureOrigin = some w.root.identity ∧ a.refines = [w.root.identity]) ∧
  a.representation = w.root.representation ∧ a.occurrenceDomain = w.root.occurrenceDomain ∧
  a.domain = w.root.domain ∧ ancestryCheck w.types w.types.length w.sourceType a.owner = true ∧
  0 ≤ a.minimum ∧ stableAccessDomain w a ∧
  ∃ d, lookup DomainRow.identity a.domain w.domains = some d ∧ domainWiring w a d

def localCheck (w : World) (r : FeatureRow) (a : AttributeRow) : Prop :=
  match interpret w.frame a.applicability with
  | .known true =>
    a.minimum ≤ (r.occurrences.length : Int) ∧
      upperHolds a.maximum r.occurrences.length ∧
      (a.distinct = true → r.occurrences.Nodup) ∧
      ∃ d, lookup DomainRow.identity a.domain w.domains = some d ∧
        ∀ v, v ∈ r.occurrences → valueCheck w d a.referenceContract v = true
  | .known false => True
  | _ => False

def H (w : World) : Prop :=
  w.tree = sourceCommit ∧ w.catalogue = catalogueBlob ∧ w.interpretationDigest = profileDigest

def eligibility (w : World) (r : FeatureRow) : Prop :=
  r.frame = w.frame.key ∧ r.feature = w.root.identity ∧
  r.populationStatus = .known ∧ w.root ∈ w.declarations

structure D (w : World) (r : FeatureRow) : Prop where
  binding : eligibility w r
  uniqueDeclarations : (w.declarations.map AttributeRow.identity).Nodup
  domainsUnique : (w.domains.map DomainRow.identity).Nodup
  sourceEntity : ∃ t, lookup TypeRow.identity w.sourceType w.types = some t ∧
    t.kind = .entity ∧ t.abstract = false
  declared : ∀ a, a ∈ w.declarations → prepared w a
  nonemptyApplicable : ∃ a, a ∈ w.declarations ∧ interpret w.frame a.applicability = .known true
  allApplicable : ∀ a, a ∈ w.declarations → localCheck w r a

structure Parent (w : World) (r : FeatureRow) : Prop where
  explicit :
    ∀ a, a ∈ w.declarations → stableAccessDomain w a ∧ 0 ≤ a.minimum ∧
      ∃ d, lookup DomainRow.identity a.domain w.domains = some d ∧ domainWiring w a d
  mandatoryAndBothBounds :
    ∀ a, a ∈ w.declarations → interpret w.frame a.applicability = .known true →
    a.minimum ≤ (r.occurrences.length : Int) ∧ upperHolds a.maximum r.occurrences.length
  knownTypedValuesRequired :
    ∀ a, a ∈ w.declarations → interpret w.frame a.applicability = .known true →
    ∃ d, lookup DomainRow.identity a.domain w.domains = some d ∧
      ∀ v, v ∈ r.occurrences → valueCheck w d a.referenceContract v = true
  referenceValuesHaveExactPermittedType :
    ∀ a d v target key, a ∈ w.declarations → interpret w.frame a.applicability = .known true →
      lookup DomainRow.identity a.domain w.domains = some d → d.form = .reference target →
      v ∈ r.occurrences → v.payload = .known (.exactReference key) →
      v.domain = d.identity ∧ resolvesPermitted w a.referenceContract target key
  refinementRepresentationPreserved :
    ∀ a, a ∈ w.declarations → a.representation = w.root.representation ∧
      a.occurrenceDomain = w.root.occurrenceDomain

theorem allSelectedClausesFit (w r) (h : D w r) (a)
    (hm : a ∈ w.declarations) (ha : interpret w.frame a.applicability = .known true) :
    a.minimum ≤ (r.occurrences.length : Int) ∧ upperHolds a.maximum r.occurrences.length ∧
    (a.distinct = true → r.occurrences.Nodup) ∧
    ∃ d, lookup DomainRow.identity a.domain w.domains = some d ∧
      ∀ v, v ∈ r.occurrences → valueCheck w d a.referenceContract v = true := by
  have p := h.allApplicable a hm
  rwa [localCheck,ha] at p

theorem sameScopeEntailsParent (w r) (h : H w ∧ D w r) : Parent w r := by
  have d := h.2
  refine ⟨?_,?_,?_,?_,?_⟩
  · intro a ha
    have p := d.declared a ha
    exact ⟨p.2.2.2.2.2.2.1,p.2.2.2.2.2.1,p.2.2.2.2.2.2.2⟩
  · intro a ha happ
    have p := allSelectedClausesFit w r d a ha happ
    exact ⟨p.1,p.2.1⟩
  · intro a ha happ
    exact (allSelectedClausesFit w r d a ha happ).2.2.2
  · intro a dd v target key ha happ hd hs hv hw
    obtain ⟨d',hKey,hVal⟩ := (allSelectedClausesFit w r d a ha happ).2.2.2
    have hh := Option.some.inj (hKey.symm.trans hd)
    subst d'
    exact checkedReferenceIsExact w dd a.referenceContract v target key hs hw (hVal v hv)
  · intro a ha
    exact ⟨(d.declared a ha).2.1,(d.declared a ha).2.2.1⟩

theorem absenceCannotPassMinimum (w r a) (h : r.occurrences = [])
    (ha : a ∈ w.declarations) (hApp : interpret w.frame a.applicability = .known true)
    (required : 0 < a.minimum) : ¬ D w r := by
  intro d
  have lower := (allSelectedClausesFit w r d a ha hApp).1
  simp [h] at lower
  omega

theorem unresolvedApplicabilityBlocks (w r a) (h : interpret w.frame a.applicability = .unknown)
    (ha : a ∈ w.declarations) : ¬ D w r := by
  intro d
  have p := d.allApplicable a ha
  rwa [localCheck,h] at p


def exactRootRow (w : World) (rows : List FeatureRow) : Option FeatureRow :=
  lookup FeatureRow.feature w.root.identity rows

def groundedAttribute (w : World) (rows : List FeatureRow) : Prop :=
  ∃ r, exactRootRow w rows = some r ∧ D w r

theorem omittedFeatureCannotPass (w : World) : ¬ groundedAttribute w [] := by
  rintro ⟨r,h,_⟩
  simp [exactRootRow,lookup,sole] at h

theorem groundedImpliesParent (w : World) (rows : List FeatureRow)
    (h : H w ∧ groundedAttribute w rows) :
    ∃ r, r ∈ rows ∧ r.feature = w.root.identity ∧ Parent w r := by
  obtain ⟨r,hr,hd⟩ := h.2
  obtain ⟨hm,he⟩ := lookupExact FeatureRow.feature _ _ _ hr
  exact ⟨r,hm,he,sameScopeEntailsParent w r ⟨h.1,hd⟩⟩


theorem admittedValueHasKnownPayload (w : World) (d : DomainRow) (rc : Option Exact)
    (v : Occurrence) (h : valueCheck w d rc v = true) :
    v.domain = d.identity ∧ ∃ p, v.payload = .known p := by
  by_cases he : v.domain = d.identity
  · refine ⟨he,?_⟩
    cases hp : v.payload with
    | known p => exact ⟨p,rfl⟩
    | _ => cases hs : d.form <;> simp [valueCheck,he,hp,hs] at h
  · simp [valueCheck,he] at h

theorem nonknownPayloadOccurrenceCannotDischargeApplicable (w : World) (r : FeatureRow)
    (a : AttributeRow) (v : Occurrence) (ha : a ∈ w.declarations)
    (applies : interpret w.frame a.applicability = .known true) (hv : v ∈ r.occurrences)
    (nonknown : ∀ x, v.payload ≠ .known x) : ¬ D w r := by
  intro h
  obtain ⟨dr,_,hV⟩ := (allSelectedClausesFit w r h a ha applies).2.2.2
  obtain ⟨_,v',he⟩ := admittedValueHasKnownPayload _ _ _ _ (hV v hv)
  exact nonknown v' he

theorem knownValueWrongDomainBlocks (w : World) (r : FeatureRow) (a : AttributeRow)
    (v : Occurrence) (ha : a ∈ w.declarations)
    (applies : interpret w.frame a.applicability = .known true) (hv : v ∈ r.occurrences)
    (wrong : v.domain ≠ a.domain) : ¬ D w r := by
  intro h
  obtain ⟨dr,hd,hV⟩ := (allSelectedClausesFit w r h a ha applies).2.2.2
  have he := (lookupExact DomainRow.identity _ _ _ hd).2
  have hvD := (admittedValueHasKnownPayload _ _ _ _ (hV v hv)).1
  exact wrong (hvD.trans he)

namespace Fixture

def id (kind number revision : Nat) : Exact := ⟨⟨4,kind,number⟩,revision⟩
def instanceId : Exact := id 1 31 1
def runtimeRef : Exact := id 1 32 1
def wrongRuntimeRef : Exact := id 1 34 1
def scopeId : Exact := id 50 10 1
def contextId : Exact := id 51 87 1
def baselineId : Exact := id 52 8 1
def languageId : Exact := id 53 903 1
def intId : Exact := id 54 240 1
def boolId : Exact := id 54 241 1
def refDomainId : Exact := id 54 242 1
def refListId : Exact := id 54 243 1
def intListId : Exact := id 54 244 1
def rootId : Exact := id 55 260 1
def refinementId : Exact := id 55 261 1
def contractId : Exact := id 56 271 1
def caseParam : Exact := id 57 280 1
def permittedTypeId : Exact := id 58 301 1
def sourceTypeId : Exact := id 58 302 1
def wrongTypeId : Exact := id 58 303 1

def frameKey : FrameKey := ⟨instanceId,baselineId,contextId,scopeId,45,13,1,2,languageId⟩
def frame : Frame := ⟨frameKey,intId,boolId,[⟨caseParam,intId,.known 1⟩]⟩
def truth : Formula := ⟨languageId,boolId,.literal (.known true)⟩
def applies : Formula := ⟨languageId,boolId,.lessNamed caseParam 3⟩
def underTen : Formula := ⟨languageId,boolId,.lessValue 10⟩

def permittedType : TypeRow := ⟨permittedTypeId,.interface,true,[],0⟩
def sourceType : TypeRow := ⟨sourceTypeId,.entity,false,[permittedTypeId],1⟩
def wrongType : TypeRow := ⟨wrongTypeId,.entity,false,[],0⟩
def chosen : TargetRow := ⟨runtimeRef,sourceTypeId,baselineId,scopeId,⟨45,5,1⟩,⟨2,8⟩⟩
def nonconforming : TargetRow :=
  ⟨wrongRuntimeRef,wrongTypeId,baselineId,scopeId,⟨45,6,1⟩,⟨2,8⟩⟩
def refPolicy : ReferenceRow := ⟨contractId,permittedTypeId,.exactRevision,truth,truth,truth⟩
def refDom : DomainRow := ⟨refDomainId,.reference permittedTypeId,truth⟩
def refList : DomainRow := ⟨refListId,.list refDomainId,truth⟩
def integerDomain : DomainRow := ⟨intId,.integer,underTen⟩
def intList : DomainRow := ⟨intListId,.list intId,truth⟩
def root : AttributeRow :=
  ⟨rootId,permittedTypeId,none,[],refDomainId,refListId,0,
    ⟨.unbounded,none⟩,.list,true,false,truth,some contractId⟩
def child : AttributeRow :=
  ⟨refinementId,sourceTypeId,some rootId,[rootId],refDomainId,refListId,1,
    ⟨.finite,some 1⟩,.list,true,false,applies,some contractId⟩
def world : World :=
  ⟨sourceCommit,catalogueBlob,profileDigest,frame,sourceTypeId,root,[root,child],
   [refDom,refList,integerDomain,intList],[refPolicy],[permittedType,sourceType,wrongType],
   [chosen,nonconforming]⟩
def occurrence : Occurrence := ⟨refDomainId,.known (.exactReference runtimeRef)⟩
def validRow : FeatureRow := ⟨frameKey,rootId,.known,[occurrence]⟩

theorem rootPrepared : prepared world root := by
  unfold prepared
  refine ⟨by simp [world,root],rfl,rfl,rfl,by decide,by decide,?_,?_⟩
  · exact ⟨rfl,refList,by decide,rfl⟩
  · exact ⟨refDom,by decide,contractId,refPolicy,permittedType,rfl,by decide,rfl,rfl,by decide⟩

theorem childPrepared : prepared world child := by
  unfold prepared
  refine ⟨?_,rfl,rfl,rfl,by decide,by decide,?_,?_⟩
  · have h : child.identity ≠ world.root.identity := by decide
    simp only [h,ite_false]
    exact ⟨rfl,rfl⟩
  · exact ⟨rfl,refList,by decide,rfl⟩
  · exact ⟨refDom,by decide,contractId,refPolicy,permittedType,rfl,by decide,rfl,rfl,by decide⟩

theorem fixtureLocal (a : AttributeRow) (ha : a ∈ world.declarations) :
    localCheck world validRow a := by
  have e : a = root ∨ a = child := by simpa [world] using ha
  rcases e with rfl | rfl
  · change 0 ≤ (validRow.occurrences.length : Int) ∧
      upperHolds root.maximum validRow.occurrences.length ∧
      (root.distinct = true → validRow.occurrences.Nodup) ∧ _
    refine ⟨by decide,by decide,by decide,refDom,by decide,?_⟩
    intro v hv
    have hv' := List.mem_singleton.mp hv
    subst v
    decide
  · change 1 ≤ (validRow.occurrences.length : Int) ∧
      upperHolds child.maximum validRow.occurrences.length ∧
      (child.distinct = true → validRow.occurrences.Nodup) ∧ _
    refine ⟨by decide,by decide,by decide,refDom,by decide,?_⟩
    intro v hv
    have hv' := List.mem_singleton.mp hv
    subst v
    decide

theorem sameScopePremisesInhabited : H world ∧ D world validRow := by
  refine ⟨⟨rfl,rfl,rfl⟩,⟨?_,by decide,by decide,?_,?_,?_,fixtureLocal⟩⟩
  · unfold eligibility
    decide
  · exact ⟨sourceType,by decide,rfl,rfl⟩
  · intro a ha
    have e : a = root ∨ a = child := by simpa [world] using ha
    rcases e with rfl | rfl
    · exact rootPrepared
    · exact childPrepared
  · exact ⟨child,by decide,rfl⟩

theorem sameBoundGroundedWitness :
    H world ∧ groundedAttribute world [validRow] := by
  exact ⟨sameScopePremisesInhabited.1,validRow,by decide,sameScopePremisesInhabited.2⟩

theorem syntheticReferenceType :
    resolvesPermitted world (some contractId) permittedTypeId runtimeRef :=
  referenceTypeFromExactSource world _ _ _ (by decide)

theorem missingMandatoryRejects :
    ¬ D world {validRow with occurrences := []} := by
  apply absenceCannotPassMinimum world _ child rfl
  · decide
  · rfl
  · decide

theorem aboveMaximumRejects :
    ¬ D world {validRow with occurrences := [occurrence,occurrence]} := by
  intro h
  have check := (allSelectedClausesFit world _ h child (by decide) rfl).2.1
  exact (by decide : ¬ upperHolds child.maximum 2) check

theorem wrongReferenceTypeRejects :
    valueCheck world refDom (some contractId)
      ⟨refDomainId,.known (.exactReference wrongRuntimeRef)⟩ = false := by decide

theorem wrongExactReferenceRevisionRejects :
    valueCheck world refDom (some contractId)
      ⟨refDomainId,.known (.exactReference (id 1 32 2))⟩ = false := by decide

theorem wrongTaggedPayloadRejects :
    valueCheck world refDom (some contractId)
      ⟨refDomainId,.known (.integer 32)⟩ = false := by decide

theorem mandatoryUnknownSlotCannotQualify :
    ¬ D world {validRow with occurrences := [⟨refDomainId,.unknown⟩]} := by
  intro h
  obtain ⟨d,hd,hv⟩ := (allSelectedClausesFit world _ h child (by decide) rfl).2.2.2
  have e : d = refDom := Option.some.inj (hd.symm.trans (by decide))
  subst d
  have he := hv ⟨refDomainId,.unknown⟩ (by simp)
  exact (by decide : valueCheck world refDom (some contractId) ⟨refDomainId,.unknown⟩ ≠ true) he

def missingParamWorld : World :=
  { world with frame := { frame with parameters := [⟨caseParam,intId,.unknown⟩] } }

theorem unresolvedFrameCannotWaiveMinimum :
    ¬ D missingParamWorld {validRow with occurrences := []} := by
  apply unresolvedApplicabilityBlocks _ _ child
  · rfl
  · decide

theorem integerDomainWrongValueRejects :
    valueCheck world integerDomain none ⟨intId,.known (.integer 10)⟩ = false := by decide

theorem nestedEmptyIsOneOccurrence :
    valueCheck world intList none ⟨intListId,.known (.oneNestedIntList [])⟩ = true ∧
    ([⟨intListId,.known (.oneNestedIntList [])⟩] : List Occurrence).length = 1 := by decide

theorem capOneStillList :
    UIF.FeatureContracts.access child.representation (.known validRow.occurrences) =
      .collection .list [occurrence] := rfl


theorem finiteBoundWithoutIntegerRejected :
    ¬ upperHolds ⟨.finite,none⟩ validRow.occurrences.length := by decide

theorem wrongDomainDespiteValidReferenceRejected :
    ¬ D world {validRow with
      occurrences := [⟨intId,.known (.exactReference runtimeRef)⟩]} := by
  apply knownValueWrongDomainBlocks world _ child
    ⟨intId,.known (.exactReference runtimeRef)⟩ (by decide) (by rfl) (by simp)
  decide

end Fixture

theorem sameScopeNonvacuous : ∃ w r, H w ∧ D w r :=
  ⟨Fixture.world,Fixture.validRow,Fixture.sameScopePremisesInhabited⟩

theorem noCounterexampleSameScope :
    ¬ ∃ w r, (H w ∧ D w r) ∧ ¬ Parent w r := by
  rintro ⟨w,r,h,n⟩
  exact n (sameScopeEntailsParent w r h)

end UIF.SEM002GroundedFeature
