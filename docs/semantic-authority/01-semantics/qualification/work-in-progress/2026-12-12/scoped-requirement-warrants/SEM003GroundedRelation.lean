import SEM003CataloguePins
import E67RelationPopulation
import SEM002GroundedFeature
import SEM001CanonicalWarrant

set_option warningAsError true
/- RC4.2 SEM-003, selected direct greenfield n-ary relation fragment:
   qualified concrete relation kind, independently pinned exact source/binding
   population, internal exactRevision entity participants, logical participant
   distinctness, and within-role nonnegative ordinals. Inverse counts and
   arbitrary RelationType.uniqueness predicates are separate obligations. -/
namespace UIF.SEM003GroundedRelation
open UIF.E67ReferenceDenotation (Exact sole soleIff)
open UIF.E67RelationPopulation (RelationRow RoleDecl Binding ResolvedParticipant
  qualified roleRows roleOK)
open UIF.SEM002GroundedFeature (FrameKey TargetRow TypeRow ReferenceRow BoundFields BoundTag
  lookup resolveTarget active ancestryCheck Ancestry referenceCheck)
open UIF.SEM003CataloguePins (sourceCommit catalogueBlob profileDigest)

inductive Kind where | relation | entity | «interface» | value
  deriving DecidableEq

structure TypeProjection where
  identity : Exact
  kind : Kind
  abstract : Bool
  deriving DecidableEq

structure RelationTypeProjection where
  identity : Exact
  typeDefinition : Exact
  deriving DecidableEq

structure RawRole where
  identity : Exact
  owner : Exact
  participantType : Exact
  minimum : Int
  maximum : BoundFields
  ordered : Bool
  distinct : Bool
  referenceContract : Exact
  deriving DecidableEq

structure RawBinding where
  identity : Exact
  owner : Exact
  role : Exact
  participant : Exact
  position : Option Int
  deriving DecidableEq

def decodeMaximum (b : BoundFields) : Option (Option Nat) :=
  match b.tag,b.maximum with
  | .finite,some n => if n < 0 then none else some (some n.toNat)
  | .unbounded,none => some none
  | _,_ => none

def decodePosition : Option Int → Option (Option Nat)
  | none => some none
  | some n => if n < 0 then none else some (some n.toNat)

def decodeRole (r : RawRole) : Option RoleDecl := do
  if r.minimum < 0 then none else
    let maximum ← decodeMaximum r.maximum
    some ⟨r.identity,r.owner,r.participantType,r.minimum.toNat,maximum,
      r.ordered,r.distinct,r.referenceContract⟩

def decodeBinding (r : RawBinding) : Option Binding := do
  let p ← decodePosition r.position
  some ⟨r.identity,r.owner,r.role,r.participant,p⟩

structure RawOffering where
  frame : FrameKey
  relation : RelationRow
  roles : List RawRole
  bindings : List RawBinding

structure Offering where
  frame : FrameKey
  relation : RelationRow
  roles : List RoleDecl
  bindings : List Binding

def fromRaw (o : RawOffering) : Option Offering := do
  let roles ← o.roles.mapM decodeRole
  let bindings ← o.bindings.mapM decodeBinding
  some ⟨o.frame,o.relation,roles,bindings⟩

structure World where
  tree : String
  catalogue : String
  interpretationDigest : String
  inputs : UIF.SEM002GroundedFeature.World
  relation : RelationRow
  relationType : RelationTypeProjection
  typeDefinition : TypeProjection
  expectedRoles : List RoleDecl
  expectedBindings : List Binding

def H (w : World) : Prop :=
  w.tree = sourceCommit ∧ w.catalogue = catalogueBlob ∧ w.interpretationDigest = profileDigest

-- Constructed from declared type ancestry, not a candidate conformance
-- flag. The stronger binding predicate below also pins active exact inputs.
def projectedParticipant (w : World) (r : TargetRow) : ResolvedParticipant :=
  ⟨r.identity,(w.inputs.types.filter (fun t =>
    ancestryCheck w.inputs.types w.inputs.types.length r.concreteType t.identity)).map
    TypeRow.identity⟩

def participants (w : World) : List ResolvedParticipant :=
  w.inputs.targets.map (projectedParticipant w)

