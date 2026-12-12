import GreenfieldCapacity

namespace UIF.GreenfieldCapacity.Prospective
open UIF.GreenfieldCapacity

inductive Kind where
  | entity | relation | value | «interface»
  deriving DecidableEq

structure TypeDecl where
  exactId : Nat
  kind : Kind
  abstract : Bool
  scheme : Nat
  rank : Nat
  parents : List Nat
  deriving DecidableEq

structure Subject where
  namespaceId : Nat
  recordKind : Nat
  logicalId : Nat
  deriving DecidableEq

structure Instance where
  subject : Subject
  revision : Nat
  typeId : Nat
  deriving DecidableEq

structure Member where
  baseline : Nat
  partition : Nat
  subject : Subject
  revision : Nat
  deriving DecidableEq

structure LogicalRef where
  baseline : Nat
  partition : Nat
  subject : Subject
  validAt : Int
  knownAt : Int
  deriving DecidableEq

structure Meta where
  epoch : Nat
  timeScale : Nat
  tickNum : Nat
  tickDen : Nat
  intLower : Int
  intUpper : Int
  decimalDigits : Nat
  deriving DecidableEq

structure UnitDecl where
  exactId : Nat
  dimension : Nat
  basis : Nat
  scaleQuanta : Nat
  deriving DecidableEq

structure Quantity where
  unitId : Nat
  difference : Bool
  amount : Nat
  deriving DecidableEq

structure Resource where
  exactId : Nat
  instanceRef : LogicalRef
  capabilities : List Nat
  allocationDomain : Nat
  exclusive : Bool
  dimension : Nat
  basis : Nat
  capacity : Option Quantity
  deriving DecidableEq

inductive LeaseState where
  | issued | released | revoked
  deriving DecidableEq

structure Lease where
  exactId : Nat
  resourceId : Nat
  scope : Nat
  journal : Nat
  sequence : Nat
  recordedAt : Int
  issuedAt : Int
  validity : Period
  fencingToken : Nat
  state : LeaseState
  quantity : Option Quantity
  deriving DecidableEq

structure Frame where
  baseline : Nat
  partition : Nat
  validAt : Int
  knownAt : Int
  journal : Nat
  watermark : Nat
  deriving DecidableEq

structure World where
  metaProfile : Meta
  seedQuantum : Nat × Nat
  frame : Frame
  defs : List TypeDecl
  instances : List Instance
  members : List Member
  capabilityIds : List Nat
  units : List UnitDecl
  resources : List Resource
  sourceJournal : List Lease
  submitted : List Lease

def pick {α : Type} : List α → Option α
  | [a] => some a
  | _ => none

def typeById (w : World) (i : Nat) : Option TypeDecl :=
  pick (w.defs.filter (fun x => decide (x.exactId = i)))

def typeOK (w : World) (t : TypeDecl) : Bool :=
  (if t.kind = .«interface» then t.abstract else true) &&
  decide t.parents.Nodup &&
  t.parents.all (fun p => match typeById w p with
    | none => false
    | some d => decide (d.rank < t.rank ∧ d.scheme = t.scheme ∧
          (d.kind = t.kind ∨ d.kind = .«interface»)))

def resolve (w : World) (r : LogicalRef) : Option Instance := do
  if !(decide (r.baseline = w.frame.baseline ∧ r.partition = w.frame.partition ∧
       r.validAt = w.frame.validAt ∧ r.knownAt = w.frame.knownAt)) then none else
  let m ← pick (w.members.filter (fun m =>
    decide (m.baseline = r.baseline ∧ m.partition = r.partition ∧ m.subject = r.subject)))
  pick (w.instances.filter (fun i => decide (i.subject = m.subject ∧ i.revision = m.revision)))

def concreteEntity (w : World) (i : Instance) : Bool :=
  match typeById w i.typeId with
  | none => false
  | some t => decide (t.kind = .entity ∧ t.abstract = false)

-- A common positive unit quantum is chosen before ordinary unit definitions.
-- Fixed scaleQuanta represents exact integral multiples of this quantum (no rounding).
def normalize (w : World) (r : Resource) (q : Quantity) : Option Nat := do
  let unit ← pick (w.units.filter (fun u => decide (u.exactId = q.unitId)))
  if q.difference && decide (0 < unit.scaleQuanta ∧ 0 < q.amount ∧
        unit.dimension = r.dimension ∧ unit.basis = r.basis)
  then some (unit.scaleQuanta * q.amount)
  else none

def cap (w : World) (r : Resource) : Option Nat :=
  if r.exclusive then
    if r.capacity.isNone then some 1 else none
  else r.capacity.bind (normalize w r)

