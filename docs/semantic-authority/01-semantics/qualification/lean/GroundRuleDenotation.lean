import SupportFixedPoint

/- C40/C48: a concrete ground-rule denotation, not a free consequence
   function. Atom indices refer to an independently fixed ordered ground
   domain. Explicit negative support is a bit, never negation by absence.
   Frozen lower-stratum predicates enter as established constants only.
   Translation of arbitrary lexical/UIF ASTs and completeness proofs is open. -/
namespace UIF.GroundRuleDenotation
open UIF.ValueInference UIF.SupportFixedPoint

def readSupport : List Support → Nat → Support
  | [], _ => ⟨false,false⟩
  | a :: _, 0 => a
  | _ :: t, n+1 => readSupport t n

def readBit (s : List Support) (i : Nat) (positive : Bool) : Bool :=
  if positive then (readSupport s i).positive else (readSupport s i).negative

theorem readSupportMonotone {a b : List Support} (h : ListLE a b) (i : Nat) :
    knowledgeLE (readSupport a i) (readSupport b i) := by
  induction h generalizing i with
  | nil => simp [readSupport,knowledgeLE]
  | cons hp _ ih =>
    cases i with
    | zero => exact hp
    | succ i => exact ih i

theorem readBitMonotone {a b : List Support} (h : ListLE a b) (i : Nat)
    (positive : Bool) (ht : readBit a i positive = true) : readBit b i positive = true := by
  have hs := readSupportMonotone h i
  cases positive with
  | false => exact hs.2 ht
  | true => exact hs.1 ht

inductive Body where
  | frozen (value : Bool)
  | bit (index : Nat) (positive : Bool)
  | both (a b : Body)
  | either (a b : Body)

def holds : Body → List Support → Prop
  | .frozen b, _ => b = true
  | .bit i p, s => readBit s i p = true
  | .both a b, s => holds a s ∧ holds b s
  | .either a b, s => holds a s ∨ holds b s

def bodyClosed (n : Nat) : Body → Prop
  | .frozen _ => True
  | .bit i _ => i < n
  | .both a b | .either a b => bodyClosed n a ∧ bodyClosed n b

theorem bodyMonotone (e : Body) {a b : List Support} (h : ListLE a b) :
    holds e a → holds e b := by
  induction e with
  | frozen _ => exact fun x => x
  | bit i p => exact readBitMonotone h i p
  | both x y ix iy => exact fun z => ⟨ix z.1,iy z.2⟩
  | either x y ix iy => exact fun z => z.elim (fun hx => Or.inl (ix hx)) (fun hy => Or.inr (iy hy))

structure Rule where
  index : Nat
  positive : Bool
  body : Body

def closed (n : Nat) (rs : List Rule) : Prop :=
  ∀ r, r ∈ rs → r.index < n ∧ bodyClosed n r.body

def fires (rs : List Rule) (s : List Support) (i : Nat) (p : Bool) : Prop :=
  ∃ r, r ∈ rs ∧ r.index = i ∧ r.positive = p ∧ holds r.body s

theorem firesMonotone (rs : List Rule) {a b : List Support} (h : ListLE a b)
    (i : Nat) (p : Bool) : fires rs a i p → fires rs b i p := by
  intro hf
  obtain ⟨r,hr,hi,hp,hb⟩ := hf
  exact ⟨r,hr,hi,hp,bodyMonotone r.body h hb⟩

noncomputable def addBit (old : Bool) (new : Prop) : Bool := by
  classical
  exact if new then true else old

theorem addBitInflationary (b : Bool) (p : Prop) (h : b = true) :
    addBit b p = true := by
  classical
  simp [addBit,h]

theorem addBitMonotone (a b : Bool) (p q : Prop)
    (old : a = true → b = true) (new : p → q) :
    addBit a p = true → addBit b q = true := by
  classical
  intro h
  by_cases hp : p
  · have hq := new hp
    simp [addBit,hq]
  · have ha : a = true := by simpa [addBit,hp] using h
    exact addBitInflationary b q (old ha)

noncomputable def addAt (rs : List Rule) (orig : List Support) (i : Nat)
    (a : Support) : Support :=
  ⟨addBit a.positive (fires rs orig i true),
   addBit a.negative (fires rs orig i false)⟩

theorem addAtInflationary (rs : List Rule) (orig : List Support) (i : Nat) (a : Support) :
    knowledgeLE a (addAt rs orig i a) :=
  ⟨addBitInflationary _ _,addBitInflationary _ _⟩

