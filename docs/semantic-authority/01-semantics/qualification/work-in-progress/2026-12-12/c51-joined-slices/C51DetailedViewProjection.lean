import C51ProjectionVocabulary

/- Detached C51 detailed view refinement. Inputs are independently qualified
   abstract exact frame tokens, authorised model observations, and a fixed
   observer-visible inventory. This module is not an authority derivation or
   a phase-2 JSON/HTML/transport implementation. -/
namespace UIF.C51DetailedViewProjection
open UIF.DisclosureDenotation
open UIF.C51ProjectionVocabulary (facets facetCode readFacet Status)

def gateBit (g : Gate) : Bool :=
  g.grant && g.policyComplete && g.permit && g.scopeAccess &&
    g.sensitivity && g.obligations && !g.rawSecret

theorem gateBitExact (g : Gate) : gateBit g = true ↔ gateOK g := by
  simp [gateBit,gateOK,Bool.and_eq_true,and_assoc]

-- This is a readback of the already-qualified gate, not a new authorization rule.
def directBit (trusted : Request → Gate) (r : Request) : Bool :=
  gateBit (trusted r) && decide (r.facet ≠ .derivedResult) &&
  gateBit (trusted (existenceRequest r.frame))

theorem directBitExact (trusted : Request → Gate) (r : Request) :
    directBit trusted r = true ↔ directAllowed trusted r := by
  simp [directBit,directAllowed,Bool.and_eq_true,gateBitExact,and_assoc]

def inputsBit (trusted : Request → Gate) : Expr → Bool
  | .literal _ => true
  | .input r => directBit trusted r && decide (r.facet ≠ .existence)
  | .plus a b => inputsBit trusted a && inputsBit trusted b
  | .negate a => inputsBit trusted a

theorem inputsBitExact (trusted : Request → Gate) (e : Expr) :
    inputsBit trusted e = true ↔ inputsAllowed trusted e := by
  induction e <;> simp_all [inputsBit,inputsAllowed,inputAllowed,directBitExact,Bool.and_eq_true]

structure SelectedRelease where
  trusted : Request → Gate
  declassified : List DerivedRequest

def derivedBit (p : SelectedRelease) (r : DerivedRequest) : Bool :=
  gateBit (p.trusted (resultRequest r)) &&
    (inputsBit p.trusted r.expression || decide (r ∈ p.declassified))

theorem derivedBitExact (p : SelectedRelease) (r : DerivedRequest) :
    derivedBit p r = true ↔ derivedAllowed p.trusted (fun d => d ∈ p.declassified) r := by
  simp [derivedBit,derivedAllowed,Bool.and_eq_true,Bool.or_eq_true,gateBitExact,inputsBitExact]

def observe (p : SelectedRelease) (s : State) : Slot → Observation
  | .direct r =>
      if directBit p.trusted r then
        if r.facet = .existence then .existence (presence s r.frame)
        else match presence s r.frame with
          | .present => .known (s.data r)
          | .absent => .absent
          | .unknown => .unknown
      else .withheld
  | .derived d =>
      if derivedBit p d then
        match eval d.expression s with | some v => .known v | none => .unknown
      else .withheld

theorem observeIsModel (p : SelectedRelease) (s : State) (slot : Slot) :
    observe p s slot = observeSlot p.trusted (fun d => d ∈ p.declassified) s slot := by
  cases slot with
  | direct r =>
    by_cases he : directAllowed p.trusted r
    · by_cases hf : r.facet = .existence <;>
        cases hr : presence s r.frame <;>
        simp [observe,observeSlot,observeDirect,he,hf,hr,(directBitExact _ _).mpr he]
    · have h : directBit p.trusted r ≠ true := (not_congr (directBitExact _ _)).mpr he
      simp [observe,observeSlot,observeDirect,he,h]
  | derived r =>
    by_cases he : derivedAllowed p.trusted (fun d => d ∈ p.declassified) r
    · cases hz : eval r.expression s <;>
        simp [observe,observeSlot,observeDerived,he,hz,(derivedBitExact _ _).mpr he]
    · have h : derivedBit p r ≠ true := (not_congr (derivedBitExact _ _)).mpr he
      simp [observe,observeSlot,observeDerived,he,h]

-- The representative payloads here are normalized catalogue values:
-- exact revision identities/refs and cryptographic fingerprints use opaque
-- natural tokens, not interchangeable IDs or proofs of authenticity.
inductive Atom where
  | exactIdentity : Nat → Atom
  | payloadScalar : Int → Atom
  | valueStatus : Status → Atom
  | populationSize : Nat → Atom
  | provenanceRef : Nat → Atom
  | fingerprint : Nat → Atom
  | relatedRef : Nat → Atom
  | derivedScalar : Int → Atom
  deriving DecidableEq