def leaseWeight (w : World) (r : Resource) (l : Lease) : Option Nat :=
  if r.exclusive then
    if l.quantity.isNone then some 1 else none
  else l.quantity.bind (normalize w r)

def visible (f : Frame) (l : Lease) : Bool :=
  decide (l.journal = f.journal ∧ l.sequence ≤ f.watermark ∧ l.recordedAt ≤ f.knownAt)

def expected (w : World) : List Lease := w.sourceJournal.filter (visible w.frame)

def rosterOK (w : World) : Bool :=
  let exp := expected w
  decide ((w.sourceJournal.map Lease.exactId).Nodup ∧
    (w.sourceJournal.map (fun l => (l.journal,l.sequence))).Nodup ∧
    (w.submitted.map Lease.exactId).Nodup) &&
  exp.all (fun x => decide (x ∈ w.submitted)) &&
  w.submitted.all (fun x => decide (x ∈ exp))

def resourceOK (w : World) (r : Resource) : Bool :=
  (match resolve w r.instanceRef with
    | none => false
    | some i => concreteEntity w i) &&
  !r.capabilities.isEmpty &&
  decide r.capabilities.Nodup &&
  r.capabilities.all (fun c => decide (c ∈ w.capabilityIds)) &&
  (cap w r).isSome

def leaseOK (w : World) (l : Lease) : Bool :=
  decide (l.scope = w.frame.partition ∧ l.issuedAt ≤ l.recordedAt ∧
    l.issuedAt ≤ l.validity.start ∧ l.state = .issued) &&
  l.validity.valid &&
  match pick (w.resources.filter (fun r => decide (r.exactId = l.resourceId))) with
  | none => false
  | some r => (leaseWeight w r l).isSome

-- Stronger prospective discipline of strictly increasing fences in exact
-- same-journal issue sequence. No issuance or exercise authorization inferred.
def fencesOK (ls : List Lease) : Bool :=
  ls.all (fun a => ls.all (fun b =>
    if a.resourceId = b.resourceId ∧ a.sequence < b.sequence
    then decide (a.fencingToken < b.fencingToken) else true))

def structuralOK (w : World) : Bool :=
  decide (0 < w.metaProfile.tickNum ∧ 0 < w.metaProfile.tickDen ∧
    w.metaProfile.intLower ≤ w.metaProfile.intUpper ∧ 0 < w.metaProfile.decimalDigits ∧
    w.seedQuantum = (w.metaProfile.tickNum,w.metaProfile.tickDen)) &&
  !w.resources.isEmpty && !w.submitted.isEmpty &&
  decide ((w.defs.map TypeDecl.exactId).Nodup ∧
    (w.units.map UnitDecl.exactId).Nodup ∧
    (w.members.map (fun m => (m.baseline,m.partition,m.subject))).Nodup ∧
    (w.resources.map Resource.exactId).Nodup ∧
    (w.resources.map Resource.allocationDomain).Nodup ∧
    (w.resources.map (fun r => r.instanceRef.subject)).Nodup) &&
  w.defs.all (typeOK w) &&
  rosterOK w &&
  w.resources.all (resourceOK w) &&
  w.submitted.all (leaseOK w) &&
  fencesOK w.submitted

def demands (w : World) (r : Resource) : List Demand :=
  w.submitted.filterMap (fun l =>
    if l.resourceId = r.exactId ∧ l.state = .issued then
      (leaseWeight w r l).map (fun a => ⟨l.validity,a⟩)
    else none)

def boundaryOK (w : World) (r : Resource) : Bool :=
  match cap w r with
  | none => false
  | some capacity =>
    let ds := demands w r
    (candidates ds).all (fun b => decide (load b ds ≤ capacity))

def joint (w : World) : Prop :=
  structuralOK w = true ∧
  ∀ r, r ∈ w.resources → ∃ capacity, cap w r = some capacity ∧
    ∀ t, load t (demands w r) ≤ capacity

theorem validAtEverySegment (w : World)
    (hs : structuralOK w = true)
    (hb : ∀ r, r ∈ w.resources → boundaryOK w r = true) : joint w := by
  refine ⟨hs,?_⟩
  intro r hr
  have ht := hb r hr
  cases hc : cap w r with
  | none => simp [boundaryOK,hc] at ht
  | some capacity =>
    refine ⟨capacity,rfl,(allSegmentsIff _ _).mpr ?_⟩
    intro t hv
    have hcheck : (candidates (demands w r)).all
      (fun b => decide (load b (demands w r) ≤ capacity)) = true := by
      simpa [boundaryOK,hc] using ht
    exact of_decide_eq_true (List.all_eq_true.mp hcheck t hv)