def physicalIdentity (w : World) (o : Offering) : Prop :=
  o.frame = w.inputs.frame.key ∧ o.relation = w.relation ∧
  o.relation.identity = w.inputs.frame.key.subject ∧
  o.relation.relationType = w.relationType.identity ∧
  w.relationType.typeDefinition = w.typeDefinition.identity ∧
  w.typeDefinition.kind = .relation ∧ w.typeDefinition.abstract = false

-- ReferenceContract.target and RoleDefinition.participantType are distinct
-- premises and may differ; both are resolved and must be satisfied.
def bindingTyped (w : World) (r : RoleDecl) (b : Binding) : Prop :=
  ∃ p c,
    lookup ReferenceRow.identity r.referenceContract w.inputs.references = some c ∧
    resolveTarget w.inputs.frame.key b.participant w.inputs.targets = some p ∧
    referenceCheck w.inputs (some r.referenceContract) c.target b.participant = true ∧
    ancestryCheck w.inputs.types w.inputs.types.length p.concreteType r.participantType = true

def eachBindingTyped (w : World) (o : Offering) : Prop :=
  ∀ b, b ∈ o.bindings → ∀ r, r ∈ o.roles → r.identity = b.role → bindingTyped w r b

def typedEvidence (w : World) (r : RoleDecl) (b : Binding) : Prop :=
  ∃ p rc t, p ∈ w.inputs.targets ∧ p.identity = b.participant ∧
    active w.inputs.frame.key p ∧ t ∈ w.inputs.types ∧ t.identity = p.concreteType ∧
    t.kind = .entity ∧ t.abstract = false ∧
    rc ∈ w.inputs.references ∧ rc.identity = r.referenceContract ∧
    UIF.SEM002GroundedFeature.exactModes w.inputs rc rc.target ∧
    Ancestry w.inputs.types p.concreteType r.participantType ∧
    Ancestry w.inputs.types p.concreteType rc.target

theorem bindingTypedIsQualified (w : World) (r : RoleDecl) (b : Binding)
    (uniqueTargets : (w.inputs.targets.map TargetRow.identity).Nodup)
    (uniqueReferences : (w.inputs.references.map ReferenceRow.identity).Nodup)
    (ht : bindingTyped w r b) : typedEvidence w r b := by
  obtain ⟨candidate,policy,hp,hr,hc,hAnc⟩ := ht
  obtain ⟨candMem,_,candId⟩ := UIF.SEM002GroundedFeature.targetExactlyActive _ _ _ _ hr
  obtain ⟨polMem,polId⟩ := UIF.SEM002GroundedFeature.lookupExact _ _ _ _ hp
  obtain ⟨_,rc,p,t,he,hMem,hrcId,hModes,hm,pId,ha,hTy,tId,tAbs,tKind,hRcAnc⟩ :=
    UIF.SEM002GroundedFeature.referenceTypeFromExactSource _ _ _ _ hc
  have hpEq := UIF.SEM001CanonicalWarrant.equalMappedKeyUnique TargetRow.identity _ uniqueTargets
    hm candMem (pId.trans candId.symm)
  have hrKey : rc.identity = r.referenceContract := hrcId.trans (Option.some.inj he.symm)
  have hrcEq := UIF.SEM001CanonicalWarrant.equalMappedKeyUnique ReferenceRow.identity _
    uniqueReferences hMem polMem (hrKey.trans polId.symm)
  subst policy
  subst candidate
  exact ⟨p,rc,t,hm,pId,ha,hTy,tId,tKind,tAbs,hMem,hrKey,hModes,
    UIF.SEM002GroundedFeature.ancestrySound _ _ _ _ hAnc,hRcAnc⟩

structure D (w : World) (o : Offering) : Prop where
  identity : physicalIdentity w o
  populations : qualified o.relation (participants w) w.expectedRoles o.roles
    w.expectedBindings o.bindings
  uniqueInputs : (w.inputs.targets.map TargetRow.identity).Nodup ∧
    (w.inputs.references.map ReferenceRow.identity).Nodup
  references : eachBindingTyped w o

-- One joint atom retains all identity and type components, not separate
-- pairwise edges that forget which other roles co-occurred.
structure JointAtom where
  relation : Exact
  relationType : Exact
  relationTypeDefinition : Exact
  binding : Exact
  owner : Exact
  role : Exact
  participant : Exact
  participantType : Exact
  permittedRoleType : Exact
  permittedReferenceType : Exact
  position : Option Nat
  deriving DecidableEq