inductive Meaning where
  | withheld
  | existence : Presence → Meaning
  | absent
  | unresolved
  | exposed : Atom → Meaning
  deriving DecidableEq

def unsigned (k : Nat → Atom) (i : Int) : Option Atom :=
  if 0 ≤ i then some (k i.toNat) else none

def facetAtom (f : Facet) (i : Int) : Option Atom :=
  match f with
  | .existence => none
  | .identity => unsigned .exactIdentity i
  | .payload => some (.payloadScalar i)
  | .status => (UIF.C51ProjectionVocabulary.statusFromToken i).map .valueStatus
  | .cardinality => unsigned .populationSize i
  | .provenance => unsigned .provenanceRef i
  | .digest => unsigned .fingerprint i
  | .relationship => unsigned .relatedRef i
  | .derivedResult => some (.derivedScalar i)

def denoted (f : Facet) : Observation → Option Meaning
  | .withheld => some .withheld
  | .existence e => if f = .existence then some (.existence e) else none
  | .absent => some .absent
  | .unknown => some .unresolved
  | .known n => (facetAtom f n).map .exposed

def statusToken : Status → Int
  | .known => 0
  | .unknown => 1
  | .absent => 2
  | .withheld => 3
  | .notApplicable => 4
  | .invalid => 5

theorem statusTokenExact (i : Int) (a : Status)
    (h : UIF.C51ProjectionVocabulary.statusFromToken i = some a) :
    statusToken a = i := by
  by_cases h0 : i = 0 <;> by_cases h1 : i = 1 <;> by_cases h2 : i = 2 <;>
    by_cases h3 : i = 3 <;> by_cases h4 : i = 4 <;> by_cases h5 : i = 5 <;>
    simp_all [UIF.C51ProjectionVocabulary.statusFromToken,statusToken] <;> subst a <;> rfl

def atomToken : Atom → Int
  | .exactIdentity n | .populationSize n | .provenanceRef n | .fingerprint n | .relatedRef n => Int.ofNat n
  | .payloadScalar n | .derivedScalar n => n
  | .valueStatus s => statusToken s

theorem unsignedPreservesToken (k : Nat → Atom) (hk : ∀ n, atomToken (k n) = Int.ofNat n)
    (i : Int) (a : Atom) (h : unsigned k i = some a) : atomToken a = i := by
  by_cases hi : 0 ≤ i
  · have ha : k i.toNat = a := by simpa [unsigned,hi] using h
    rw [← ha,hk]
    exact Int.toNat_of_nonneg hi
  · simp [unsigned,hi] at h

theorem typedFacetPreservesToken (f : Facet) (i : Int) (a : Atom)
    (h : facetAtom f i = some a) : atomToken a = i := by
  cases f with
  | existence => simp [facetAtom] at h
  | identity => exact unsignedPreservesToken _ (fun _ => rfl) i a h
  | cardinality => exact unsignedPreservesToken _ (fun _ => rfl) i a h
  | provenance => exact unsignedPreservesToken _ (fun _ => rfl) i a h
  | digest => exact unsignedPreservesToken _ (fun _ => rfl) i a h
  | relationship => exact unsignedPreservesToken _ (fun _ => rfl) i a h
  | payload => simp [facetAtom] at h; simp [← h,atomToken]
  | derivedResult => simp [facetAtom] at h; simp [← h,atomToken]
  | status =>
    unfold facetAtom at h
    cases he : UIF.C51ProjectionVocabulary.statusFromToken i with
    | none => simp [he] at h
    | some s =>
      have hsa : Atom.valueStatus s = a := by simpa [he] using h
      rw [← hsa]
      exact statusTokenExact i s he

def modelMeaning : Meaning → Observation
  | .withheld => .withheld
  | .existence p => .existence p
  | .absent => .absent
  | .unresolved => .unknown
  | .exposed a => .known (atomToken a)

theorem normalizationRetainsModelValue (f : Facet) (o : Observation) (z : Meaning)
    (h : denoted f o = some z) : modelMeaning z = o := by
  cases o with
  | withheld => simp [denoted] at h; simp [← h,modelMeaning]
  | absent => simp [denoted] at h; simp [← h,modelMeaning]
  | unknown => simp [denoted] at h; simp [← h,modelMeaning]
  | existence p =>
    by_cases hf : f = .existence
    · simp [denoted,hf] at h; simp [← h,modelMeaning]
    · simp [denoted,hf] at h
  | known i =>
    unfold denoted at h
    cases he : facetAtom f i with
    | none => simp [he] at h
    | some a =>
      have hsa : Meaning.exposed a = z := by simpa [he] using h
      rw [← hsa,modelMeaning,typedFacetPreservesToken f i a he]