def sA : Subject := ⟨4,1,31⟩
def sB : Subject := ⟨4,1,32⟩
def refA : LogicalRef := ⟨8,10,sA,2,1⟩
def refB : LogicalRef := ⟨8,10,sB,2,1⟩
def shared : Resource :=
  ⟨101,refA,[701],21,false,5,19,some ⟨20,true,5⟩⟩
def exclusive : Resource :=
  ⟨102,refB,[702],22,true,5,19,none⟩

-- Source roster, fixed before and independently from submitted records.
def adoptedSource : List Lease :=
  [⟨401,101,10,45,1,1,0,⟨2,.finite 5⟩,1,.issued,some ⟨10,true,1⟩⟩,
   ⟨402,101,10,45,2,1,1,⟨4,.finite 6⟩,2,.issued,some ⟨20,true,3⟩⟩,
   ⟨403,101,10,45,3,1,1,⟨6,.finite 8⟩,3,.issued,some ⟨20,true,4⟩⟩,
   ⟨404,102,10,45,4,1,0,⟨2,.finite 4⟩,1,.issued,none⟩,
   ⟨405,102,10,45,5,1,1,⟨4,.finite 8⟩,2,.issued,none⟩,
   ⟨406,101,10,45,6,1,1,⟨4,.finite 6⟩,4,.issued,some ⟨20,true,5⟩⟩]

-- Independently listed submitted set, deliberately in another storage order.
def offeredRows : List Lease :=
  [⟨405,102,10,45,5,1,1,⟨4,.finite 8⟩,2,.issued,none⟩,
   ⟨403,101,10,45,3,1,1,⟨6,.finite 8⟩,3,.issued,some ⟨20,true,4⟩⟩,
   ⟨401,101,10,45,1,1,0,⟨2,.finite 5⟩,1,.issued,some ⟨10,true,1⟩⟩,
   ⟨404,102,10,45,4,1,0,⟨2,.finite 4⟩,1,.issued,none⟩,
   ⟨402,101,10,45,2,1,1,⟨4,.finite 6⟩,2,.issued,some ⟨20,true,3⟩⟩]

def prototype : World where
  metaProfile := ⟨900,901,1,1000,-1000,1000,12⟩
  seedQuantum := (1,1000)
  frame := ⟨8,10,2,1,45,5⟩
  defs := [⟨301,.«interface»,true,44,0,[]⟩,⟨302,.entity,false,44,1,[301]⟩]
  instances := [⟨sA,11,302⟩,⟨sA,12,302⟩,⟨sB,13,302⟩]
  members := [⟨8,10,sA,11⟩,⟨8,11,sA,12⟩,⟨8,10,sB,13⟩]
  capabilityIds := [701,702]
  units := [⟨10,5,19,2⟩,⟨20,5,19,1⟩]
  resources := [shared,exclusive]
  sourceJournal := adoptedSource
  submitted := offeredRows

theorem structureNonempty : structuralOK prototype = true := by
  decide

theorem witnessJoint : joint prototype := by
  apply validAtEverySegment prototype structureNonempty
  intro r hr
  change r ∈ [shared,exclusive] at hr
  simp only [List.mem_cons,List.not_mem_nil,or_false] at hr
  rcases hr with h | h <;> subst r <;> decide

theorem sourceAndOffersNotSameOrder :
    (expected prototype).map Lease.exactId = [401,402,403,404,405] ∧
    prototype.submitted.map Lease.exactId = [405,403,401,404,402] := by
  decide

-- At t=4, two compatible shares exactly saturate one domain while precisely
-- one of two adjacent [start,stop) exclusive leases consumes the other.
theorem bothKindsNonvacuous :
    load 4 (demands prototype shared) = 5 ∧
    load 4 (demands prototype exclusive) = 1 := by decide

theorem scopeDoesNotFallBack :
    (resolve prototype refA).map Instance.revision = some 11 ∧
    resolve prototype {refA with partition := 11} = none := by decide

theorem omittedLeaseNotClosed :
    rosterOK {prototype with submitted := offeredRows.drop 1} = false := by decide

theorem sameTimeBeyondWatermarkNotVisible :
    (expected prototype).length = 5 ∧
    (expected {prototype with frame := {prototype.frame with watermark := 6}}).length = 6 := by decide

#print axioms validAtEverySegment
#print axioms structureNonempty
#print axioms witnessJoint
#print axioms sourceAndOffersNotSameOrder
#print axioms bothKindsNonvacuous
#print axioms scopeDoesNotFallBack
#print axioms omittedLeaseNotClosed
#print axioms sameTimeBeyondWatermarkNotVisible

end UIF.GreenfieldCapacity.Prospective
