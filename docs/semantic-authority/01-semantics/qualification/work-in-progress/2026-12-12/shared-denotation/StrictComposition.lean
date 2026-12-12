import GreenArithmetic

/- Compositional closure lemmas for the pinned RC4.2 abstract Expression
   operand list and strict evaluation skeleton. Exact lexical/value/profile
   evidence is a premise. This does not kernel-verify the JSON decoder. -/
set_option warningAsError true
namespace UIF.StrictComposition

structure Key where
  namespaceId : String
  recordKind : String
  logicalId : String
  revisionId : String
  deriving DecidableEq

structure Language where
  identity : String
  edition : String
  contractDigest : String
  deriving DecidableEq

structure Sig where
  language : Language
  operator : String
  ports : List Key
  result : Key
  deriving DecidableEq

inductive Raw where
  | lit (l : Language) (d : Key)
  | var (l : Language) (d : Key) (name : String)
  | apply (l : Language) (out : Key) (op : String) (operands : List Raw)

def domain : Raw → Key
  | .lit _ d => d
  | .var _ d _ => d
  | .apply _ d _ _ => d

-- Kernel-side order witness. Literal payload conformance and exact lexical
-- lookup have already been checked for these structural proof terms.
mutual
inductive Node : Key → Type where
  | literal (l : Language) (d : Key) : Node d
  | variable (l : Language) (d : Key) (name : String) : Node d
  | application (sig : Sig) (children : Nodes sig.ports) : Node sig.result
inductive Nodes : List Key → Type where
  | nil : Nodes []
  | cons {d : Key} {ds : List Key} : Node d → Nodes ds → Nodes (d::ds)
end

mutual
def erase {d : Key} : Node d → Raw
  | .literal l k => .lit l k
  | .variable l k n => .var l k n
  | .application sig ts => .apply sig.language sig.result sig.operator (eraseNodes ts)
def eraseNodes {ds : List Key} : Nodes ds → List Raw
  | .nil => []
  | .cons t ts => erase t :: eraseNodes ts
end

theorem eraseKeepsResultKey {d : Key} (e : Node d) :
    domain (erase e) = d := by cases e <;> rfl

theorem eraseKeepsOrderedInputVector {ds : List Key} :
    (ts : Nodes ds) → (eraseNodes ts).map domain = ds
  | .nil => rfl
  | .cons t ts => by
      simp [eraseNodes,eraseKeepsResultKey,eraseKeepsOrderedInputVector ts]

def portsMatch (s : Sig) (l : Language) (o : String) (r : Key) (as : List Raw) : Prop :=
  s.language=l ∧ s.operator=o ∧ s.result=r ∧ s.ports=as.map domain

instance (s : Sig) (l : Language) (o : String) (r : Key) (as : List Raw) :
    Decidable (portsMatch s l o r as) := by unfold portsMatch; infer_instance

def unique {α : Type} (xs : List α) : Option α :=
  match xs with | [x] => some x | _ => none

theorem uniqueIff {α : Type} (xs : List α) (x : α) :
    unique xs = some x ↔ xs=[x] := by
  cases xs with
  | nil => simp [unique]
  | cons a ts => cases ts <;> simp [unique]

def resolveSignature (registry : List Sig) (l : Language) (o : String) (r : Key)
    (args : List Raw) : Option Sig :=
  unique (registry.filter (fun s => decide (portsMatch s l o r args)))

theorem matchedErasure (s : Sig) (ts : Nodes s.ports) :
    portsMatch s s.language s.operator s.result (eraseNodes ts) :=
  ⟨rfl,rfl,rfl,(eraseKeepsOrderedInputVector ts).symm⟩

theorem resolvedExactSignature
    (registry : List Sig) (l : Language) (o : String) (r : Key) (args : List Raw)
    (s : Sig) (h : resolveSignature registry l o r args = some s) :
    s ∈ registry ∧ portsMatch s l o r args ∧
      ∀ other, other ∈ registry → portsMatch other l o r args → other = s := by
  have hf := (uniqueIff _ _).mp h
  have hs : s ∈ registry.filter (fun t => decide (portsMatch t l o r args)) := by rw [hf]; simp
  have hm := List.mem_filter.mp hs
  refine ⟨hm.1,of_decide_eq_true hm.2,?_⟩
  intro other hr hmatch
  have hi : other ∈ registry.filter (fun t => decide (portsMatch t l o r args)) :=
    List.mem_filter.mpr ⟨hr,decide_eq_true hmatch⟩
  rw [hf] at hi
  exact List.mem_singleton.mp hi

