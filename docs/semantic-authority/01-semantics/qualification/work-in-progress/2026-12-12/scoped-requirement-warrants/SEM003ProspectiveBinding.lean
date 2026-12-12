import SEM003GroundedRelation
import GOV001Greenfield

set_option warningAsError true
/- Exact prospective SEM-003 requirement and mandatory specification records.
   The expression IDs resolve to the grounded physical assertions below, not
   seeded pass booleans. No issued records, grants or admission. -/
namespace UIF.SEM003ProspectiveBinding
open UIF.SEM003GroundedRelation
open UIF.E67ReferenceDenotation (Exact)
open UIF.E67RelationPopulation (RoleDecl Binding qualified belongs roleOK)
open UIF.SEM002GroundedFeature (TargetRow ReferenceRow active Ancestry)
abbrev GRef := UIF.GOV001Greenfield.Ref
abbrev GKind := UIF.GOV001Greenfield.Kind
abbrev GSpec := UIF.GOV001Greenfield.Specification
abbrev GReq := UIF.GOV001Greenfield.Requirement

def token (k : GKind) (n : Nat) : GRef k := ⟨⟨4,n,1⟩⟩

inductive Slot where
  | relationIdentity | exactRoleRoster | bindingCorrelation | typedParticipants | roleBoundsOrder
  deriving DecidableEq

def slots : List Slot :=
  [.relationIdentity,.exactRoleRoster,.bindingCorrelation,.typedParticipants,.roleBoundsOrder]
def number : Slot → Nat
  | .relationIdentity => 1
  | .exactRoleRoster => 2
  | .bindingCorrelation => 3
  | .typedParticipants => 4
  | .roleBoundsOrder => 5

def requirement : GReq := ⟨token .requirement 3,token .expression 2003⟩
def mandatorySpec (s : Slot) : GSpec :=
  ⟨token .specification (840+number s),.requirement requirement.identity,
    token .expression (2200+number s),true⟩
def mandatorySpecs : List GSpec := slots.map mandatorySpec

def liftToken (k : GKind) (e : Exact) : GRef k :=
  ⟨⟨e.subject.namespaceId,e.subject.logicalId,e.revision⟩⟩

def subjectKey (w : World) : UIF.GOV001Greenfield.ReqKey :=
  let f := w.inputs.frame.key
  ⟨requirement.identity,
   ⟨UIF.GOV001Greenfield.tagged (liftToken .subject w.relation.identity),
    liftToken .scope f.partition, liftToken .baseline f.baseline,
    liftToken .context f.context,2,8⟩⟩

def viewPin (w : World) : UIF.GOV001Greenfield.ViewPin :=
  let f := w.inputs.frame.key
  ⟨f.journal,f.watermark,f.knownAt,f.validAt,2403⟩

def claimPin (w : World) : UIF.GOV001Greenfield.ClaimPin :=
  ⟨subjectKey w,token .claim 57,mandatorySpecs.map (fun s => (s.identity,s.owner))⟩

def meaning (w : World) (o : Offering) : Slot → Prop
  | .relationIdentity => physicalIdentity w o
  | .exactRoleRoster => o.roles.Perm w.expectedRoles ∧
      (o.roles.map RoleDecl.identity).Nodup ∧ 2 ≤ o.roles.length ∧
      ∀ r, r ∈ o.roles → r.owner = o.relation.relationType
  | .bindingCorrelation => o.bindings.Perm w.expectedBindings ∧
      (o.bindings.map Binding.identity).Nodup ∧ 2 ≤ o.bindings.length ∧
      ∀ b, b ∈ o.bindings → belongs o.relation (participants w) o.roles b
  | .typedParticipants =>
      ((participants w).map UIF.E67RelationPopulation.ResolvedParticipant.identity).Nodup ∧
      (w.inputs.targets.map TargetRow.identity).Nodup ∧
      (w.inputs.references.map ReferenceRow.identity).Nodup ∧ eachBindingTyped w o
  | .roleBoundsOrder => ∀ r, r ∈ o.roles → roleOK r o.bindings

def verifiedJointTraces (w : World) (o : Offering) : Prop :=
  ∀ b, b ∈ o.bindings →
    ∃ atom r p c, r ∈ o.roles ∧ p ∈ w.inputs.targets ∧ c ∈ w.inputs.references ∧
      r.identity = b.role ∧ b.owner = o.relation.identity ∧
      atom = encode w r b p.concreteType c.target ∧ restoreBinding atom = b ∧
      p.identity = b.participant ∧ active w.inputs.frame.key p ∧
      Ancestry w.inputs.types p.concreteType r.participantType ∧
      Ancestry w.inputs.types p.concreteType c.target

def evaluateParent (w : World) (raw : RawOffering) : Prop :=
  ∃ o, fromRaw raw = some o ∧ Parent w o ∧ verifiedJointTraces w o

def evaluateSlot (w : World) (raw : RawOffering) (s : Slot) : Prop :=
  ∃ o, fromRaw raw = some o ∧ meaning w o s

def expression (e : GRef .expression) (w : World) (raw : RawOffering) : Prop :=
  if e = requirement.desired then evaluateParent w raw
  else ∃ s, s ∈ slots ∧ (mandatorySpec s).predicate = e ∧ evaluateSlot w raw s

