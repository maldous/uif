import Std

/- C51 / R508 typed observation model. Exact IDs stand for independently
   interpreted identities, not digests or external authentication. Public
   slots and authorization are fixed independently of the state. The
   expression grammar is selected, not the entire UIF operator language. -/
namespace UIF.DisclosureDenotation

inductive Facet where
  | existence | identity | payload | status | cardinality | provenance | digest | relationship | derivedResult
  deriving DecidableEq

inductive Segment where
  | field (identity : Nat)
  | feature (identity : Nat)
  | listIndex (index : Nat)
  | setElement (key : Nat)
  | bagOccurrence (key index : Nat)
  | mapKey (key : Nat)
  deriving DecidableEq

structure Frame where
  observer : Nat
  action : Nat
  sourceScope : Nat
  destinationScope : Nat
  evaluation : Nat
  subject : Nat
  path : List Segment
  deriving DecidableEq

structure Request where
  frame : Frame
  facet : Facet
  deriving DecidableEq

structure Gate where
  grant : Bool
  policyComplete : Bool
  permit : Bool
  scopeAccess : Bool
  sensitivity : Bool
  obligations : Bool
  rawSecret : Bool

def gateOK (g : Gate) : Prop :=
  g.grant = true ∧ g.policyComplete = true ∧ g.permit = true ∧
  g.scopeAccess = true ∧ g.sensitivity = true ∧ g.obligations = true ∧ g.rawSecret = false

def existenceRequest (f : Frame) : Request := ⟨f,.existence⟩

inductive Presence where
  | present | absent | unknown
  deriving DecidableEq

def presenceOf (found complete : Bool) : Presence :=
  if found then .present else if complete then .absent else .unknown

structure State where
  found : Frame → Bool
  complete : Frame → Bool
  data : Request → Int

def presence (s : State) (f : Frame) : Presence := presenceOf (s.found f) (s.complete f)

theorem noIncompleteAbsence (found : Bool) :
    presenceOf found false ≠ .absent := by
  cases found <;> decide

theorem absenceRequiresCompleteness (found complete : Bool)
    (h : presenceOf found complete = .absent) : found = false ∧ complete = true := by
  cases found <;> cases complete <;> simp [presenceOf] at h ⊢

def directAllowed (trusted : Request → Gate) (r : Request) : Prop :=
  gateOK (trusted r) ∧ r.facet ≠ .derivedResult ∧ gateOK (trusted (existenceRequest r.frame))

def inputAllowed (trusted : Request → Gate) (r : Request) : Prop :=
  directAllowed trusted r ∧ r.facet ≠ .existence

def inputValue (s : State) (r : Request) : Option Int :=
  match presence s r.frame with
  | .present => some (s.data r)
  | _ => none

inductive Expr where
  | literal (value : Int)
  | input (request : Request)
  | plus (a b : Expr)
  | negate (a : Expr)
  deriving DecidableEq

def eval : Expr → State → Option Int
  | .literal n, _ => some n
  | .input r, s => inputValue s r
  | .plus a b, s => do
      let x ← eval a s
      let y ← eval b s
      pure (x+y)
  | .negate a, s => (eval a s).map (fun x => -x)

def inputsAllowed (trusted : Request → Gate) : Expr → Prop
  | .literal _ => True
  | .input r => inputAllowed trusted r
  | .plus a b => inputsAllowed trusted a ∧ inputsAllowed trusted b
  | .negate a => inputsAllowed trusted a

structure DerivedRequest where
  frame : Frame
  expressionId : Nat
  profileId : Nat
  expression : Expr
  deriving DecidableEq

def resultRequest (d : DerivedRequest) : Request := ⟨d.frame,.derivedResult⟩

-- Declassification is independently authorized for an exact complete
-- request including expression, not simply for a reused expression ID.
def derivedAllowed (trusted : Request → Gate)
    (declass : DerivedRequest → Prop) (d : DerivedRequest) : Prop :=
  gateOK (trusted (resultRequest d)) ∧
    (inputsAllowed trusted d.expression ∨ declass d)

structure LowEq (trusted : Request → Gate) (declass : DerivedRequest → Prop)
    (x y : State) : Prop where
  presenceEq : ∀ f, gateOK (trusted (existenceRequest f)) → presence x f = presence y f
  dataEq : ∀ r, inputAllowed trusted r → x.data r = y.data r
  declassEq : ∀ d, declass d → gateOK (trusted (resultRequest d)) → eval d.expression x = eval d.expression y

theorem inputPreserved {trusted : Request → Gate} {declass : DerivedRequest → Prop}
    {x y : State} (h : LowEq trusted declass x y) (r : Request)
    (hr : inputAllowed trusted r) : inputValue x r = inputValue y r := by
  have hp := h.presenceEq r.frame hr.1.2.2
  have hd := h.dataEq r hr
  unfold inputValue
  rw [hp,hd]

theorem expressionPreserved {trusted : Request → Gate} {declass : DerivedRequest → Prop}
    {x y : State} (h : LowEq trusted declass x y) (e : Expr)
    (he : inputsAllowed trusted e) : eval e x = eval e y := by
  induction e with
  | literal _ => rfl
  | input r => exact inputPreserved h r he
  | plus a b ia ib =>
    simp only [eval,ia he.1,ib he.2]
  | negate a ia =>
    simp only [eval,ia he]