theorem doubleOccurrenceExactSignatureRejected
    (l : Language) (o : String) (r : Key) (args : List Raw)
    (s : Sig) (h : portsMatch s l o r args) :
    resolveSignature [s,s] l o r args = none := by
  have ht : decide (portsMatch s l o r args) = true := decide_eq_true h
  simp [resolveSignature,ht,unique]

theorem reversingDistinctPortsCannotReuseSignature
    (s : Sig) (l : Language) (o : String) (r : Key) (a b : Raw)
    (h : portsMatch s l o r [a,b]) (hne : domain a ≠ domain b) :
    ¬ portsMatch s l o r [b,a] := by
  intro swapped
  have he := h.2.2.2.symm.trans swapped.2.2.2
  exact hne (List.cons.inj he).1

theorem resolvedOperandIndexRemainsExact
    (registry : List Sig) (l : Language) (o : String) (r : Key) (args : List Raw)
    (s : Sig) (h : resolveSignature registry l o r args = some s) (i : Nat) :
    s.ports[i]? = (args.map domain)[i]? := by
  rw [(resolvedExactSignature registry l o r args s h).2.1.2.2.2]

theorem changingOnlyPortRevisionRemainsADifferentType
    (k : Key) (newRevision : String) (h : k.revisionId ≠ newRevision) :
    k ≠ {k with revisionId:=newRevision} := by
  intro e
  exact h (congrArg Key.revisionId e)

inductive Status where
  | known | absent | unknown | withheld | invalid | notApplicable
  deriving DecidableEq

def strict (xs : List Status) (operatorResult : Status) : Status :=
  if Status.invalid ∈ xs then .invalid
  else if Status.withheld ∈ xs then .withheld
  else if xs.all (fun x => decide (x = .known)) then operatorResult
  else .unknown

theorem strictInvalid (xs : List Status) (result : Status) (h : Status.invalid ∈ xs) :
    strict xs result = .invalid := by simp [strict,h]

theorem strictWithheld (xs : List Status) (result : Status)
    (h : Status.withheld ∈ xs) (noInvalid : Status.invalid ∉ xs) :
    strict xs result = .withheld := by simp [strict,h,noInvalid]

theorem strictKnownNeedsExactConditions (xs : List Status) (result : Status) :
    strict xs result = .known ↔ (∀ x, x ∈ xs → x=.known) ∧ result=.known := by
  constructor
  · intro h
    by_cases hi : Status.invalid ∈ xs
    · simp [strict,hi] at h
    by_cases hw : Status.withheld ∈ xs
    · simp [strict,hi,hw] at h
    by_cases ha : xs.all (fun x => decide (x = .known)) = true
    · have hon (x : Status) (hm : x ∈ xs) : x=.known :=
        of_decide_eq_true (List.all_eq_true.mp ha x hm)
      exact ⟨hon,by simpa [strict,hi,hw,ha] using h⟩
    · simp [strict,hi,hw,ha] at h
  · intro h
    have hi : Status.invalid ∉ xs := fun he => by cases h.1 _ he
    have hw : Status.withheld ∉ xs := fun he => by cases h.1 _ he
    have ha : xs.all (fun x => decide (x = .known)) = true := List.all_eq_true.mpr
      (fun x hx => decide_eq_true (h.1 x hx))
    simp [strict,hi,hw,ha,h.2]

-- Any *strict* dependency path. Introspection and unselected alternatives
-- deliberately do not add edges to this relation.
inductive StrictPath : Status → Status → Prop where
  | base (s : Status) : StrictPath s s
  | step (inputs : List Status) (result child final : Status)
      (member : child ∈ inputs) (ongoing : StrictPath child final) :
      StrictPath (strict inputs result) final

theorem anyDepthKnownAlongStrictEdges {root leaf : Status}
    (h : StrictPath root leaf) (known : root=.known) : leaf=.known := by
  induction h with
  | base s => exact known
  | step xs r c l hc _rest ih =>
    exact ih (((strictKnownNeedsExactConditions xs r).mp known).1 c hc)

