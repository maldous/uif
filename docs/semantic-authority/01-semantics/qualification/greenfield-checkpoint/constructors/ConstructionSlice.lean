import Init
namespace UIF.ConstructionSlice
/-- Exact decoded quantities/payloads at opaque domain revisions.
    Decoding and independent parameter declarations are premises. -/
structure Val where
  domain : Nat
  payload : Nat
  deriving DecidableEq, Repr
structure Signature where
  predicatePin : Nat
  argumentDomains : List Nat
  qualifierDomains : List (Nat × Nat)
  deriving Repr
structure PropositionKey where
  predicatePin : Nat
  arguments : List Val
  qualifiers : List (Nat × Val)
  deriving DecidableEq, Repr
def makeProposition (sig : Signature) (args : List Val) (qs : List (Nat × Val)) :
    Option PropositionKey :=
  if args.map Val.domain = sig.argumentDomains ∧
     qs.map (fun pair => (pair.1,pair.2.domain)) = sig.qualifierDomains ∧
     (qs.map Prod.fst).Nodup then
    some ⟨sig.predicatePin, args, qs⟩
  else none

theorem constructionExact (sig : Signature) (args : List Val) (qs : List (Nat × Val))
    (key : PropositionKey) :
    makeProposition sig args qs = some key ↔
      (args.map Val.domain = sig.argumentDomains ∧
       qs.map (fun pair => (pair.1,pair.2.domain)) = sig.qualifierDomains ∧
       (qs.map Prod.fst).Nodup) ∧
       (⟨sig.predicatePin, args, qs⟩ : PropositionKey) = key := by
  unfold makeProposition
  split <;> simp_all

inductive Shape where | scalar | list | set | bag
  deriving DecidableEq, Repr
structure FeatureDecl where
  exactFeature : Nat
  occurrenceDomain : Nat
  rootShape : Shape
  deriving Repr
structure Slot where
  exactFeature : Nat
  populationClosed : Bool
  boundsAdmit : Bool
  valueDomain : Nat
  values : List Nat
  deriving Repr
inductive Observation where
  | known (domain : Nat) (shape : Shape) (payloads : List Nat) | unknown | invalid
  deriving DecidableEq, Repr
def feature (decl : FeatureDecl) (slot : Slot) : Observation :=
  if slot.exactFeature ≠ decl.exactFeature ∨ slot.valueDomain ≠ decl.occurrenceDomain then .invalid
  else if !slot.populationClosed then .unknown
  else if !slot.boundsAdmit then .invalid
  else match decl.rootShape, slot.values with
  | .scalar, [a] => .known decl.occurrenceDomain .scalar [a]
  | .scalar, _ => .invalid
  | s, xs => .known decl.occurrenceDomain s xs

theorem listNeverCollapses (d : FeatureDecl) (s : Slot) (shape : d.rootShape = .list)
    (key : s.exactFeature = d.exactFeature) (domain : s.valueDomain = d.occurrenceDomain)
    (closed : s.populationClosed = true) (bounds : s.boundsAdmit = true) :
    feature d s = .known d.occurrenceDomain .list s.values := by
  simp [feature, key, domain, closed, bounds, shape]

theorem incompletePopulationUnknown (d : FeatureDecl) (s : Slot)
    (key : s.exactFeature = d.exactFeature) (domain : s.valueDomain = d.occurrenceDomain)
    (closed : s.populationClosed = false) :
    feature d s = .unknown := by simp [feature, key, domain, closed]

def sig : Signature := ⟨9,[1,2],[(5,1)]⟩
def args : List Val := [⟨1, 10⟩,⟨2, 20⟩]
def qualifiers : List (Nat × Val) := [(5,⟨1,40⟩)]
example : makeProposition sig args qualifiers = some ⟨9,args,qualifiers⟩ := by decide
example : makeProposition sig args.reverse qualifiers = none := by decide
example : makeProposition sig args [(6,⟨1,40⟩)] = none := by decide
example : feature ⟨1, 2, .list⟩ ⟨1,true,true,2,[3]⟩ = .known 2 .list [3] := by decide
example : feature ⟨1, 2, .bag⟩ ⟨1,true,true,2,[3,3]⟩ = .known 2 .bag [3,3] := by decide
example : feature ⟨1, 2, .list⟩ ⟨1,false,true,2,[]⟩ = .unknown := by decide
example : feature ⟨1, 2, .list⟩ ⟨1,true,false,2,[3,4]⟩ = .invalid := by decide

#print axioms constructionExact
#print axioms listNeverCollapses
#print axioms incompletePopulationUnknown
end UIF.ConstructionSlice
