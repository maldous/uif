import ValueInference

/- Provisional organisational-discovery interpretation, not a normative
   extension or complete UIF catalogue translation. Outcome support is
   independently qualified for the entire selected capability combination.
   This avoids treating a union of individual capabilities as proof that
   their combination works. Source authentication and support derivation
   remain explicit unresolved obligations. The empty-required policy
   (notApplicable) and conflict precedence are proposed interpretations. -/
namespace UIF.OrganisationalCoverage
open UIF.ValueInference (Support qualifies)

structure OutcomeRow where
  outcome : Nat
  support : Support
  deriving DecidableEq

inductive Coverage where
  | incomplete | notApplicable | conflict | unknown | full | zero | partiallyCovered
  deriving DecidableEq, Repr

def positiveOnly (r : OutcomeRow) : Bool := qualifies r.support
def negativeOnly (r : OutcomeRow) : Bool :=
  !r.support.positive && r.support.negative
def contradictory (r : OutcomeRow) : Bool :=
  r.support.positive && r.support.negative
def unresolved (r : OutcomeRow) : Bool :=
  !r.support.positive && !r.support.negative

def closed (expected : List Nat) (rows : List OutcomeRow) : Prop :=
  expected.Nodup ∧ (rows.map OutcomeRow.outcome).Perm expected

noncomputable def evaluate (expected : List Nat) (rows : List OutcomeRow) : Coverage := by
  classical
  exact if ¬ closed expected rows then .incomplete
    else if expected.isEmpty then .notApplicable
    else if rows.any contradictory then .conflict
    else if rows.any unresolved then .unknown
    else if rows.all positiveOnly then .full
    else if rows.all negativeOnly then .zero
    else .partiallyCovered

def establishedResidual (rows : List OutcomeRow) : List Nat :=
  (rows.filter negativeOnly).map OutcomeRow.outcome
def unresolvedResidual (rows : List OutcomeRow) : List Nat :=
  (rows.filter (fun r => unresolved r || contradictory r)).map OutcomeRow.outcome

theorem closedHasNoDuplicates (expected : List Nat) (rows : List OutcomeRow)
    (h : closed expected rows) : (rows.map OutcomeRow.outcome).Nodup :=
  h.2.nodup_iff.mpr h.1

theorem missingOutcomeBlocks (expected : List Nat) (rows : List OutcomeRow)
    (x : Nat) (hx : x ∈ expected) (hm : x ∉ rows.map OutcomeRow.outcome) :
    evaluate expected rows = .incomplete := by
  classical
  have hn : ¬ closed expected rows := fun h => hm (h.2.mem_iff.mpr hx)
  simp [evaluate,hn]

theorem extraOutcomeBlocks (expected : List Nat) (rows : List OutcomeRow)
    (x : Nat) (hx : x ∉ expected) (hm : x ∈ rows.map OutcomeRow.outcome) :
    evaluate expected rows = .incomplete := by
  classical
  have hn : ¬ closed expected rows := fun h => hx (h.2.mem_iff.mp hm)
  simp [evaluate,hn]

theorem emptyNotFull (rows : List OutcomeRow) :
    evaluate [] rows ≠ .full := by
  classical
  by_cases h : closed [] rows <;> simp [evaluate,h]

theorem fullRequiresAll (expected : List Nat) (rows : List OutcomeRow)
    (h : evaluate expected rows = .full) :
    closed expected rows ∧ expected.isEmpty = false ∧
      rows.any contradictory = false ∧ rows.any unresolved = false ∧
      rows.all positiveOnly = true := by
  classical
  by_cases hc : closed expected rows <;>
    cases he : expected.isEmpty <;>
    cases hd : rows.any contradictory <;>
    cases hu : rows.any unresolved <;>
    cases hp : rows.all positiveOnly <;>
    cases hn : rows.all negativeOnly <;>
    simp [evaluate,hc,he,hd,hu,hp,hn] at h ⊢

