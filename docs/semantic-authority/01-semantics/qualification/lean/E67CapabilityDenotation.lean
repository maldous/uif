import E67TypedScalar
import E67TemporalLineage

/- Scoped mathematical denotation of capability membership, not runtime
   permission or an operational access decision. Independently selected
   relation rows and interpreted applicability are explicit inputs. -/
namespace UIF.E67CapabilityDenotation
open UIF.E67TypedScalar (Value)
open UIF.E67TemporalLineage (Stamp View Interval visible contains)

structure Query where
  subject : Nat
  capability : Nat
  context : Nat
  view : View

structure Row where
  subject : Nat
  capability : Nat
  context : Nat
  stamp : Stamp
  validity : Interval
  applicability : Value Bool
  deriving DecidableEq

def relevant (q : Query) (r : Row) : Prop :=
  r.subject = q.subject ∧ r.capability = q.capability ∧
    r.context = q.context ∧ visible q.view r.stamp ∧
    contains r.validity q.view.validAt

noncomputable def population (q : Query) (rows : List Row) : List Row := by
  classical
  exact rows.filter (fun r => decide (relevant q r))

def interpret (rows : List Row) : Value Bool :=
  if rows.any (fun r => decide (r.applicability = .known true)) then .known true
  else if rows.all (fun r => decide (r.applicability = .known false)) then .known false
  else .unknown

noncomputable def evaluate (q : Query) (expected submitted : List Row) : Value Bool := by
  classical
  exact if submitted.Perm expected then interpret (population q submitted) else .unknown

theorem populationExact (q : Query) (rows : List Row) (r : Row) :
    r ∈ population q rows ↔ r ∈ rows ∧ relevant q r := by
  classical
  simp [population]

theorem incompleteUnresolved (q : Query) (expected submitted : List Row)
    (h : ¬ submitted.Perm expected) : evaluate q expected submitted = .unknown := by
  classical
  simp [evaluate,h]

theorem positiveRequiresWitness (rows : List Row) (h : interpret rows = .known true) :
    ∃ r, r ∈ rows ∧ r.applicability = .known true := by
  by_cases hp : rows.any (fun r => decide (r.applicability = .known true)) = true
  · obtain ⟨r,hr,he⟩ := List.any_eq_true.mp hp
    exact ⟨r,hr,of_decide_eq_true he⟩
  · have hn : rows.any (fun r => decide (r.applicability = .known true)) = false :=
      Bool.eq_false_iff.mpr hp
    unfold interpret at h
    rw [hn] at h
    cases ha : rows.all (fun r => decide (r.applicability = .known false)) <;> simp [ha] at h

theorem negativeRequiresKnownFalse (rows : List Row) (h : interpret rows = .known false) :
    ∀ r, r ∈ rows → r.applicability = .known false := by
  intro r hr
  by_cases hp : rows.any (fun r => decide (r.applicability = .known true)) = true
  · simp [interpret,hp] at h
  · have hn : rows.any (fun r => decide (r.applicability = .known true)) = false :=
      Bool.eq_false_iff.mpr hp
    by_cases ha : rows.all (fun r => decide (r.applicability = .known false)) = true
    · exact of_decide_eq_true ((List.all_eq_true.mp ha) r hr)
    · have hf : rows.all (fun r => decide (r.applicability = .known false)) = false :=
        Bool.eq_false_iff.mpr ha
      simp [interpret,hn,hf] at h

theorem knownRequiresClosure (q : Query) (expected submitted : List Row) (b : Bool)
    (h : evaluate q expected submitted = .known b) : submitted.Perm expected := by
  classical
  by_cases hc : submitted.Perm expected
  · exact hc
  · simp [evaluate,hc] at h

theorem positiveExactWitness (q : Query) (expected submitted : List Row)
    (h : evaluate q expected submitted = .known true) :
    ∃ r, r ∈ expected ∧ relevant q r ∧ r.applicability = .known true := by
  classical
  have hc := knownRequiresClosure q expected submitted true h
  have hi : interpret (population q submitted) = .known true := by
    simpa [evaluate,hc] using h
  obtain ⟨r,hr,ha⟩ := positiveRequiresWitness _ hi
  have hp := (populationExact q submitted r).mp hr
  exact ⟨r,hc.mem_iff.mp hp.1,hp.2,ha⟩

theorem absenceRequiresComplete (q : Query) (expected submitted : List Row)
    (h : evaluate q expected submitted = .known false) :
    submitted.Perm expected ∧
      ∀ r, r ∈ expected → relevant q r → r.applicability = .known false := by
  classical
  have hc := knownRequiresClosure q expected submitted false h
  refine ⟨hc,?_⟩
  have hi : interpret (population q submitted) = .known false := by
    simpa [evaluate,hc] using h
  intro r hr hv
  exact negativeRequiresKnownFalse _ hi r
    ((populationExact q submitted r).mpr ⟨hc.mem_iff.mpr hr,hv⟩)

theorem emptyPopulationFalse : interpret [] = .known false := rfl

#print axioms populationExact
#print axioms incompleteUnresolved
#print axioms positiveRequiresWitness
#print axioms negativeRequiresKnownFalse
#print axioms knownRequiresClosure
#print axioms positiveExactWitness
#print axioms absenceRequiresComplete
#print axioms emptyPopulationFalse
end UIF.E67CapabilityDenotation