inductive Observation where
  | withheld
  | existence (result : Presence)
  | absent
  | unknown
  | known (value : Int)

noncomputable def observeDirect (trusted : Request → Gate)
    (r : Request) (s : State) : Observation := by
  classical
  exact if directAllowed trusted r then
    if r.facet = .existence then .existence (presence s r.frame)
    else match presence s r.frame with
      | .present => .known (s.data r)
      | .absent => .absent
      | .unknown => .unknown
    else .withheld

noncomputable def observeDerived (trusted : Request → Gate)
    (declass : DerivedRequest → Prop) (d : DerivedRequest) (s : State) : Observation := by
  classical
  exact if derivedAllowed trusted declass d then
    match eval d.expression s with | some v => .known v | none => .unknown
  else .withheld

theorem directDeniedConstant (trusted : Request → Gate) (r : Request) (s : State)
    (h : ¬ directAllowed trusted r) : observeDirect trusted r s = .withheld := by
  classical
  simp [observeDirect,h]

theorem directRawSecretWithheld (trusted : Request → Gate) (r : Request) (s : State)
    (h : (trusted r).rawSecret = true) : observeDirect trusted r s = .withheld := by
  apply directDeniedConstant
  intro allowed
  have hr := allowed.1.2.2.2.2.2.2
  simp [h] at hr

theorem incompletePolicyWithholds (trusted : Request → Gate) (r : Request) (s : State)
    (h : (trusted r).policyComplete = false) : observeDirect trusted r s = .withheld := by
  apply directDeniedConstant
  intro allowed
  have hr := allowed.1.2.1
  simp [h] at hr

theorem directNoninterference {trusted : Request → Gate} {declass : DerivedRequest → Prop}
    {x y : State} (h : LowEq trusted declass x y) (r : Request) :
    observeDirect trusted r x = observeDirect trusted r y := by
  classical
  by_cases hr : directAllowed trusted r
  · have hp := h.presenceEq r.frame hr.2.2
    by_cases he : r.facet = .existence
    · simp [observeDirect,hr,he,hp]
    · have hd := h.dataEq r ⟨hr,he⟩
      simp [observeDirect,hr,he,hp,hd]
  · simp [observeDirect,hr]

theorem derivedNoninterference {trusted : Request → Gate} {declass : DerivedRequest → Prop}
    {x y : State} (h : LowEq trusted declass x y) (d : DerivedRequest) :
    observeDerived trusted declass d x = observeDerived trusted declass d y := by
  classical
  by_cases hr : derivedAllowed trusted declass d
  · have he : eval d.expression x = eval d.expression y :=
      hr.2.elim (fun hi => expressionPreserved h d.expression hi) (fun hd => h.declassEq d hd hr.1)
    simp [observeDerived,hr,he]
  · simp [observeDerived,hr]

theorem unauthorisedDerivedWithheld (trusted : Request → Gate)
    (declass : DerivedRequest → Prop) (d : DerivedRequest) (s : State)
    (hi : ¬ inputsAllowed trusted d.expression) (hd : ¬ declass d) :
    observeDerived trusted declass d s = .withheld := by
  classical
  have bad : ¬ derivedAllowed trusted declass d := fun h => h.2.elim hi hd
  simp [observeDerived,bad]

inductive Slot where
  | direct (r : Request)
  | derived (d : DerivedRequest)

noncomputable def observeSlot (trusted : Request → Gate)
    (declass : DerivedRequest → Prop) (s : State) : Slot → Observation
  | .direct r => observeDirect trusted r s
  | .derived d => observeDerived trusted declass d s

noncomputable def observeAll (trusted : Request → Gate)
    (declass : DerivedRequest → Prop) (slots : List Slot) (s : State) : List Observation :=
  slots.map (observeSlot trusted declass s)

theorem fixedPublicShape (trusted : Request → Gate)
    (declass : DerivedRequest → Prop) (slots : List Slot) (s : State) :
    (observeAll trusted declass slots s).length = slots.length := by
  simp [observeAll]

theorem interfaceNoninterference {trusted : Request → Gate} {declass : DerivedRequest → Prop}
    {x y : State} (h : LowEq trusted declass x y) (slots : List Slot) :
    observeAll trusted declass slots x = observeAll trusted declass slots y := by
  induction slots with
  | nil => rfl
  | cons a t ih =>
    have he : observeSlot trusted declass x a = observeSlot trusted declass y a := by
      cases a with
      | direct r => exact directNoninterference h r
      | derived d => exact derivedNoninterference h d
    change observeSlot trusted declass x a :: observeAll trusted declass t x =
      observeSlot trusted declass y a :: observeAll trusted declass t y
    rw [he,ih]

#print axioms noIncompleteAbsence
#print axioms absenceRequiresCompleteness
#print axioms inputPreserved
#print axioms expressionPreserved
#print axioms directDeniedConstant
#print axioms directRawSecretWithheld
#print axioms incompletePolicyWithholds
#print axioms directNoninterference
#print axioms derivedNoninterference
#print axioms unauthorisedDerivedWithheld
#print axioms fixedPublicShape
#print axioms interfaceNoninterference
end UIF.DisclosureDenotation