def encode (w : World) (r : RoleDecl) (b : Binding) (concrete permittedReference : Exact) : JointAtom :=
  ⟨w.relation.identity,w.relation.relationType,w.typeDefinition.identity,
   b.identity,b.owner,b.role,b.participant,concrete,r.participantType,permittedReference,b.position⟩

def restoreBinding (x : JointAtom) : Binding :=
  ⟨x.binding,x.owner,x.role,x.participant,x.position⟩

theorem jointProjectionRecoversWholeBinding (w : World) (r : RoleDecl) (b : Binding) (a c : Exact) :
    restoreBinding (encode w r b a c) = b := by cases b; rfl

theorem jointProjectionCannotMergeDistinctBinding (w w' : World) (r r' : RoleDecl)
    (a b : Binding) (ta tb ca cb : Exact)
    (h : encode w r a ta ca = encode w' r' b tb cb) :
    a = b ∧ w.relation.identity = w'.relation.identity ∧
    w.relation.relationType = w'.relation.relationType ∧ ta = tb :=
  ⟨congrArg restoreBinding h,congrArg JointAtom.relation h,congrArg JointAtom.relationType h,
    congrArg JointAtom.participantType h⟩

def atOrdinal (r : RoleDecl) (p : Nat) (bs : List Binding) : Option Binding :=
  sole ((roleRows r bs).filter (fun b => decide (b.position = some p)))

theorem sameRoleOrderAfterStoragePermutation (r : RoleDecl) (p : Nat) (xs ys : List Binding)
    (hp : xs.Perm ys) : atOrdinal r p xs = atOrdinal r p ys := by
  have h := (UIF.E67RelationPopulation.roleRowsPermutation r xs ys hp).filter
    (fun b => decide (b.position = some p))
  unfold atOrdinal
  generalize (roleRows r xs).filter (fun b => decide (b.position = some p)) = a at *
  generalize (roleRows r ys).filter (fun b => decide (b.position = some p)) = b at *
  cases ha : sole a with
  | some x =>
    have eq : a = [x] := (soleIff a x).mp ha
    have eq' : b = [x] := List.perm_singleton.mp (h.symm.trans (List.Perm.of_eq eq))
    exact (soleIff b x).mpr eq' |>.symm
  | none =>
    cases hb : sole b with
    | none => rfl
    | some y =>
      have eq : b = [y] := (soleIff b y).mp hb
      have eq' : a = [y] := List.perm_singleton.mp (h.trans (List.Perm.of_eq eq))
      have he := (soleIff a y).mpr eq'
      rw [ha] at he
      contradiction

theorem orderedSlotRecovers (r : RoleDecl) (bs : List Binding) (b : Binding) (n : Nat)
    (hr : roleOK r bs) (hord : r.ordered = true)
    (hb : b ∈ roleRows r bs) (hp : b.position = some n) :
    atOrdinal r n bs = some b := by
  have hq := UIF.E67RelationPopulation.orderedUniquePositions r bs hr hord
  have he := UIF.SEM001CanonicalWarrant.singletonForExactLabel
    Binding.position (roleRows r bs) hq.2 b hb
  simp only [atOrdinal,← hp,he,sole]

structure Parent (w : World) (o : Offering) : Prop where
  concreteRelation : physicalIdentity w o
  population :
    o.roles.Perm w.expectedRoles ∧ o.bindings.Perm w.expectedBindings ∧
    2 ≤ o.roles.length ∧ 2 ≤ o.bindings.length
  bindingMeaning :
    ∀ b, b ∈ o.bindings → b.owner = o.relation.identity ∧
      ∃ r, r ∈ o.roles ∧ r.identity = b.role ∧ r.owner = o.relation.relationType ∧
        typedEvidence w r b
  rolesFaithful :
    ∀ r, r ∈ o.roles → roleOK r o.bindings
  orderedSlotsFaithful :
    ∀ r b n, r ∈ o.roles → r.ordered = true → b ∈ roleRows r o.bindings →
      b.position = some n → atOrdinal r n o.bindings = some b

