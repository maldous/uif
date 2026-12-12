import SEM002GroundedFeature
import GOV001Greenfield

set_option warningAsError true
/- Detached greenfield SEM-002 prospective Requirement and exact mandatory
   CriterionSpecification projections. Expression references resolve to
   independently declared, typed predicates below, not candidate pass flags.
   Scope: one qualified ordinary entity feature selection. Not a derived
   actual historical Requirement, grant, Assessment, or issued warrant. -/
namespace UIF.SEM002ProspectiveBinding
open UIF.SEM002GroundedFeature
abbrev GRef := UIF.GOV001Greenfield.Ref
abbrev GKind := UIF.GOV001Greenfield.Kind
abbrev GSpec := UIF.GOV001Greenfield.Specification
abbrev GReq := UIF.GOV001Greenfield.Requirement
abbrev Exact := UIF.E67ReferenceDenotation.Exact

def token (k : GKind) (number : Nat) : GRef k := ⟨⟨4,number,1⟩⟩

inductive Slot where
  | exactRootAndFrame | exactDefinitions | typedShape | applicable | occurrenceConstraints
  deriving DecidableEq

def slots : List Slot :=
  [.exactRootAndFrame,.exactDefinitions,.typedShape,.applicable,.occurrenceConstraints]

def tag : Slot → Nat
  | .exactRootAndFrame => 1
  | .exactDefinitions => 2
  | .typedShape => 3
  | .applicable => 4
  | .occurrenceConstraints => 5

def requirement : GReq := ⟨token .requirement 2,token .expression 2002⟩

def mandatorySpec (s : Slot) : GSpec :=
  ⟨token .specification (830+tag s), .requirement requirement.identity,
   token .expression (2100+tag s), true⟩

def mandatorySpecs : List GSpec := slots.map mandatorySpec

def liftToken (k : GKind) (e : Exact) : GRef k :=
  ⟨⟨e.subject.namespaceId,e.subject.logicalId,e.revision⟩⟩

def subjectKey (w : World) : UIF.GOV001Greenfield.ReqKey :=
  let f := w.frame.key
  ⟨requirement.identity,
   ⟨UIF.GOV001Greenfield.tagged (liftToken .subject f.subject),
    liftToken .scope f.partition, liftToken .baseline f.baseline,
    liftToken .context f.context, 2, 8⟩⟩

def viewPin (w : World) : UIF.GOV001Greenfield.ViewPin :=
  ⟨w.frame.key.journal,w.frame.key.watermark,w.frame.key.knownAt,w.frame.key.validAt,2402⟩

def claimPin (w : World) : UIF.GOV001Greenfield.ClaimPin :=
  ⟨subjectKey w,token .claim 56,
   mandatorySpecs.map (fun s => (s.identity,s.owner))⟩

def meaning (w : World) (r : FeatureRow) : Slot → Prop
  | .exactRootAndFrame => eligibility w r
  | .exactDefinitions =>
    (w.declarations.map AttributeRow.identity).Nodup ∧
    (w.domains.map DomainRow.identity).Nodup
  | .typedShape =>
    (∃ t, lookup TypeRow.identity w.sourceType w.types = some t ∧
      t.kind = .entity ∧ t.abstract = false) ∧
    (∀ a, a ∈ w.declarations → prepared w a)
  | .applicable =>
    ∃ a, a ∈ w.declarations ∧ interpret w.frame a.applicability = .known true
  | .occurrenceConstraints =>
    ∀ a, a ∈ w.declarations → localCheck w r a

def evaluateSlot (w : World) (offered : List FeatureRow) (s : Slot) : Prop :=
  ∃ r, exactRootRow w offered = some r ∧ meaning w r s

def evaluateParent (w : World) (offered : List FeatureRow) : Prop :=
  ∃ r, exactRootRow w offered = some r ∧ Parent w r

def expression (code : GRef .expression) (w : World) (offered : List FeatureRow) : Prop :=
  if code = requirement.desired then evaluateParent w offered
  else ∃ s, s ∈ slots ∧ (mandatorySpec s).predicate = code ∧ evaluateSlot w offered s

-- The exact independent typed source for the claim, not a fabricated active
-- BootstrapSeed and not the allocator's receipt. All proofs are detached.
def exactClaim (w : World) (key : UIF.GOV001Greenfield.ReqKey)
    (v : UIF.GOV001Greenfield.ViewPin) (supplied : List GSpec) : Prop :=
  key = subjectKey w ∧ v = viewPin w ∧
  (key.anchor.validFrom ≤ v.validAt ∧ v.validAt < key.anchor.validUntil) ∧
  supplied.Perm mandatorySpecs

