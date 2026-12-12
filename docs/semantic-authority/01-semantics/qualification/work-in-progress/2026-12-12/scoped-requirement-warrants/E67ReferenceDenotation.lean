import E67TypedScalar
import E67TemporalLineage

/- Scoped C04/C31/C34/C44 mathematical internal reference denotation.
   The independent historical archive and baseline member population
   are inputs. Identity tokens abstract exact catalogue identities.
   External reference validation, authentication, reference contracts
   and actual catalogue decoding are separate obligations. -/
namespace UIF.E67ReferenceDenotation
open UIF.E67TypedScalar (Value)
open UIF.E67TemporalLineage (Stamp View Interval visible contains)

structure Subject where
  namespaceId : Nat
  kind : Nat
  logicalId : Nat
  deriving DecidableEq

structure Exact where
  subject : Subject
  revision : Nat
  deriving DecidableEq

structure Revision where
  identity : Exact
  stamp : Stamp
  deriving DecidableEq

structure Member where
  baseline : Nat
  partition : Nat
  revision : Revision
  validity : Interval
  deriving DecidableEq

structure Logical where
  subject : Subject
  baseline : Nat
  partition : Nat
  view : View

def relevant (q : Logical) (m : Member) : Prop :=
  m.baseline = q.baseline ∧ m.partition = q.partition ∧
    m.revision.identity.subject = q.subject ∧
    visible q.view m.revision.stamp ∧ contains m.validity q.view.validAt

noncomputable def selected (q : Logical) (ms : List Member) : List Member := by
  classical
  exact ms.filter (fun m => decide (relevant q m))

def sole {α : Type} (xs : List α) : Option α :=
  match xs with | [x] => some x | _ => none

theorem soleIff {α : Type} (xs : List α) (x : α) :
    sole xs = some x ↔ xs = [x] := by
  cases xs with
  | nil => simp [sole]
  | cons a as =>
    cases as <;> simp [sole]

noncomputable def logicalResult (q : Logical) (expected submitted : List Member) :
    Value Exact := by
  classical
  exact if submitted.Perm expected then
    match sole (selected q submitted) with
    | some m => .known m.revision.identity
    | none => .unknown
  else .unknown

noncomputable def exactResult (x : Exact) (archive : List Revision) : Value Exact := by
  classical
  exact match sole (archive.filter (fun r => decide (r.identity = x))) with
    | some r => .known r.identity
    | none => .unknown

theorem selectedIff (q : Logical) (ms : List Member) (m : Member) :
    m ∈ selected q ms ↔ m ∈ ms ∧ relevant q m := by
  classical
  simp [selected]

theorem logicalKnown (q : Logical) (expected submitted : List Member) (x : Exact)
    (h : logicalResult q expected submitted = .known x) :
    submitted.Perm expected ∧ ∃ m, selected q submitted = [m] ∧
      m.revision.identity = x ∧ m ∈ expected ∧ relevant q m := by
  classical
  by_cases hc : submitted.Perm expected
  · refine ⟨hc,?_⟩
    cases hs : sole (selected q submitted) with
    | none => simp [logicalResult,hc,hs] at h
    | some m =>
      have he := (soleIff _ _).mp hs
      have hi : m.revision.identity = x := by simpa [logicalResult,hc,hs] using h
      have hm : m ∈ selected q submitted := by rw [he]; simp
      have hr := (selectedIff q submitted m).mp hm
      exact ⟨m,he,hi,hc.mem_iff.mp hr.1,hr.2⟩
  · simp [logicalResult,hc] at h

theorem logicalMismatch (q : Logical) (expected submitted : List Member)
    (h : ¬ submitted.Perm expected) : logicalResult q expected submitted = .unknown := by
  classical
  simp [logicalResult,h]

theorem logicalAmbiguity (q : Logical) (expected submitted : List Member)
    (a b : Member) (ha : a ∈ expected) (hb : b ∈ expected)
    (ra : relevant q a) (rb : relevant q b) (hne : a ≠ b) (x : Exact) :
    logicalResult q expected submitted ≠ .known x := by
  intro h
  obtain ⟨hc,m,he,_,_,_⟩ := logicalKnown q expected submitted x h
  have h1 := (selectedIff q submitted a).mpr ⟨hc.mem_iff.mpr ha,ra⟩
  have h2 := (selectedIff q submitted b).mpr ⟨hc.mem_iff.mpr hb,rb⟩
  rw [he] at h1 h2
  exact hne ((List.mem_singleton.mp h1).trans (List.mem_singleton.mp h2).symm)

theorem noCrossPartition (q : Logical) (expected submitted : List Member) (x : Exact)
    (h : logicalResult q expected submitted = .known x) :
    ∃ m, m ∈ expected ∧ m.revision.identity = x ∧ m.partition = q.partition ∧
      m.baseline = q.baseline ∧ x.subject = q.subject := by
  obtain ⟨_,m,_,hi,hm,hr⟩ := logicalKnown q expected submitted x h
  exact ⟨m,hm,hi,hr.2.1,hr.1,hi ▸ hr.2.2.1⟩

theorem logicalVisible (q : Logical) (expected submitted : List Member) (x : Exact)
    (h : logicalResult q expected submitted = .known x) :
    ∃ m, m ∈ expected ∧ m.revision.identity = x ∧
      visible q.view m.revision.stamp ∧ contains m.validity q.view.validAt := by
  obtain ⟨_,m,_,hi,hm,hr⟩ := logicalKnown q expected submitted x h
  exact ⟨m,hm,hi,hr.2.2.2.1,hr.2.2.2.2⟩

theorem exactNeverAliases (x y : Exact) (archive : List Revision)
    (h : exactResult x archive = .known y) : x = y := by
  classical
  cases hs : sole (archive.filter (fun r => decide (r.identity = x))) with
  | none => simp [exactResult,hs] at h
  | some r =>
    have he := (soleIff _ _).mp hs
    have hr : r ∈ archive.filter (fun r => decide (r.identity = x)) := by rw [he]; simp
    have hx : r.identity = x := of_decide_eq_true (List.mem_filter.mp hr).2
    have hy : r.identity = y := by simpa [exactResult,hs] using h
    exact hx.symm.trans hy

theorem exactHistoricalWitness (r : Revision) :
    exactResult r.identity [r] = .known r.identity := by
  classical
  simp [exactResult,sole]

#print axioms soleIff
#print axioms selectedIff
#print axioms logicalKnown
#print axioms logicalMismatch
#print axioms logicalAmbiguity
#print axioms noCrossPartition
#print axioms logicalVisible
#print axioms exactNeverAliases
#print axioms exactHistoricalWitness
end UIF.E67ReferenceDenotation
