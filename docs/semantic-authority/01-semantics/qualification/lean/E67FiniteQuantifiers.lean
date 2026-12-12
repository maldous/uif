import E67ScalarStatusCorrespondence
import E67ScalarClosure

/- C18/C31: scoped finite classical and logical-support quantifier
   denotation. Independently qualified range completeness is an input;
   this is not a proof of the actual catalogue range selector, arbitrary
   domain conformance, or all lexical quantifier AST variants. -/
namespace UIF.E67FiniteQuantifiers
open UIF.E67TypedScalar
open UIF.E67ScalarStatusCorrespondence (status binaryKnownRequiresBoth)
open UIF.ValueInference (Status Support supportAnd supportOr)
open UIF.E67ScalarClosure (Shape frameExact wellScoped)

def strictFold {α : Type} (op : α → α → α) (unit : α) :
    List (Value α) → Value α
  | [] => .known unit
  | a :: as => strictTwo op a (strictFold op unit as)

theorem foldKnownIff {α : Type} (op : α → α → α) (unit : α)
    (xs : List (Value α)) :
    status (strictFold op unit xs) = .known ↔
      ∀ x, x ∈ xs → status x = .known := by
  induction xs with
  | nil => simp [strictFold,status]
  | cons a as ih =>
    rw [strictFold,binaryKnownRequiresBoth,ih]
    simp

theorem foldKnownPayloads {α : Type} (op : α → α → α) (unit : α)
    (xs : List α) :
    strictFold op unit (xs.map Value.known) = .known (xs.foldr op unit) := by
  induction xs with
  | nil => rfl
  | cons a as ih => simp [strictFold,strictTwo,ih]

theorem foldInvalidDominates {α : Type} (op : α → α → α) (unit : α)
    (xs : List (Value α)) (h : Value.invalid ∈ xs) :
    strictFold op unit xs = .invalid := by
  induction xs with
  | nil => simp at h
  | cons a as ih =>
    rcases List.mem_cons.mp h with he | ht
    · subst a
      exact strictInvalidLeft op _
    · rw [strictFold,ih ht]
      exact strictInvalidRight op a

def quantify {α β : Type} (op : β → β → β) (unit : β)
    (completeRange : Bool) (range : Value (List α))
    (predicate : α → Value β) : Value β :=
  match range with
  | .known xs => if completeRange then strictFold op unit (xs.map predicate) else .unknown
  | .invalid => .invalid
  | .withheld => .withheld
  | _ => .unknown

theorem quantifiedKnownRequiresComplete {α β : Type}
    (op : β → β → β) (unit : β) (completeRange : Bool)
    (range : Value (List α)) (p : α → Value β) (v : β)
    (h : quantify op unit completeRange range p = .known v) :
    completeRange = true ∧ ∃ xs, range = .known xs ∧
      ∀ x, x ∈ xs → status (p x) = .known := by
  cases range with
  | known xs =>
    cases completeRange with
    | false => simp [quantify] at h
    | true =>
      refine ⟨rfl,xs,rfl,?_⟩
      intro x hx
      have hf : status (strictFold op unit (xs.map p)) = .known := by
        change strictFold op unit (xs.map p) = .known v at h
        rw [h]
        rfl
      exact (foldKnownIff op unit (xs.map p)).mp hf (p x)
        (List.mem_map.mpr ⟨x,hx,rfl⟩)
  | invalid => simp [quantify] at h
  | withheld => simp [quantify] at h
  | unknown => simp [quantify] at h
  | absent => simp [quantify] at h
  | notApplicable => simp [quantify] at h

def forallValue {α : Type} := @quantify α Bool (· && ·) true
def existsValue {α : Type} := @quantify α Bool (· || ·) false
def supportForallValue {α : Type} := @quantify α Support supportAnd ⟨true,false⟩
def supportExistsValue {α : Type} := @quantify α Support supportOr ⟨false,true⟩

theorem emptyForall {α : Type} (p : α → Value Bool) :
    forallValue true (.known []) p = .known true := rfl
theorem emptyExists {α : Type} (p : α → Value Bool) :
    existsValue true (.known []) p = .known false := rfl
theorem emptySupportForall {α : Type} (p : α → Value Support) :
    supportForallValue true (.known []) p = .known ⟨true,false⟩ := rfl
theorem emptySupportExists {α : Type} (p : α → Value Support) :
    supportExistsValue true (.known []) p = .known ⟨false,true⟩ := rfl
theorem incompleteNeverKnown {α β : Type} (op : β → β → β) (unit : β)
    (xs : List α) (p : α → Value β) :
    quantify op unit false (.known xs) p = .unknown := rfl

theorem unknownCannotBeShortCircuited :
    strictFold (· && ·) true [.known false,.unknown] = .unknown ∧
    strictFold (· || ·) false [.known true,.unknown] = .unknown := by
  exact ⟨rfl,rfl⟩

theorem supportZeroDistinctFromUnknown :
    supportExistsValue true (.known [0]) (fun _ => .known ⟨false,false⟩) =
      .known ⟨false,false⟩ ∧
    supportExistsValue false (.known [0]) (fun _ => .known ⟨false,false⟩) =
      .unknown := by exact ⟨rfl,rfl⟩

-- A typed integer binder extends the lexical frame at index zero.
-- Static validation precedes evaluation even for empty ranges.
def intQuantifier (universal : Bool) (s : Shape) (f : Frame)
    (completeRange : Bool) (range : Value (List Int)) (body : Expr Bool) : Value Bool :=
  if frameExact s f && wellScoped ⟨s.boolCount,s.intCount+1⟩ body then
    let predicate := fun i => eval ⟨f.bools,.known i :: f.ints⟩ body
    if universal then forallValue completeRange range predicate
    else existsValue completeRange range predicate
  else .invalid

theorem malformedBodyRejectedOnEmpty :
    intQuantifier true ⟨0,0⟩ ⟨[],[]⟩ true (.known []) (.boolVar 0) = .invalid := rfl
theorem integerBinderWitness :
    intQuantifier true ⟨0,0⟩ ⟨[],[]⟩ true (.known [1,2])
      (.intLt (.intVar 0) (.intLit (.known 3))) = .known true := rfl
theorem integerBinderCounterexample :
    intQuantifier true ⟨0,0⟩ ⟨[],[]⟩ true (.known [1,3])
      (.intLt (.intVar 0) (.intLit (.known 3))) = .known false := rfl

#print axioms foldKnownIff
#print axioms foldKnownPayloads
#print axioms foldInvalidDominates
#print axioms quantifiedKnownRequiresComplete
#print axioms emptyForall
#print axioms emptyExists
#print axioms emptySupportForall
#print axioms emptySupportExists
#print axioms incompleteNeverKnown
#print axioms unknownCannotBeShortCircuited
#print axioms supportZeroDistinctFromUnknown
#print axioms malformedBodyRejectedOnEmpty
#print axioms integerBinderWitness
#print axioms integerBinderCounterexample
end UIF.E67FiniteQuantifiers