theorem invalidSurvivesAnyDepthOfStrictEdges {root leaf : Status}
    (h : StrictPath root leaf) (invalid : leaf=.invalid) : root=.invalid := by
  induction h with
  | base s => exact invalid
  | step xs r c l hc _rest ih =>
    have hi := ih invalid
    exact strictInvalid xs r (hi ▸ hc)

open UIF.GreenArithmetic (Value)
def disposition {α : Type} : Value α → Status
  | .known _ => .known
  | .absent => .absent
  | .unknown => .unknown
  | .withheld => .withheld
  | .invalid => .invalid
  | .notApplicable => .notApplicable

def inspect {α : Type} (value : Value α) : Value Status := .known (disposition value)
def conditional {α : Type} (c : Value Bool)
    (yes no : Unit → Value α) : Value α :=
  match c with
  | .known true => yes ()
  | .known false => no ()
  | .invalid => .invalid
  | .withheld => .withheld
  | _ => .unknown

theorem statusIntrospectionIsExplicitBoundary {α : Type} (v : Value α) :
    disposition (inspect v) = .known := rfl

theorem noInvalidPropagationAcrossStatusBoundary :
    inspect (.invalid : Value Bool) = .known Status.invalid := rfl

theorem statusesNormalizeOnlyAtStrictValueRequiredPosition :
    strict [.absent] .known = .unknown ∧
    strict [.notApplicable] .known = .unknown ∧
    inspect (.absent : Value Bool) = .known Status.absent ∧
    inspect (.notApplicable : Value Bool) = .known Status.notApplicable := by
  decide

theorem knownChoiceOnlyUsesSelectedBranch {α : Type} (yes no : Unit → Value α) :
    conditional (.known true) yes no = yes () ∧
    conditional (.known false) yes no = no () := ⟨rfl,rfl⟩

theorem unknownGuardNoSameBranchShortcut {α : Type} (value : Value α) :
    conditional .unknown (fun _ => value) (fun _ => value) = .unknown := rfl

theorem withheldGuardIsNotAnInvalidBranch :
    conditional (.withheld : Value Bool) (fun _ => (.invalid : Value Bool)) (fun _ => .invalid) = .withheld := rfl

def rationalResult (op : UIF.GreenArithmetic.Arith) (a b : Rat) : Value Rat :=
  match UIF.GreenArithmetic.exact op a b with
  | some x => .known x
  | none => .invalid

-- The all-known, well-sorted term cannot be promoted to established value
-- solely from syntax. A payload-level arithmetic failure still propagates.
theorem wellSortedKnownOperandsNeedNotYieldKnownValue (x : Rat) :
    UIF.GreenArithmetic.strictBinary (rationalResult .div) (.known x) (.known 0) = .invalid := by
  simp [UIF.GreenArithmetic.strictBinary,rationalResult,UIF.GreenArithmetic.exactZeroDivisorRejected]

#print axioms eraseKeepsResultKey
#print axioms eraseKeepsOrderedInputVector
#print axioms uniqueIff
#print axioms matchedErasure
#print axioms resolvedExactSignature
#print axioms doubleOccurrenceExactSignatureRejected
#print axioms reversingDistinctPortsCannotReuseSignature
#print axioms resolvedOperandIndexRemainsExact
#print axioms changingOnlyPortRevisionRemainsADifferentType
#print axioms strictInvalid
#print axioms strictWithheld
#print axioms strictKnownNeedsExactConditions
#print axioms anyDepthKnownAlongStrictEdges
#print axioms invalidSurvivesAnyDepthOfStrictEdges
#print axioms statusIntrospectionIsExplicitBoundary
#print axioms noInvalidPropagationAcrossStatusBoundary
#print axioms statusesNormalizeOnlyAtStrictValueRequiredPosition
#print axioms knownChoiceOnlyUsesSelectedBranch
#print axioms unknownGuardNoSameBranchShortcut
#print axioms withheldGuardIsNotAnInvalidBranch
#print axioms wellSortedKnownOperandsNeedNotYieldKnownValue
end UIF.StrictComposition

