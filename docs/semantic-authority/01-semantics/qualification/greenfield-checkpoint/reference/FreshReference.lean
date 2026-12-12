import Init
namespace UIF.FreshReference
/-- Scoped C34 model. The catalogue decoder establishes these fields before
    applying the theorem. Scope and identity keys are separate. -/
structure Subject where
  namespaceId : Nat
  kind : Nat
  logicalId : Nat
  deriving DecidableEq, Repr
structure Exact extends Subject where
  revisionId : Nat
  deriving DecidableEq, Repr
structure Member where
  key : Exact
  baseline : Nat
  partition : Nat
  validFrom : Nat
  validBefore : Nat
  recordedSequence : Nat
  recordedAt : Nat
  deriving DecidableEq, Repr
structure View where
  baseline : Nat
  partition : Nat
  validAt : Nat
  watermark : Nat
  knownAt : Nat
  deriving Repr

def visible (v : View) (s : Subject) (m : Member) : Bool :=
  decide (m.baseline = v.baseline ∧ m.partition = v.partition ∧ m.key.toSubject = s ∧
    m.validFrom ≤ v.validAt ∧ v.validAt < m.validBefore ∧
    m.recordedSequence ≤ v.watermark ∧ m.recordedAt ≤ v.knownAt)

def candidates (v : View) (s : Subject) (rows : List Member) := rows.filter (visible v s)

def logicalResolve (v : View) (s : Subject) (rows : List Member) : Option Exact :=
  match candidates v s rows with
  | [m] => some m.key
  | _ => none

theorem exactSingleton (v : View) (s : Subject) (rows : List Member) (key : Exact) :
    logicalResolve v s rows = some key ↔
      ∃ m, candidates v s rows = [m] ∧ m.key = key := by
  constructor
  · intro h
    unfold logicalResolve at h
    cases hm : candidates v s rows with
    | nil => simp [hm] at h
    | cons a tl =>
      cases tl with
      | nil =>
        refine ⟨a, rfl, ?_⟩
        simpa [hm] using h
      | cons b rest => simp [hm] at h
  · rintro ⟨m, hm, hk⟩
    simp [logicalResolve, hm, hk]

theorem resolutionSound (v : View) (s : Subject) (rows : List Member) (k : Exact)
    (h : logicalResolve v s rows = some k) :
    ∃ m ∈ rows, m.key = k ∧ m.key.toSubject = s ∧
      m.baseline = v.baseline ∧ m.partition = v.partition ∧
      m.validFrom ≤ v.validAt ∧ v.validAt < m.validBefore ∧
      m.recordedSequence ≤ v.watermark ∧ m.recordedAt ≤ v.knownAt := by
  obtain ⟨m, hm, hk⟩ := (exactSingleton v s rows k).mp h
  have hm' : m ∈ candidates v s rows := by simp [hm]
  have p : m ∈ rows ∧ visible v s m = true := List.mem_filter.mp hm'
  simp [visible] at p
  exact ⟨m, p.1, hk, p.2.2.2.1, p.2.1, p.2.2.1, p.2.2.2.2⟩

theorem lateSequenceInvisible (v : View) (s : Subject) (m : Member)
    (h : v.watermark < m.recordedSequence) : visible v s m = false := by
  simp [visible, Nat.not_le_of_gt h]

theorem appendAboveWatermarkStable (v : View) (s : Subject) (earlier later : List Member)
    (h : ∀ m ∈ later, v.watermark < m.recordedSequence) :
    logicalResolve v s (earlier ++ later) = logicalResolve v s earlier := by
  have noLater : later.filter (visible v s) = [] := by
    apply List.filter_eq_nil_iff.mpr
    intro m hm
    simp [lateSequenceInvisible v s m (h m hm)]
  simp [logicalResolve, candidates, List.filter_append, noLater]

inductive RefInput where
  | exact (key : Exact)
  | logical (key : Subject) (partition knownAt : Nat)
  deriving Repr

def exactResolve (v : View) (k : Exact) (rows : List Member) : Option Exact :=
  match rows.filter (fun m => visible v k.toSubject m && decide (m.key = k)) with
  | [m] => some m.key
  | _ => none

/-- The permitted reference output retains the entire exact identity, not the record payload.
    Scope is a pinned receiver premise, not selected by the reference alone. -/
def lookup (v : View) (input : RefInput) (baseline instant : Nat)
    (rows : List Member) : Option Exact :=
  if baseline = v.baseline ∧ instant = v.validAt then
    match input with
    | .exact k => exactResolve v k rows
    | .logical s partition knownAt =>
      if partition = v.partition ∧ knownAt = v.knownAt then logicalResolve v s rows else none
  else none

theorem wrongFrameFails (v : View) (input : RefInput) (baseline instant : Nat)
    (rows : List Member) (h : ¬ (baseline = v.baseline ∧ instant = v.validAt)) :
    lookup v input baseline instant rows = none := by simp [lookup, h]

theorem exactNeverSubstitutes (v : View) (requested actual : Exact) (rows : List Member)
    (h : lookup v (.exact requested) v.baseline v.validAt rows = some actual) :
    actual = requested := by
  unfold lookup at h
  simp only [and_self, ite_true] at h
  change exactResolve v requested rows = some actual at h
  unfold exactResolve at h
  cases hs : rows.filter (fun m => visible v requested.toSubject m && decide (m.key = requested)) with
  | nil => simp [hs] at h
  | cons m t =>
    cases t with
    | nil =>
      have hm : m ∈ rows.filter (fun m => visible v requested.toSubject m && decide (m.key = requested)) := by
        simp [hs]
      have hkey := (List.mem_filter.mp hm).2
      simp at hkey
      have hactual : m.key = actual := by simpa [hs] using h
      exact hactual.symm.trans hkey.2
    | cons a rest => simp [hs] at h

def demoSubject : Subject := ⟨1, 2, 3⟩
def fresh : Member := ⟨⟨demoSubject, 1⟩, 0, 1, 0, 9, 1, 1⟩
def view : View := ⟨0, 1, 1, 1, 1⟩
example : logicalResolve view demoSubject [fresh] = some fresh.key := by decide
example : logicalResolve view demoSubject [fresh, fresh] = none := by decide
example : logicalResolve {view with partition := 2} demoSubject [fresh] = none := by decide
example : logicalResolve {view with validAt := 9} demoSubject [fresh] = none := by decide
example : logicalResolve view demoSubject [{fresh with recordedSequence := 2}] = none := by decide
example : logicalResolve view {demoSubject with kind := 3} [fresh] = none := by decide

example : lookup view (.exact fresh.key) 0 1 [fresh] = some fresh.key := by decide
example : lookup view (.exact {fresh.key with revisionId := 2}) 0 1 [fresh] = none := by decide
example : lookup view (.logical demoSubject 2 1) 0 1 [fresh] = none := by decide
example : lookup view (.logical demoSubject 1 2) 0 1 [fresh] = none := by decide
example : lookup view (.logical demoSubject 1 1) 0 1 [fresh] = some fresh.key := by decide

#print axioms wrongFrameFails
#print axioms exactNeverSubstitutes
#print axioms exactSingleton
#print axioms resolutionSound
#print axioms lateSequenceInvisible
#print axioms appendAboveWatermarkStable
end UIF.FreshReference