theorem sameScopeEntailsNaryParent (w : World) (o : Offering) (h : H w ∧ D w o) :
    Parent w o := by
  have d := h.2
  have p := d.populations
  refine ⟨d.identity,⟨p.1,p.2.1,p.2.2.2.2.2.1,p.2.2.2.2.2.2.1⟩,?_,?_,?_⟩
  · intro b hb
    obtain ⟨how,r,_,hr,hid,hrOwner,_,_,_⟩ :=
      UIF.E67RelationPopulation.qualifiedBinding _ _ _ _ _ _ p b hb
    exact ⟨how,r,hr,hid,hrOwner,bindingTypedIsQualified _ _ _ d.uniqueInputs.1 d.uniqueInputs.2
      (d.references b hb r hr hid)⟩
  · exact p.2.2.2.2.2.2.2.2.2
  · intro r b n hr ho hb hn
    exact orderedSlotRecovers r o.bindings b n (p.2.2.2.2.2.2.2.2.2 r hr) ho hb hn

theorem rawNegativeOrdinalRejects (n : Int) (h : n < 0) :
    decodePosition (some n) = none := by simp [decodePosition,h]

theorem finiteBoundMissingPayloadRejects :
    decodeMaximum ⟨.finite,none⟩ = none := rfl


theorem decodedOrdinalPreservesValue (raw : Option Int) (p : Option Nat)
    (h : decodePosition raw = some p) : p.map Int.ofNat = raw := by
  cases raw with
  | none =>
    simp [decodePosition] at h
    simp [← h]
  | some n =>
    by_cases hn : n < 0
    · simp [decodePosition,hn] at h
    · simp [decodePosition,hn] at h
      rw [← h]
      simp [Int.toNat_of_nonneg (Int.le_of_not_gt hn)]

theorem rawBindingRecoverable (raw : RawBinding) (b : Binding)
    (h : decodeBinding raw = some b) :
    b.identity = raw.identity ∧ b.owner = raw.owner ∧ b.role = raw.role ∧
    b.participant = raw.participant ∧ b.position.map Int.ofNat = raw.position := by
  cases hp : decodePosition raw.position with
  | none => simp [decodeBinding,hp] at h
  | some p =>
    simp [decodeBinding,hp] at h
    cases h
    exact ⟨rfl,rfl,rfl,rfl,decodedOrdinalPreservesValue _ _ hp⟩

theorem eachBindingHasQualifiedJointTrace (w : World) (o : Offering) (h : H w ∧ D w o)
    (b : Binding) (hb : b ∈ o.bindings) :
    ∃ atom role p c, role ∈ o.roles ∧ p ∈ w.inputs.targets ∧ c ∈ w.inputs.references ∧
      role.identity = b.role ∧ b.owner = o.relation.identity ∧
      atom = encode w role b p.concreteType c.target ∧
      restoreBinding atom = b ∧ p.identity = b.participant ∧
      active w.inputs.frame.key p ∧ Ancestry w.inputs.types p.concreteType role.participantType ∧
      Ancestry w.inputs.types p.concreteType c.target := by
  obtain ⟨own,r,hr,rid,_,p,c,_t,hp,hpi,hac,_,_,_,_,hc,_,_,hanc,hcanc⟩ :=
    (sameScopeEntailsNaryParent w o h).bindingMeaning b hb
  exact ⟨encode w r b p.concreteType c.target,r,p,c,hr,hp,hc,rid,own,rfl,
    jointProjectionRecoversWholeBinding w r b _ _,hpi,hac,hanc,hcanc⟩


namespace Fixture
open UIF.SEM002GroundedFeature.Fixture (id permittedTypeId sourceTypeId contractId
  chosen nonconforming runtimeRef wrongRuntimeRef)
def relationId : Exact := id 61 311 1
def relationTypeId : Exact := id 62 312 1
def relationDefinitionId : Exact := id 58 313 1
def roleAId : Exact := id 63 321 1
def roleBId : Exact := id 63 322 1
def roleCId : Exact := id 63 323 1
def person2 : Exact := id 1 33 1
def person3 : Exact := id 1 35 1
def second : TargetRow := { chosen with identity := person2 }
def third : TargetRow := { chosen with identity := person3 }

def frame : FrameKey :=
  { UIF.SEM002GroundedFeature.Fixture.frameKey with subject := relationId }

def inputs : UIF.SEM002GroundedFeature.World :=
  { UIF.SEM002GroundedFeature.Fixture.world with
    frame := { UIF.SEM002GroundedFeature.Fixture.frame with key := frame }
    targets := [chosen,second,third,nonconforming] }