theorem fullRequiresEveryOutcome (expected : List Nat) (rows : List OutcomeRow)
    (h : evaluate expected rows = .full) (x : Nat) (hx : x ∈ expected) :
    ∃ r, r ∈ rows ∧ r.outcome = x ∧ positiveOnly r = true := by
  have hf := fullRequiresAll expected rows h
  obtain ⟨r,hr,he⟩ := List.mem_map.mp (hf.1.2.mem_iff.mpr hx)
  exact ⟨r,hr,he,List.all_eq_true.mp hf.2.2.2.2 r hr⟩

theorem conflictNeverFull (expected : List Nat) (rows : List OutcomeRow)
    (h : rows.any contradictory = true) : evaluate expected rows ≠ .full := by
  intro hf
  have hh := (fullRequiresAll expected rows hf).2.2.1
  rw [h] at hh
  contradiction

theorem unknownNeverFull (expected : List Nat) (rows : List OutcomeRow)
    (h : rows.any unresolved = true) : evaluate expected rows ≠ .full := by
  intro hf
  have hh := (fullRequiresAll expected rows hf).2.2.2.1
  rw [h] at hh
  contradiction

theorem residualExact (rows : List OutcomeRow) (x : Nat) :
    x ∈ establishedResidual rows ↔
      ∃ r, r ∈ rows ∧ r.outcome = x ∧ negativeOnly r = true := by
  unfold establishedResidual
  constructor
  · intro h
    obtain ⟨r,hr,he⟩ := List.mem_map.mp h
    have hp := List.mem_filter.mp hr
    exact ⟨r,hp.1,he,hp.2⟩
  · rintro ⟨r,hr,he,hn⟩
    exact List.mem_map.mpr ⟨r,List.mem_filter.mpr ⟨hr,hn⟩,he⟩

theorem residualNotPositive (r : OutcomeRow) (h : negativeOnly r = true) :
    positiveOnly r = false := by
  rcases r with ⟨i,⟨p,n⟩⟩
  cases p <;> cases n <;> simp_all [negativeOnly,positiveOnly,qualifies]

theorem fullNoResidual (expected : List Nat) (rows : List OutcomeRow)
    (h : evaluate expected rows = .full) (x : Nat) :
    x ∉ establishedResidual rows := by
  intro hm
  obtain ⟨r,hr,_,hn⟩ := (residualExact rows x).mp hm
  have hp := List.all_eq_true.mp (fullRequiresAll expected rows h).2.2.2.2 r hr
  rw [residualNotPositive r hn] at hp
  contradiction

-- Selection is intentionally independent from outcome coverage.
inductive Selection where
  | all | someSelected | noneSelected | emptyCandidates | invalid
  deriving DecidableEq
noncomputable def selection (available selected : List Nat) : Selection := by
  classical
  exact if ¬ (available.Nodup ∧ selected.Nodup ∧ ∀ x, x ∈ selected → x ∈ available)
    then .invalid
    else if available.isEmpty then .emptyCandidates
    else if selected.isEmpty then .noneSelected
    else if selected.Perm available then .all else .someSelected

theorem allSelectedNotCoverageProof :
    selection [1] [1] = .all ∧ negativeOnly ⟨2,⟨false,true⟩⟩ = true := by
  classical
  constructor
  · have h : ([1] : List Nat).Nodup ∧ ([1] : List Nat).Nodup ∧
        ∀ x, x ∈ ([1] : List Nat) → x ∈ ([1] : List Nat) := by simp
    simp [selection,h]
  · rfl

#print axioms closedHasNoDuplicates
#print axioms missingOutcomeBlocks
#print axioms extraOutcomeBlocks
#print axioms emptyNotFull
#print axioms fullRequiresAll
#print axioms fullRequiresEveryOutcome
#print axioms conflictNeverFull
#print axioms unknownNeverFull
#print axioms residualExact
#print axioms residualNotPositive
#print axioms fullNoResidual
#print axioms allSelectedNotCoverageProof
end UIF.OrganisationalCoverage