def proofPremises (w : World) (offered : List FeatureRow)
    (key : UIF.GOV001Greenfield.ReqKey) (v : UIF.GOV001Greenfield.ViewPin)
    (supplied : List GSpec) : Prop :=
  H w ∧ exactClaim w key v supplied ∧
  ∃ r, exactRootRow w offered = some r ∧ ∀ s, s ∈ slots → meaning w r s

theorem fixedExactSpecs :
    mandatorySpecs.length = 5 ∧
    (mandatorySpecs.map UIF.GOV001Greenfield.Specification.identity).Nodup ∧
    (mandatorySpecs.map UIF.GOV001Greenfield.Specification.predicate).Nodup := by decide

theorem exactMandatoryCandidate (s : Slot) :
    (mandatorySpec s).owner = .requirement requirement.identity ∧
    (mandatorySpec s).mandatory = true ∧ (mandatorySpec s).predicate ≠ requirement.desired := by
  cases s <;> decide

theorem sourceProofProvidesSlots (w r) (h : D w r) :
    ∀ s, s ∈ slots → meaning w r s := by
  intro s _
  cases s with
  | exactRootAndFrame => exact h.binding
  | exactDefinitions => exact ⟨h.uniqueDeclarations,h.domainsUnique⟩
  | typedShape => exact ⟨h.sourceEntity,h.declared⟩
  | applicable => exact h.nonemptyApplicable
  | occurrenceConstraints => exact h.allApplicable

theorem groundedSpecsEntailParent (w : World) (offered : List FeatureRow)
    (key : UIF.GOV001Greenfield.ReqKey) (v : UIF.GOV001Greenfield.ViewPin)
    (supplied : List GSpec) (h : proofPremises w offered key v supplied) :
    expression requirement.desired w offered := by
  obtain ⟨r,hr,hs⟩ := h.2.2
  have hd := hs .exactDefinitions (by decide)
  have ht := hs .typedShape (by decide)
  have ha := hs .applicable (by decide)
  simp only [expression,ite_true]
  exact ⟨r,hr,sameScopeEntailsParent w r ⟨h.1,
    ⟨hs .exactRootAndFrame (by decide),hd.1,hd.2,ht.1,ht.2,
     ha,hs .occurrenceConstraints (by decide)⟩⟩⟩


open UIF.SEM002GroundedFeature.Fixture (world validRow) in
theorem syntheticExactGroundedSpecs :
    proofPremises world [validRow] (subjectKey world) (viewPin world) mandatorySpecs := by
  have h := UIF.SEM002GroundedFeature.Fixture.sameScopePremisesInhabited
  exact ⟨h.1,⟨rfl,rfl,by decide,List.Perm.refl _⟩,validRow,by decide,
    sourceProofProvidesSlots world validRow h.2⟩

theorem sameScopeExactBoundPremisesNonvacuous :
    ∃ w offered k v specs, proofPremises w offered k v specs :=
  ⟨_,_,_,_,_,syntheticExactGroundedSpecs⟩

theorem noCounterexampleExactRequirement :
    ¬ ∃ w offered k v specs, proofPremises w offered k v specs ∧
      ¬ expression requirement.desired w offered := by
  rintro ⟨w,offered,k,v,specs,h,n⟩
  exact n (groundedSpecsEntailParent w offered k v specs h)

open UIF.SEM002GroundedFeature.Fixture (world validRow) in
theorem anyOmittedMandatorySlotBlocks (s : Slot) (hm : s ∈ slots)
    (supplied : List GSpec) (missing : mandatorySpec s ∉ supplied) :
    ¬ proofPremises world [validRow] (subjectKey world) (viewPin world) supplied := by
  intro h
  exact missing (h.2.1.2.2.2.mem_iff.mpr (List.mem_map.mpr ⟨s,hm,rfl⟩))

open UIF.SEM002GroundedFeature.Fixture (world validRow) in
theorem sameIdWrongPredicateRejected :
    let wrong := { mandatorySpec .occurrenceConstraints with predicate := requirement.desired }
    let altered := (slots.map (fun s => if s = .occurrenceConstraints then wrong else mandatorySpec s))
    ¬ proofPremises world [validRow] (subjectKey world) (viewPin world) altered := by
  dsimp only
  intro h
  exact (by decide : ¬ (slots.map (fun s => if s = .occurrenceConstraints then
      { mandatorySpec .occurrenceConstraints with predicate := requirement.desired }
    else mandatorySpec s)).Perm mandatorySpecs) h.2.1.2.2.2

end UIF.SEM002ProspectiveBinding