def a : RoleDecl := ⟨roleAId,relationTypeId,permittedTypeId,2,some 2,true,true,contractId⟩
def b : RoleDecl := ⟨roleBId,relationTypeId,sourceTypeId,1,some 1,true,false,contractId⟩
def c : RoleDecl := ⟨roleCId,relationTypeId,permittedTypeId,1,none,false,false,contractId⟩
def a1 : Binding := ⟨id 64 331 1,relationId,roleAId,runtimeRef,some 5⟩
def a2 : Binding := ⟨id 64 332 1,relationId,roleAId,person2,some 8⟩
def b1 : Binding := ⟨id 64 333 1,relationId,roleBId,person3,some 5⟩
def c1 : Binding := ⟨id 64 334 1,relationId,roleCId,runtimeRef,none⟩

def world : World := ⟨sourceCommit,catalogueBlob,profileDigest,inputs,
  ⟨relationId,relationTypeId⟩,⟨relationTypeId,relationDefinitionId⟩,
  ⟨relationDefinitionId,.relation,false⟩,[a,b,c],[a1,a2,b1,c1]⟩

def raw : RawOffering :=
  ⟨frame,⟨relationId,relationTypeId⟩,
   [⟨roleCId,relationTypeId,permittedTypeId,1,⟨.unbounded,none⟩,false,false,contractId⟩,
    ⟨roleAId,relationTypeId,permittedTypeId,2,⟨.finite,some 2⟩,true,true,contractId⟩,
    ⟨roleBId,relationTypeId,sourceTypeId,1,⟨.finite,some 1⟩,true,false,contractId⟩],
   [⟨id 64 332 1,relationId,roleAId,person2,some 8⟩,
    ⟨id 64 334 1,relationId,roleCId,runtimeRef,none⟩,
    ⟨id 64 333 1,relationId,roleBId,person3,some 5⟩,
    ⟨id 64 331 1,relationId,roleAId,runtimeRef,some 5⟩]⟩

def offered : Offering := ⟨frame,world.relation,[c,a,b],[a2,c1,b1,a1]⟩

theorem rawDecoded : fromRaw raw = some offered := rfl

theorem fit_a1 : bindingTyped world a a1 :=
  ⟨chosen,UIF.SEM002GroundedFeature.Fixture.refPolicy,by decide,by decide,by decide,by decide⟩
theorem fit_a2 : bindingTyped world a a2 :=
  ⟨second,UIF.SEM002GroundedFeature.Fixture.refPolicy,by decide,by decide,by decide,by decide⟩
theorem fit_b1 : bindingTyped world b b1 :=
  ⟨third,UIF.SEM002GroundedFeature.Fixture.refPolicy,by decide,by decide,by decide,by decide⟩
theorem fit_c1 : bindingTyped world c c1 :=
  ⟨chosen,UIF.SEM002GroundedFeature.Fixture.refPolicy,by decide,by decide,by decide,by decide⟩

theorem offeredTyped : eachBindingTyped world offered := by
  intro w hw r hr hid
  have wb : w = a2 ∨ w = c1 ∨ w = b1 ∨ w = a1 := by simpa [offered] using hw
  have rr : r = c ∨ r = a ∨ r = b := by simpa [offered] using hr
  rcases wb with rfl | rfl | rfl | rfl <;> rcases rr with rfl | rfl | rfl <;>
    first | exact fit_a1 | exact fit_a2 | exact fit_b1 | exact fit_c1 | contradiction

theorem oneRoleOrder (r : RoleDecl) (hr : r ∈ offered.roles) : roleOK r offered.bindings := by
  have choice : r = c ∨ r = a ∨ r = b := by simpa [offered] using hr
  rcases choice with rfl | rfl | rfl
  · refine ⟨by decide,?_,?_,?_⟩
    · intro n h
      have h' : (none : Option Nat) = some n := h
      contradiction
    · intro x hx
      have h : roleRows c offered.bindings = [c1] := by decide
      rw [h] at hx
      have e := List.mem_singleton.mp hx
      subst x
      rfl
    · intro h
      have h' : false = true := h
      contradiction
  · refine ⟨by decide,?_,?_,?_⟩
    · intro n h
      have e : n = 2 := Option.some.inj h.symm
      subst n
      decide
    · refine ⟨?_,by decide⟩
      intro x hx
      have h : roleRows a offered.bindings = [a2,a1] := by decide
      rw [h] at hx
      have e : x = a2 ∨ x = a1 := by simpa using hx
      rcases e with rfl | rfl <;> decide
    · intro _
      decide
  · refine ⟨by decide,?_,?_,?_⟩
    · intro n h
      have e : n = 1 := Option.some.inj h.symm
      subst n
      decide
    · refine ⟨?_,by decide⟩
      intro x hx
      have h : roleRows b offered.bindings = [b1] := by decide
      rw [h] at hx
      have e := List.mem_singleton.mp hx
      subst x
      decide
    · intro h
      have h' : false = true := h
      contradiction

