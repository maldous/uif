import Init
namespace UIF.CollectionSlice
/-- Keys here are assumed already decoded and normalized in a fixed
    interpretation. A missing projection is unresolved, not zero. -/
inductive Result (α : Type) where | invalid | withheld | unknown | known (v : α)
  deriving DecidableEq, Repr
inductive Kind where | collection | map
  deriving DecidableEq, Repr
inductive CountUnit where
  | participantLogical | participantRevision | binding | relationLogical | relationRevision
  | occurrence | typedValue
  deriving DecidableEq, Repr
structure Row where
  value : Nat
  mapKey : Nat
  participantLogical : Option Nat := none
  participantRevision : Option Nat := none
  binding : Option Nat := none
  relationLogical : Option Nat := none
  relationRevision : Option Nat := none
  deriving Repr
structure Population where
  kind : Kind
  comparisonDomain : Nat
  populationClosed : Bool
  rows : List Row
  deriving Repr

def equalityKey (p : Population) (r : Row) : Nat :=
  match p.kind with | .map => r.mapKey | .collection => r.value

def member (operand : Result Nat) (domain : Nat) (input : Result Population) : Result Bool :=
  match operand, input with
  | .invalid, _ | _, .invalid => .invalid
  | .withheld, _ | _, .withheld => .withheld
  | .known x, .known p =>
    if domain ≠ p.comparisonDomain then .invalid
    else if !p.populationClosed then .unknown
    else .known (p.rows.any (fun r => equalityKey p r == x))
  | _, _ => .unknown

def projected (u : CountUnit) (r : Row) : Option Nat :=
  match u with
  | .participantLogical => r.participantLogical
  | .participantRevision => r.participantRevision
  | .binding => r.binding
  | .relationLogical => r.relationLogical
  | .relationRevision => r.relationRevision
  | .typedValue => some r.value
  | .occurrence => none

def count (u : CountUnit) (input : Result Population) : Result Nat :=
  match input with
  | .invalid => .invalid
  | .withheld => .withheld
  | .unknown => .unknown
  | .known p =>
    if !p.populationClosed then .unknown
    else if u = .occurrence then .known p.rows.length
    else match p.rows.mapM (projected u) with
      | none => .unknown
      | some ids => .known ids.eraseDups.length

theorem memberClosedIff (p : Population) (x : Nat) (closed : p.populationClosed = true) :
    member (.known x) p.comparisonDomain (.known p) = .known true ↔
      ∃ r ∈ p.rows, equalityKey p r = x := by
  simp [member, closed, List.any_eq_true]

theorem knownOccurrencePreservesMultiplicity (p : Population)
    (closed : p.populationClosed = true) :
    count .occurrence (.known p) = .known p.rows.length := by simp [count, closed]

theorem incompleteNeverZero (p : Population) (u : CountUnit)
    (h : p.populationClosed = false) :
    count u (.known p) = .unknown := by simp [count, h]

def row : Row :=
  {value := 99, mapKey := 7, participantLogical := some 1, participantRevision := some 2,
   binding := some 3, relationLogical := some 4, relationRevision := some 5}
def mapInput : Population := ⟨.map, 1, true, [row]⟩
def bagInput : Population := ⟨.collection, 1, true, [row, {row with participantRevision := some 9, binding := some 8}]⟩
example : member (.known 7) 1 (.known mapInput) = .known true := by decide
example : member (.known 99) 1 (.known mapInput) = .known false := by decide
example : member (.known 99) 2 (.known mapInput) = .invalid := by decide
example : member .withheld 1 .invalid = .invalid := by decide
example : count .participantLogical (.known bagInput) = .known 1 := by decide
example : count .participantRevision (.known bagInput) = .known 2 := by decide
example : count .binding (.known bagInput) = .known 2 := by decide
example : count .relationLogical (.known bagInput) = .known 1 := by decide
example : count .relationRevision (.known bagInput) = .known 1 := by decide
example : count .occurrence (.known bagInput) = .known 2 := by decide
example : count .typedValue (.known bagInput) = .known 1 := by decide
example : count .binding (.known {bagInput with rows := [{row with binding := none}]}) = .unknown := by decide
example : count .occurrence (.known {bagInput with populationClosed := false, rows := []}) = .unknown := by decide

#print axioms memberClosedIff
#print axioms knownOccurrencePreservesMultiplicity
#print axioms incompleteNeverZero
end UIF.CollectionSlice