def exactClaim (w : World) (k : UIF.GOV001Greenfield.ReqKey)
    (v : UIF.GOV001Greenfield.ViewPin) (specs : List GSpec) : Prop :=
  k = subjectKey w ∧ v = viewPin w ∧
   (k.anchor.validFrom ≤ v.validAt ∧ v.validAt < k.anchor.validUntil) ∧
   specs.Perm mandatorySpecs

def proofPremises (w : World) (raw : RawOffering) (k : UIF.GOV001Greenfield.ReqKey)
    (v : UIF.GOV001Greenfield.ViewPin) (specs : List GSpec) : Prop :=
  H w ∧ exactClaim w k v specs ∧ ∃ o, fromRaw raw = some o ∧
    ∀ s, s ∈ slots → meaning w o s

theorem fixedExactSpecs :
    mandatorySpecs.length = 5 ∧
    (mandatorySpecs.map UIF.GOV001Greenfield.Specification.identity).Nodup ∧
    (mandatorySpecs.map UIF.GOV001Greenfield.Specification.predicate).Nodup := by decide

theorem exactMandatoryCandidate (s : Slot) :
    (mandatorySpec s).owner = .requirement requirement.identity ∧
    (mandatorySpec s).mandatory = true ∧ (mandatorySpec s).predicate ≠ requirement.desired := by
  cases s <;> decide

theorem sourceProofProvidesSlots (w : World) (o : Offering) (h : D w o) :
    ∀ s, s ∈ slots → meaning w o s := by
  intro s _
  have p := h.populations
  cases s with
  | relationIdentity => exact h.identity
  | exactRoleRoster => exact ⟨p.1,p.2.2.1,p.2.2.2.2.2.1,p.2.2.2.2.2.2.2.1⟩
  | bindingCorrelation => exact ⟨p.2.1,p.2.2.2.1,p.2.2.2.2.2.2.1,p.2.2.2.2.2.2.2.2.1⟩
  | typedParticipants => exact ⟨p.2.2.2.2.1,h.uniqueInputs.1,h.uniqueInputs.2,h.references⟩
  | roleBoundsOrder => exact p.2.2.2.2.2.2.2.2.2

theorem exactCriterionRowsEntailParent (w : World) (raw : RawOffering)
    (key : UIF.GOV001Greenfield.ReqKey) (v : UIF.GOV001Greenfield.ViewPin)
    (supplied : List GSpec) (h : proofPremises w raw key v supplied) :
    expression requirement.desired w raw := by
  obtain ⟨o,decode,hp⟩ := h.2.2
  obtain ⟨rp,ru,rl,ro⟩ := hp .exactRoleRoster (by decide)
  obtain ⟨bp,bu,bl,bb⟩ := hp .bindingCorrelation (by decide)
  obtain ⟨pu,pdu,rdu,types⟩ := hp .typedParticipants (by decide)
  have d : D w o :=
    ⟨hp .relationIdentity (by decide),
      ⟨rp,bp,ru,bu,pu,rl,bl,ro,bb,hp .roleBoundsOrder (by decide)⟩,⟨pdu,rdu⟩,types⟩
  have combined : H w ∧ D w o := ⟨h.1,d⟩
  simp only [expression,ite_true]
  exact ⟨o,decode,sameScopeEntailsNaryParent w o combined,eachBindingHasQualifiedJointTrace w o combined⟩

open Fixture (world raw offered) in
theorem exactGroundedScopeNonvacuity :
    proofPremises world raw (subjectKey world) (viewPin world) mandatorySpecs :=
  ⟨Fixture.sameScopePremisesInhabited.1,⟨rfl,rfl,by decide,List.Perm.refl _⟩,
   offered,Fixture.rawDecoded,sourceProofProvidesSlots _ _ Fixture.sameScopePremisesInhabited.2⟩

theorem sameScopeNonvacuous : ∃ w raw key v specs, proofPremises w raw key v specs :=
  ⟨_,_,_,_,_,exactGroundedScopeNonvacuity⟩

theorem noCounterexampleSameScope :
    ¬ ∃ w raw key v specs, proofPremises w raw key v specs ∧
      ¬ expression requirement.desired w raw := by
  rintro ⟨w,raw,key,v,specs,h,n⟩
  exact n (exactCriterionRowsEntailParent w raw key v specs h)

open Fixture (world raw) in
theorem missingRoleOrderCriterionRejects :
    ¬ proofPremises world raw (subjectKey world) (viewPin world)
      ([.relationIdentity,.exactRoleRoster,.bindingCorrelation,.typedParticipants].map mandatorySpec) :=
  fun h => (by decide : ¬ ([.relationIdentity,.exactRoleRoster,.bindingCorrelation,.typedParticipants].map
    mandatorySpec).Perm mandatorySpecs) h.2.1.2.2.2

open Fixture (world raw) in
theorem sameIdChangedTypePredicateRejects :
    let changed := (slots.map (fun s => if s = .typedParticipants then
      { mandatorySpec s with predicate := requirement.desired } else mandatorySpec s))
    ¬ proofPremises world raw (subjectKey world) (viewPin world) changed := by
  dsimp only
  intro h
  exact (by decide : ¬ (slots.map (fun s => if s = .typedParticipants then
     { mandatorySpec s with predicate := requirement.desired } else mandatorySpec s)).Perm mandatorySpecs)
    h.2.1.2.2.2

end UIF.SEM003ProspectiveBinding