structure PublicSlot where
  label : Nat
  internal : Slot

def PublicSlot.facet (s : PublicSlot) : Facet :=
  match s.internal with | .direct r => r.facet | .derived _ => .derivedResult

structure Inventory where
  -- The edition, title and metadata below are independently designated public
  -- bindings, not views of the model's observer, exact target or internal frame.
  edition : Nat
  title : String
  metadata : List (String × String)
  cells : List PublicSlot

def Inventory.shapeOK (p : Inventory) : Bool :=
  (p.cells.map PublicSlot.facet == facets) && decide ((p.cells.map PublicSlot.label).Nodup)

structure VisibleRow where
  label : Nat
  facet : Facet
  meaning : Meaning
  deriving DecidableEq

def normalize (f : Slot → Observation) : List PublicSlot → Option (List VisibleRow)
  | [] => some []
  | a :: as =>
    match denoted a.facet (f a.internal), normalize f as with
    | some x, some xs => some (⟨a.label,a.facet,x⟩ :: xs)
    | _, _ => none

theorem normalizeShape (f : Slot → Observation) (xs : List PublicSlot) (rows : List VisibleRow)
    (h : normalize f xs = some rows) :
    (rows.map (fun r => (r.label,r.facet))) = xs.map (fun a => (a.label,a.facet)) := by
  induction xs generalizing rows with
  | nil =>
    have he : [] = rows := Option.some.inj h
    simp [← he]
  | cons a as ih =>
    cases ha : denoted a.facet (f a.internal) with
    | none => simp [normalize,ha] at h
    | some x =>
      cases ht : normalize f as with
      | none => simp [normalize,ha,ht] at h
      | some ys =>
        simp only [normalize,ha,ht,Option.some.injEq] at h
        subst rows
        simp only [List.map_cons, List.cons.injEq, true_and]
        exact ih ys ht

theorem normalizeReadsExactObservations (f : Slot → Observation)
    (xs : List PublicSlot) (rows : List VisibleRow) (h : normalize f xs = some rows) :
    rows.map (fun cell => modelMeaning cell.meaning) = xs.map (fun slot => f slot.internal) := by
  induction xs generalizing rows with
  | nil =>
    have he : [] = rows := Option.some.inj h
    simp [← he]
  | cons a as ih =>
    cases ha : denoted a.facet (f a.internal) with
    | none => simp [normalize,ha] at h
    | some x =>
      cases ht : normalize f as with
      | none => simp [normalize,ha,ht] at h
      | some ys =>
        simp only [normalize,ha,ht,Option.some.injEq] at h
        subst rows
        simp only [List.map_cons, List.cons.injEq]
        exact ⟨normalizationRetainsModelValue a.facet _ x ha,ih ys ht⟩

def projection (p : Inventory) (r : SelectedRelease) (s : State) :=
  if p.shapeOK then normalize (observe r s) p.cells else none

noncomputable def abstractProjection (p : Inventory) (r : SelectedRelease) (s : State) :=
  if p.shapeOK then normalize (observeSlot r.trusted (fun d => d ∈ r.declassified) s) p.cells
  else none

theorem projectionIsModel (p : Inventory) (r : SelectedRelease) (s : State) :
    projection p r s = abstractProjection p r s := by
  have h : observe r s = observeSlot r.trusted (fun d => d ∈ r.declassified) s := by
    funext slot
    exact observeIsModel r s slot
  simp [projection,abstractProjection,h]

theorem projectionExactInventory (p : Inventory) (r : SelectedRelease) (s : State)
    (rows : List VisibleRow) (h : projection p r s = some rows) :
    (rows.map (fun cell => (cell.label,cell.facet))) =
      p.cells.map (fun slot => (slot.label,slot.facet)) ∧
    rows.map VisibleRow.facet = facets ∧ rows.length = 9 := by
  by_cases hp : p.shapeOK = true
  · have hg : normalize (observe r s) p.cells = some rows := by simpa [projection,hp] using h
    have hx := normalizeShape (observe r s) p.cells rows hg
    have hy : rows.map VisibleRow.facet = p.cells.map PublicSlot.facet := by
      simpa [List.map_map,Function.comp_def] using congrArg (List.map Prod.snd) hx
    have hz : p.cells.map PublicSlot.facet = facets := by
      simpa [Inventory.shapeOK,Bool.and_eq_true] using ((Bool.and_eq_true _ _).mp hp).1
    have hc := hy.trans hz
    have hl : rows.length = 9 := by
      simpa [facets] using congrArg List.length hc
    exact ⟨hx,hc,hl⟩
  · simp [projection,hp] at h