theorem populationAdmissible : qualified offered.relation (participants world)
    world.expectedRoles offered.roles world.expectedBindings offered.bindings := by
  refine ⟨by decide,by decide,by decide,by decide,by decide,by decide,by decide,?_,?_,oneRoleOrder⟩
  · intro r hr
    have rr : r = c ∨ r = a ∨ r = b := by simpa [offered] using hr
    rcases rr with rfl | rfl | rfl <;> rfl
  · intro v hv
    have bs : v = a2 ∨ v = c1 ∨ v = b1 ∨ v = a1 := by simpa [offered] using hv
    rcases bs with rfl | rfl | rfl | rfl
    · exact ⟨rfl,a,by decide,rfl,rfl,projectedParticipant world second,by decide,rfl,by decide⟩
    · exact ⟨rfl,c,by decide,rfl,rfl,projectedParticipant world chosen,by decide,rfl,by decide⟩
    · exact ⟨rfl,b,by decide,rfl,rfl,projectedParticipant world third,by decide,rfl,by decide⟩
    · exact ⟨rfl,a,by decide,rfl,rfl,projectedParticipant world chosen,by decide,rfl,by decide⟩

theorem sameScopePremisesInhabited : H world ∧ D world offered := by
  refine ⟨⟨rfl,rfl,rfl⟩,⟨?_,populationAdmissible,⟨by decide,by decide⟩,offeredTyped⟩⟩
  unfold physicalIdentity
  decide

theorem orderScopedNotGlobal :
    atOrdinal a 5 offered.bindings = some a1 ∧
    atOrdinal a 8 offered.bindings = some a2 ∧
    atOrdinal b 5 offered.bindings = some b1 ∧
    a1.identity ≠ b1.identity := by decide

theorem dropMandatoryBindingRejects : ¬ D world { offered with bindings := [a2,c1,b1] } := by
  intro d
  exact UIF.E67RelationPopulation.omittedBindingBlocks _ _ _ _ _ _ a1
    (by decide) (by decide) d.populations

theorem submittedWrongOwnerNotRepairableByRepinning :
    let wrong := { a1 with owner := id 61 999 1 }
    ¬ D {world with expectedBindings := [a2,c1,b1,wrong]}
      {offered with bindings := [a2,c1,b1,wrong]} := by
  dsimp only
  intro d
  exact UIF.E67RelationPopulation.wrongOwnerBlocks _ _ _ _ _ _
    {a1 with owner := id 61 999 1} (by decide) (by decide) d.populations

theorem submittedWrongParticipantCannotLaunderTyping :
    let wrong := { a1 with participant := wrongRuntimeRef }
    ¬ D {world with expectedBindings := [a2,c1,b1,wrong]}
      {offered with bindings := [a2,c1,b1,wrong]} := by
  dsimp only
  intro d
  let wrong := { a1 with participant := wrongRuntimeRef }
  have h := d.references wrong (by decide) a (by decide) rfl
  obtain ⟨_,rc,hRc,_,hVerified,_⟩ := h
  have equal : rc = UIF.SEM002GroundedFeature.Fixture.refPolicy :=
    Option.some.inj (hRc.symm.trans (by decide))
  subst rc
  exact (by decide : referenceCheck world.inputs (some contractId) permittedTypeId wrongRuntimeRef ≠ true)
    hVerified

