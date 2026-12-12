import Std

/- General semantic lemmas. All finite list lengths and key types are arbitrary.
   The definitions are mathematical, not implementation/security attestations. -/
namespace UIF.Correspondence

abbrev Selection (K V : Type) := K → Option V

structure Write (K V : Type) where
  target : K
  expected : Option V
  proposed : Option V

def writeKeys {K V : Type} (ws : List (Write K V)) : List K := ws.map Write.target

def validWrite {K V : Type} (s : Selection K V) (w : Write K V) : Prop :=
  s w.target = w.expected ∧ w.expected ≠ w.proposed

def validBatch {K V : Type} (s : Selection K V) (ws : List (Write K V)) : Prop :=
  (writeKeys ws).Nodup ∧ ∀ w, w ∈ ws → validWrite s w

def applyWrite {K V : Type} [DecidableEq K] (s : Selection K V)
    (w : Write K V) : Selection K V :=
  fun k => if k = w.target then w.proposed else s k

def applyBatch {K V : Type} [DecidableEq K] (s : Selection K V) :
    List (Write K V) → Selection K V
  | [] => s
  | w :: ws => applyBatch (applyWrite s w) ws

theorem batchUntouched {K V : Type} [DecidableEq K] (s : Selection K V)
    (ws : List (Write K V)) (k : K) (h : k ∉ writeKeys ws) :
    applyBatch s ws k = s k := by
  induction ws generalizing s with
  | nil => rfl
  | cons w ws ih =>
    have h' : k ≠ w.target ∧ k ∉ writeKeys ws := by
      simpa [writeKeys] using h
    rw [applyBatch, ih (applyWrite s w) h'.2]
    simp [applyWrite, h'.1]

theorem batchWritesExact {K V : Type} [DecidableEq K] (s : Selection K V)
    (ws : List (Write K V)) (w : Write K V)
    (unique : (writeKeys ws).Nodup) (present : w ∈ ws) :
    applyBatch s ws w.target = w.proposed := by
  induction ws generalizing s with
  | nil => simp at present
  | cons h t ih =>
    have hu : h.target ∉ writeKeys t ∧ (writeKeys t).Nodup := by
      simpa [writeKeys] using unique
    rcases List.mem_cons.mp present with he | ht
    · subst h
      rw [applyBatch, batchUntouched (applyWrite s w) t w.target hu.1]
      simp [applyWrite]
    · exact ih (applyWrite s h) hu.2 ht

-- A commit checks the same read snapshot and every selected write before any change.
-- Predicate reads are mathematical functions of the whole snapshot, not merely an ID.
noncomputable def commit {K V : Type} [DecidableEq K]
    (s readSnapshot : Selection K V) (authorized : Prop)
    (predicates : Selection K V → Prop) (ws : List (Write K V)) : Selection K V := by
  classical
  exact if s = readSnapshot ∧ authorized ∧ predicates s ∧ validBatch s ws
    then applyBatch s ws else s

theorem rejectedBatchUnchanged {K V : Type} [DecidableEq K]
    (s readSnapshot : Selection K V) (authorized : Prop)
    (predicates : Selection K V → Prop) (ws : List (Write K V))
    (bad : ¬ (s = readSnapshot ∧ authorized ∧ predicates s ∧ validBatch s ws)) :
    commit s readSnapshot authorized predicates ws = s := by
  classical
  simp [commit, bad]

theorem staleReadRejects {K V : Type} [DecidableEq K]
    (s readSnapshot : Selection K V) (authorized : Prop)
    (predicates : Selection K V → Prop) (ws : List (Write K V))
    (stale : s ≠ readSnapshot) :
    commit s readSnapshot authorized predicates ws = s :=
  rejectedBatchUnchanged s readSnapshot authorized predicates ws (fun h => stale h.1)

theorem unauthorizedRejects {K V : Type} [DecidableEq K]
    (s readSnapshot : Selection K V) (authorized : Prop)
    (predicates : Selection K V → Prop) (ws : List (Write K V))
    (bad : ¬ authorized) :
    commit s readSnapshot authorized predicates ws = s :=
  rejectedBatchUnchanged s readSnapshot authorized predicates ws (fun h => bad h.2.1)

theorem admittedBatchExact {K V : Type} [DecidableEq K]
    (s readSnapshot : Selection K V) (authorized : Prop)
    (predicates : Selection K V → Prop) (ws : List (Write K V))
    (good : s = readSnapshot ∧ authorized ∧ predicates s ∧ validBatch s ws)
    (w : Write K V) (present : w ∈ ws) :
    commit s readSnapshot authorized predicates ws w.target = w.proposed := by
  classical
  unfold commit
  split
  · exact batchWritesExact s ws w good.2.2.2.1 present
  · rename_i rejected
    exact False.elim (rejected good)

theorem admittedBatchUntouched {K V : Type} [DecidableEq K]
    (s readSnapshot : Selection K V) (authorized : Prop)
    (predicates : Selection K V → Prop) (ws : List (Write K V))
    (good : s = readSnapshot ∧ authorized ∧ predicates s ∧ validBatch s ws)
    (k : K) (absent : k ∉ writeKeys ws) :
    commit s readSnapshot authorized predicates ws k = s k := by
  classical
  unfold commit
  split
  · exact batchUntouched s ws k absent
  · rename_i rejected
    exact False.elim (rejected good)

-- Exact historic archive is immutable by definition; active selection alone changes.
structure History (K R V : Type) where
  active : Selection K R
  archive : R → Option V

def updateHistory {K R V : Type} (h : History K R V)
    (next : Selection K R) : History K R V := ⟨next, h.archive⟩

theorem retirementPreservesArchive {K R V : Type} (h : History K R V)
    (next : Selection K R) (r : R) :
    (updateHistory h next).archive r = h.archive r := rfl

-- Independent two-dimensional visibility; supersession persists after expiry.
structure Entry where
  seq : Nat
  recorded : Int
  start : Int
  finish : Int

structure Frame where
  watermark : Nat
  knownAt : Int
  validAt : Int

def visible (e : Entry) (f : Frame) : Prop :=
  e.seq ≤ f.watermark ∧ e.recorded ≤ f.knownAt

def current (e : Entry) (f : Frame) : Prop :=
  visible e f ∧ e.start ≤ f.validAt ∧ f.validAt < e.finish

def suppressed {R : Type} (records : R → Entry) (replacement : R → R → Prop)
    (boundary : R → Int) (f : Frame) (r : R) : Prop :=
  ∃ q, replacement q r ∧ visible (records q) f ∧ boundary q ≤ f.validAt

def selected {R : Type} (records : R → Entry) (replacement : R → R → Prop)
    (boundary : R → Int) (f : Frame) (r : R) : Prop :=
  current (records r) f ∧ ¬ suppressed records replacement boundary f r

theorem watermarkExcludes (e : Entry) (f : Frame) (h : f.watermark < e.seq) :
    ¬ visible e f := fun hv => Nat.not_lt_of_ge hv.1 h

theorem knowledgeCutoffExcludes (e : Entry) (f : Frame) (h : f.knownAt < e.recorded) :
    ¬ visible e f := fun hv => (Int.not_lt_of_ge hv.2) h

theorem noResurrection {R : Type} (records : R → Entry)
    (replacement : R → R → Prop) (boundary : R → Int) (f : Frame)
    (old replacementId : R) (h : replacement replacementId old)
    (hv : visible (records replacementId) f) (hb : boundary replacementId ≤ f.validAt)
    (_expired : (records replacementId).finish ≤ f.validAt) :
    ¬ selected records replacement boundary f old :=
  fun hs => hs.2 ⟨replacementId,h,hv,hb⟩

theorem suppressionMonotoneInCutoffs {R : Type} (records : R → Entry)
    (replacement : R → R → Prop) (boundary : R → Int) (f g : Frame) (r : R)
    (hw : f.watermark ≤ g.watermark) (hk : f.knownAt ≤ g.knownAt)
    (ht : f.validAt ≤ g.validAt) (h : suppressed records replacement boundary f r) :
    suppressed records replacement boundary g r := by
  obtain ⟨q, hq, hv, hb⟩ := h
  exact ⟨q,hq,⟨Nat.le_trans hv.1 hw, Int.le_trans hv.2 hk⟩,Int.le_trans hb ht⟩

-- Disclosure over an arbitrary observation interface. Released output functions
-- need a factorisation proof through independently permitted inputs.
def LowEq {S I V : Type} (permitted : I → Prop) (read : S → I → V) (a b : S) : Prop :=
  ∀ i, permitted i → read a i = read b i

def DependsOnly {S I V O : Type} (permitted : I → Prop) (read : S → I → V)
    (output : S → O) : Prop :=
  ∀ a b, LowEq permitted read a b → output a = output b

inductive PublicOutput (V : Type) where
  | withheld
  | released (value : V)

noncomputable def publish {S O : Type} (allowed : Prop) (output : S → O) (s : S) : PublicOutput O := by
  classical
  exact if allowed then .released (output s) else .withheld

theorem publishNoninterference {S I V O : Type} (permitted : I → Prop)
    (read : S → I → V) (output : S → O) (allowed : Prop)
    (h : DependsOnly permitted read output) (a b : S) (low : LowEq permitted read a b) :
    publish allowed output a = publish allowed output b := by
  classical
  by_cases ha : allowed
  · simp [publish, ha, h a b low]
  · simp [publish, ha]

theorem releaseDeniedConstant {S O : Type} (allowed : Prop) (output : S → O)
    (a b : S) (denied : ¬ allowed) :
    publish allowed output a = publish allowed output b := by
  classical
  simp [publish, denied]

-- Arbitrary public slot families (not just a single slot): pointwise result
-- follows without a finite mask bound. Shape is represented by fixed slot sort.
theorem allSlotsNoninterference {S I V O Slot : Type}
    (permitted : I → Prop) (read : S → I → V) (allowed : Slot → Prop)
    (output : Slot → S → O) (safe : ∀ j, DependsOnly permitted read (output j))
    (a b : S) (low : LowEq permitted read a b) :
    ∀ j, publish (allowed j) (output j) a = publish (allowed j) (output j) b :=
  fun j => publishNoninterference permitted read (output j) (allowed j) (safe j) a b low

#print axioms batchUntouched
#print axioms batchWritesExact
#print axioms rejectedBatchUnchanged
#print axioms staleReadRejects
#print axioms unauthorizedRejects
#print axioms admittedBatchExact
#print axioms admittedBatchUntouched
#print axioms retirementPreservesArchive
#print axioms watermarkExcludes
#print axioms knowledgeCutoffExcludes
#print axioms noResurrection
#print axioms suppressionMonotoneInCutoffs
#print axioms publishNoninterference
#print axioms releaseDeniedConstant
#print axioms allSlotsNoninterference
end UIF.Correspondence