-- Distinct controlled vocabularies for the two semantic presentation ASTs.
-- There is no arbitrary free text from internal candidate cells or errors.
structure HumanCell where
  heading : Nat
  displayFacet : String
  text : String
  annotation : Option Atom
  deriving DecidableEq

structure MachineCell where
  key : Nat
  field : String
  disposition : String
  value : Option Atom
  deriving DecidableEq

def humanCode : Meaning → String × Option Atom
  | .withheld => ("Withheld",none)
  | .existence .present => ("Exists",none)
  | .existence .absent => ("Does not exist",none)
  | .existence .unknown => ("Existence unconfirmed",none)
  | .absent => ("Absent",none)
  | .unresolved => ("Unresolved",none)
  | .exposed a => ("Released",some a)
def readHumanCode : String → Option Atom → Option Meaning
  | "Withheld",none => some .withheld
  | "Exists",none => some (.existence .present)
  | "Does not exist",none => some (.existence .absent)
  | "Existence unconfirmed",none => some (.existence .unknown)
  | "Absent",none => some .absent
  | "Unresolved",none => some .unresolved
  | "Released",some a => some (.exposed a)
  | _,_ => none

def machineCode : Meaning → String × Option Atom
  | .withheld => ("withheld",none)
  | .existence .present => ("exists.present",none)
  | .existence .absent => ("exists.absent",none)
  | .existence .unknown => ("exists.unknown",none)
  | .absent => ("absent",none)
  | .unresolved => ("unknown",none)
  | .exposed a => ("known",some a)
def readMachineCode : String → Option Atom → Option Meaning
  | "withheld",none => some .withheld
  | "exists.present",none => some (.existence .present)
  | "exists.absent",none => some (.existence .absent)
  | "exists.unknown",none => some (.existence .unknown)
  | "absent",none => some .absent
  | "unknown",none => some .unresolved
  | "known",some a => some (.exposed a)
  | _,_ => none

def humanOf (r : VisibleRow) : HumanCell :=
  let (w,a) := humanCode r.meaning
  ⟨r.label,facetCode r.facet,w,a⟩
def machineOf (r : VisibleRow) : MachineCell :=
  let (w,a) := machineCode r.meaning
  ⟨r.label,facetCode r.facet,w,a⟩

def humanMeaning (r : HumanCell) : Option VisibleRow := do
  let f ← readFacet r.displayFacet
  let m ← readHumanCode r.text r.annotation
  pure ⟨r.heading,f,m⟩
def machineMeaning (r : MachineCell) : Option VisibleRow := do
  let f ← readFacet r.field
  let m ← readMachineCode r.disposition r.value
  pure ⟨r.key,f,m⟩

theorem humanRoundTrip (r : VisibleRow) : humanMeaning (humanOf r) = some r := by
  rcases r with ⟨l,f,m⟩
  cases f <;> cases m <;> try rfl
  all_goals rename_i p; cases p <;> rfl
theorem machineRoundTrip (r : VisibleRow) : machineMeaning (machineOf r) = some r := by
  rcases r with ⟨l,f,m⟩
  cases f <;> cases m <;> try rfl
  all_goals rename_i p; cases p <;> rfl

structure HumanView where
  title : String
  edition : Nat
  displayedRows : Nat
  metadata : List (String × String)
  problemText : Option String
  rows : List HumanCell
  deriving DecidableEq

structure MachineView where
  viewName : String
  edition : Nat
  count : Nat
  metadata : List (String × String)
  errorCode : Option String
  records : List MachineCell
  deriving DecidableEq

def humanView (p : Inventory) (rs : List VisibleRow) : HumanView :=
  ⟨p.title,p.edition,p.cells.length,p.metadata,none,rs.map humanOf⟩
def machineView (p : Inventory) (rs : List VisibleRow) : MachineView :=
  ⟨p.title,p.edition,p.cells.length,p.metadata,none,rs.map machineOf⟩

def verify (p : Inventory) (r : SelectedRelease) (s : State) (h : HumanView) (m : MachineView) : Bool :=
  match projection p r s with
  | none => false
  | some rows => (h == humanView p rows) && (m == machineView p rows)