theorem repeatedOrdinalWithinOneRoleRejects :
    let wrong := { a2 with position := some 5 }
    ¬ D {world with expectedBindings := [wrong,c1,b1,a1]}
      {offered with bindings := [wrong,c1,b1,a1]} := by
  dsimp only
  intro d
  have rights := d.populations.2.2.2.2.2.2.2.2.2 a (by decide)
  have unique := (UIF.E67RelationPopulation.orderedUniquePositions _ _ rights rfl).2
  exact (by decide : ¬ ((roleRows a [{a2 with position := some 5},c1,b1,a1]).map
    Binding.position).Nodup) unique

theorem unorderedRoleRejectsProposedPosition :
    let wrong := { c1 with position := some 5 }
    ¬ D {world with expectedBindings := [a2,wrong,b1,a1]}
      {offered with bindings := [a2,wrong,b1,a1]} := by
  dsimp only
  intro d
  have hr := d.populations.2.2.2.2.2.2.2.2.2 c (by decide)
  let wrong := { c1 with position := some 5 }
  have eq : wrong.position = none :=
    UIF.E67RelationPopulation.unorderedNoPosition _ _ hr rfl wrong (by decide)
  exact (by decide : wrong.position ≠ none) eq


theorem submittedWrongRoleRejected :
    let wrong := { a1 with role := id 63 999 1 }
    ¬ D {world with expectedBindings := [a2,c1,b1,wrong]}
      {offered with bindings := [a2,c1,b1,wrong]} := by
  dsimp only
  intro d
  let wrong := { a1 with role := id 63 999 1 }
  apply UIF.E67RelationPopulation.wrongRoleBlocks _ _ _ _ _ _ wrong (by decide) ?_ d.populations
  intro r hr
  have h : r = c ∨ r = a ∨ r = b := by simpa [offered] using hr
  rcases h with rfl | rfl | rfl <;> decide

def late : TargetRow := { chosen with stamp := ⟨45,14,1⟩ }
def lateWorld : World :=
  {world with inputs := {inputs with targets := [late,second,third,nonconforming]}}

theorem sameTimeAfterWatermarkNeverMatchesParticipant :
    ¬ bindingTyped lateWorld a a1 := by
  rintro ⟨p,_,_,hTarget,_,_⟩
  have none : resolveTarget lateWorld.inputs.frame.key a1.participant lateWorld.inputs.targets = none :=
    by decide
  rw [none] at hTarget
  contradiction

end Fixture

namespace PairwiseCounterexample
open Fixture (a b c)
open UIF.SEM002GroundedFeature.Fixture (runtimeRef)
structure Tuple where
  left : Bool
  middle : Bool
  right : Bool
  deriving DecidableEq

def even : List Tuple := [⟨false,false,false⟩,⟨false,true,true⟩,⟨true,false,true⟩,⟨true,true,false⟩]
def odd : List Tuple := [⟨false,false,true⟩,⟨false,true,false⟩,⟨true,false,false⟩,⟨true,true,true⟩]

def actor (i : Bool) : Exact := if i then Fixture.person2 else runtimeRef
def incidence (t : Tuple) : List (Exact × Exact) :=
  [(a.identity,actor t.left),(b.identity,actor t.middle),(c.identity,actor t.right)]
def lm (t : Tuple) : (Exact × Exact) × (Exact × Exact) :=
  ((a.identity,actor t.left),(b.identity,actor t.middle))
def lr (t : Tuple) : (Exact × Exact) × (Exact × Exact) :=
  ((a.identity,actor t.left),(c.identity,actor t.right))
def mr (t : Tuple) : (Exact × Exact) × (Exact × Exact) :=
  ((b.identity,actor t.middle),(c.identity,actor t.right))

theorem exactPairwiseMarginalsLoseJointIncidence :
    (even.map lm).Perm (odd.map lm) ∧ (even.map lr).Perm (odd.map lr) ∧
    (even.map mr).Perm (odd.map mr) ∧ ¬ (even.map incidence).Perm (odd.map incidence) := by decide

end PairwiseCounterexample

theorem sameScopePremisesNonvacuous : ∃ w raw o, fromRaw raw = some o ∧ H w ∧ D w o :=
  ⟨Fixture.world,Fixture.raw,Fixture.offered,Fixture.rawDecoded,Fixture.sameScopePremisesInhabited⟩

theorem sameScopeNoCounterexample : ¬ ∃ w o, (H w ∧ D w o) ∧ ¬ Parent w o := by
  rintro ⟨w,o,h,neg⟩
  exact neg (sameScopeEntailsNaryParent w o h)

end UIF.SEM003GroundedRelation