theorem addAtMonotone (rs : List Rule) {orig next : List Support}
    (h : ListLE orig next) (i : Nat) {a b : Support} (hs : knowledgeLE a b) :
    knowledgeLE (addAt rs orig i a) (addAt rs next i b) :=
  ⟨addBitMonotone _ _ _ _ hs.1 (firesMonotone rs h i true),
   addBitMonotone _ _ _ _ hs.2 (firesMonotone rs h i false)⟩

noncomputable def applyFrom (rs : List Rule) (orig : List Support) (i : Nat) :
    List Support → List Support
  | [] => []
  | a :: t => addAt rs orig i a :: applyFrom rs orig (i+1) t

theorem applyLength (rs : List Rule) (orig xs : List Support) (i : Nat) :
    (applyFrom rs orig i xs).length = xs.length := by
  induction xs generalizing i with
  | nil => rfl
  | cons a t ih => simp [applyFrom,ih]

theorem applyInflationary (rs : List Rule) (orig xs : List Support) (i : Nat) :
    ListLE xs (applyFrom rs orig i xs) := by
  induction xs generalizing i with
  | nil => exact ListLE.nil
  | cons a t ih => exact ListLE.cons (addAtInflationary rs orig i a) (ih (i+1))

theorem applyMonotone (rs : List Rule) {orig next xs ys : List Support}
    (h : ListLE orig next) (ht : ListLE xs ys) (i : Nat) :
    ListLE (applyFrom rs orig i xs) (applyFrom rs next i ys) := by
  induction ht generalizing i with
  | nil => exact ListLE.nil
  | cons hs _ ih => exact ListLE.cons (addAtMonotone rs h i hs) (ih (i+1))

noncomputable def step {n : Nat} (rs : List Rule) (s : State n) : State n :=
  ⟨applyFrom rs s.val 0 s.val,(applyLength rs s.val s.val 0).trans s.property⟩

theorem stepInflationary {n : Nat} (rs : List Rule) (s : State n) :
    stateLE s (step rs s) := applyInflationary rs s.val s.val 0

theorem stepMonotone {n : Nat} (rs : List Rule) (a b : State n) (h : stateLE a b) :
    stateLE (step rs a) (step rs b) := applyMonotone rs h h 0

-- For the actual denotation, monotonicity and inflation are now derived.
-- Closed head/body indices are an additional admission obligation.
theorem groundLeastFixed (n : Nat) (rs : List Rule) :
    step rs (iterate (step rs) (bottom n) (2*n)) = iterate (step rs) (bottom n) (2*n) ∧
    ∀ x, step rs x = x → stateLE (iterate (step rs) (bottom n) (2*n)) x :=
  supportFixedPointBound n (step rs) (stepInflationary rs) (stepMonotone rs)

theorem closedHeadBound (n : Nat) (rs : List Rule) (h : closed n rs)
    (s : List Support) (i : Nat) (p : Bool) (hf : fires rs s i p) : i < n := by
  obtain ⟨r,hr,hi,_,_⟩ := hf
  exact hi ▸ (h r hr).1

-- qualifies is not monotone and cannot be admitted as a same-stratum bit rule.
theorem qualifiesNotMonotone :
    ∃ a b : Support, knowledgeLE a b ∧ qualifies a = true ∧ qualifies b = false := by
  exact ⟨⟨true,false⟩,⟨true,true⟩,by simp [knowledgeLE],rfl,rfl⟩

-- Absence is a distinct frozen lower-stratum proposition.
def absenceEligible (source target : Nat) (complete : Bool) : Prop :=
  source < target ∧ complete = true

theorem sameStratumAbsenceRejected (s : Nat) (c : Bool) :
    ¬ absenceEligible s s c := fun h => Nat.lt_irrefl s h.1

theorem incompleteAbsenceRejected (s t : Nat) :
    ¬ absenceEligible s t false := by simp [absenceEligible]

#print axioms readSupportMonotone
#print axioms readBitMonotone
#print axioms bodyMonotone
#print axioms firesMonotone
#print axioms addBitInflationary
#print axioms addBitMonotone
#print axioms addAtInflationary
#print axioms addAtMonotone
#print axioms applyLength
#print axioms applyInflationary
#print axioms applyMonotone
#print axioms stepInflationary
#print axioms stepMonotone
#print axioms groundLeastFixed
#print axioms closedHeadBound
#print axioms qualifiesNotMonotone
#print axioms sameStratumAbsenceRejected
#print axioms incompleteAbsenceRejected
end UIF.GroundRuleDenotation