theorem humanRecordsExact (rs : List VisibleRow) :
    (rs.map humanOf).mapM humanMeaning = some rs := by
  induction rs with
  | nil => rfl
  | cons a as ih => simp [List.mapM_cons,humanRoundTrip,ih]
theorem machineRecordsExact (rs : List VisibleRow) :
    (rs.map machineOf).mapM machineMeaning = some rs := by
  induction rs with
  | nil => rfl
  | cons a as ih => simp [List.mapM_cons,machineRoundTrip,ih]

theorem verifiedViewsCorrespond (p : Inventory) (r : SelectedRelease) (s : State)
    (h : HumanView) (m : MachineView) (hv : verify p r s h m = true) :
    ∃ rows, abstractProjection p r s = some rows ∧
       h = humanView p rows ∧ m = machineView p rows ∧
       h.rows.mapM humanMeaning = some rows ∧ m.records.mapM machineMeaning = some rows ∧
       rows.map VisibleRow.facet = facets ∧ rows.length = 9 := by
  cases he : projection p r s with
  | none => simp [verify,he] at hv
  | some rows =>
    have hz : h = humanView p rows ∧ m = machineView p rows := by
      simpa [verify,he,Bool.and_eq_true] using hv
    have hs := (projectionExactInventory p r s rows he).2
    refine ⟨rows,?_,hz.1,hz.2,?_,?_,hs.1,hs.2⟩
    · exact (projectionIsModel p r s).symm.trans he
    · rw [hz.1]; exact humanRecordsExact rows
    · rw [hz.2]; exact machineRecordsExact rows

theorem verifiedViewMetadataExactlyPinned (p : Inventory) (r : SelectedRelease) (s : State)
    (h : HumanView) (m : MachineView) (hv : verify p r s h m = true) :
    h.title = p.title ∧ m.viewName = p.title ∧ h.metadata = p.metadata ∧ m.metadata = p.metadata ∧
      h.problemText = none ∧ m.errorCode = none ∧ h.displayedRows = 9 ∧ m.count = 9 := by
  obtain ⟨rows,hm,rfl,rfl,_,_,facetOK,len⟩ := verifiedViewsCorrespond p r s h m hv
  have he := projectionExactInventory p r s rows ((projectionIsModel _ _ _).trans hm)
  have hn : p.cells.length = 9 := by
    have hl : rows.length = p.cells.length := by
      simpa using congrArg List.length he.1
    exact hl.symm.trans len
  simp [humanView,machineView,hn]

theorem exactRenderingValidates (p : Inventory) (r : SelectedRelease) (s : State)
    (rows : List VisibleRow) (h : projection p r s = some rows) :
    verify p r s (humanView p rows) (machineView p rows) = true := by
  simp [verify,h]

theorem bothViewsReadBackExactModelObservations (p : Inventory) (r : SelectedRelease) (s : State)
    (h : HumanView) (m : MachineView) (hv : verify p r s h m = true) :
    (h.rows.mapM humanMeaning).map (List.map (fun cell => modelMeaning cell.meaning)) =
      some (observeAll r.trusted (fun d => d ∈ r.declassified) (p.cells.map PublicSlot.internal) s) ∧
    (m.records.mapM machineMeaning).map (List.map (fun cell => modelMeaning cell.meaning)) =
      some (observeAll r.trusted (fun d => d ∈ r.declassified) (p.cells.map PublicSlot.internal) s) := by
  obtain ⟨rows,hm,_,_,hh,hr,_,_⟩ := verifiedViewsCorrespond p r s h m hv
  by_cases hp : p.shapeOK = true
  · have hn : normalize (observeSlot r.trusted (fun d => d ∈ r.declassified) s) p.cells = some rows := by
      simpa [abstractProjection,hp] using hm
    have hl := normalizeReadsExactObservations _ _ _ hn
    simp [hh,hr,hl,observeAll,List.map_map,Function.comp_def]
  · simp [abstractProjection,hp] at hm

#print axioms gateBitExact
#print axioms observeIsModel
#print axioms normalizationRetainsModelValue
#print axioms projectionIsModel
#print axioms projectionExactInventory
#print axioms humanRoundTrip
#print axioms machineRoundTrip
#print axioms verifiedViewsCorrespond
#print axioms verifiedViewMetadataExactlyPinned
#print axioms exactRenderingValidates
#print axioms bothViewsReadBackExactModelObservations

end UIF.C51DetailedViewProjection
