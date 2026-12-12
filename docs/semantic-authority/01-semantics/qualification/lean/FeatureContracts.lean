import Std

/- C03/C05/C28/C32/C41. Independently selected exact root and inherited
   declarations, explicit applicability, arbitrary finite occurrence population.
   Values use a caller's established semantic equality and domain predicate.
   Actual catalogue type ancestry and applicability expression translation
   remain separate correspondence obligations. -/
namespace UIF.FeatureContracts

inductive Rep where
  | scalar | list | set | bag
  deriving DecidableEq

inductive Applicability where
  | yes | no | unresolved
  deriving DecidableEq

inductive Population (V : Type) where
  | known (items : List V)
  | unresolved

inductive Access (V : Type) where
  | absent | unknown | invalid
  | scalar (value : V)
  | collection (representation : Rep) (items : List V)

def access {V : Type} (rep : Rep) : Population V → Access V
  | .unresolved => .unknown
  | .known items =>
    match rep with
    | .scalar =>
      match items with
      | [] => .absent
      | [v] => .scalar v
      | _ :: _ :: _ => .invalid
    | .list => .collection .list items
    | .set => .collection .set items
    | .bag => .collection .bag items

theorem scalarZeroAbsent {V : Type} :
    access .scalar (Population.known ([] : List V)) = .absent := rfl

theorem scalarOnePreserved {V : Type} (v : V) :
    access .scalar (.known [v]) = .scalar v := rfl

theorem scalarMultipleInvalid {V : Type} (a b : V) (xs : List V) :
    access .scalar (.known (a::b::xs)) = .invalid := rfl

theorem narrowedListRemainsList {V : Type} (v : V) :
    access .list (.known [v]) = .collection .list [v] := rfl

theorem knownEmptyCollection {V : Type} (rep : Rep) (h : rep ≠ .scalar) :
    access rep (Population.known ([] : List V)) = .collection rep [] := by
  cases rep <;> simp [access] at h ⊢

theorem unresolvedNeverKnown {V : Type} (r : Rep) :
    access r (Population.unresolved : Population V) = .unknown := rfl

theorem zeroVersusOneEmptyNested {V : Type} :
    access .list (Population.known ([] : List (List V))) ≠
      access .list (Population.known ([[]] : List (List V))) := by
  intro h
  cases h

structure Declaration (V : Type) where
  edition : Nat
  root : Nat
  representation : Rep
  applicable : Applicability
  minimum : Nat
  maximum : Option Nat
  domain : V → Prop
  distinct : Bool

def upperOK (maximum : Option Nat) (count : Nat) : Prop :=
  match maximum with
  | none => True
  | some n => count ≤ n

def distinctOK {V : Type} (equal : V → V → Prop) (known : V → Prop)
    (items : List V) : Prop :=
  (∀ v, v ∈ items → known v) ∧
  items.Pairwise (fun a b => ¬ equal a b)

def declarationOK {V : Type} (root : Nat) (rep : Rep)
    (equal : V → V → Prop) (known : V → Prop) (items : List V)
    (d : Declaration V) : Prop :=
  d.root = root ∧ d.representation = rep ∧
  match d.applicable with
  | .unresolved => False
  | .no => True
  | .yes => d.minimum ≤ items.length ∧ upperOK d.maximum items.length ∧
      (∀ v, v ∈ items → d.domain v) ∧
      (d.distinct = true → distinctOK equal known items)

def populationOK {V : Type} (root : Nat) (rep : Rep)
    (equal : V → V → Prop) (known : V → Prop)
    (declarations : List (Declaration V)) (population : Population V) : Prop :=
  match population with
  | .unresolved => False
  | .known items =>
    declarations ≠ [] ∧
    (rep = .scalar → items.length ≤ 1) ∧
    (rep = .set → distinctOK equal known items) ∧
    ∀ d, d ∈ declarations → declarationOK root rep equal known items d

theorem everyInheritedContract {V : Type} (root : Nat) (rep : Rep)
    (eqv : V → V → Prop) (known : V → Prop)
    (ds : List (Declaration V)) (items : List V)
    (h : populationOK root rep eqv known ds (.known items)) (d : Declaration V)
    (hd : d ∈ ds) (app : d.applicable = .yes) :
    d.minimum ≤ items.length ∧ upperOK d.maximum items.length ∧
    (∀ v, v ∈ items → d.domain v) ∧
    (d.distinct = true → distinctOK eqv known items) := by
  have hh := h.2.2.2 d hd
  have hv := hh.2.2
  rw [app] at hv
  exact hv

theorem unresolvedApplicabilityBlocks {V : Type} (root : Nat) (rep : Rep)
    (eqv : V → V → Prop) (known : V → Prop)
    (ds : List (Declaration V)) (items : List V) (d : Declaration V)
    (hd : d ∈ ds) (app : d.applicable = .unresolved) :
    ¬ populationOK root rep eqv known ds (.known items) := by
  intro h
  have hv := (h.2.2.2 d hd).2.2
  rw [app] at hv
  exact hv

theorem incompletePopulationBlocks {V : Type} (root : Nat) (rep : Rep)
    (eqv : V → V → Prop) (known : V → Prop) (ds : List (Declaration V)) :
    ¬ populationOK root rep eqv known ds .unresolved := fun h => h

theorem conflictingBoundsInfeasible {V : Type} (root : Nat) (rep : Rep)
    (eqv : V → V → Prop) (known : V → Prop)
    (ds : List (Declaration V)) (items : List V) (a b : Declaration V)
    (ha : a ∈ ds) (hb : b ∈ ds)
    (aa : a.applicable = .yes) (ab : b.applicable = .yes)
    (hi : Nat) (hm : b.maximum = some hi) (gap : hi < a.minimum) :
    ¬ populationOK root rep eqv known ds (.known items) := by
  intro h
  have lo := (everyInheritedContract root rep eqv known ds items h a ha aa).1
  have up := (everyInheritedContract root rep eqv known ds items h b hb ab).2.1
  rw [hm] at up
  change items.length ≤ hi at up
  omega

theorem addingRefinementCannotWeaken {V : Type} (root : Nat) (rep : Rep)
    (eqv : V → V → Prop) (known : V → Prop)
    (ds : List (Declaration V)) (items : List V) (d : Declaration V)
    (nonempty : ds ≠ [])
    (h : populationOK root rep eqv known (d::ds) (.known items)) :
    populationOK root rep eqv known ds (.known items) := by
  refine ⟨nonempty,h.2.1,h.2.2.1,?_⟩
  intro x hx
  exact h.2.2.2 x (List.mem_cons_of_mem d hx)

theorem representationCannotChange {V : Type} (root : Nat) (rep : Rep)
    (eqv : V → V → Prop) (known : V → Prop)
    (ds : List (Declaration V)) (items : List V) (d : Declaration V)
    (h : populationOK root rep eqv known ds (.known items)) (hd : d ∈ ds) :
    d.root = root ∧ d.representation = rep :=
  ⟨(h.2.2.2 d hd).1,(h.2.2.2 d hd).2.1⟩

theorem unknownDistinctnessRejected {V : Type} (eqv : V → V → Prop)
    (known : V → Prop) (items : List V) (v : V) (hv : v ∈ items) (unknown : ¬ known v) :
    ¬ distinctOK eqv known items := fun h => unknown (h.1 v hv)

theorem scalarBoundEnforced {V : Type} (root : Nat)
    (eqv : V → V → Prop) (known : V → Prop)
    (ds : List (Declaration V)) (items : List V)
    (h : populationOK root .scalar eqv known ds (.known items)) :
    items.length ≤ 1 := h.2.1 rfl

-- Nonempty witness: an inherited list with upper bound narrowed from 3 to 1.
def rootDecl : Declaration Nat :=
  ⟨1,1,.list,.yes,0,some 3,fun x => x ≤ 10,false⟩
def childDecl : Declaration Nat :=
  ⟨2,1,.list,.yes,1,some 1,fun x => x ≤ 5,false⟩

theorem inheritedListWitness :
    populationOK 1 .list Eq (fun _ => True) [rootDecl,childDecl] (.known [3]) := by
  refine ⟨by decide,by decide,?_,?_⟩
  · intro impossible
    cases impossible
  intro d hd
  have casesD : d = rootDecl ∨ d = childDecl := by simpa using hd
  rcases casesD with h | h
  · subst d
    simp [declarationOK,rootDecl,upperOK]
  · subst d
    simp [declarationOK,childDecl,upperOK]

#print axioms scalarZeroAbsent
#print axioms scalarOnePreserved
#print axioms scalarMultipleInvalid
#print axioms narrowedListRemainsList
#print axioms knownEmptyCollection
#print axioms unresolvedNeverKnown
#print axioms zeroVersusOneEmptyNested
#print axioms everyInheritedContract
#print axioms unresolvedApplicabilityBlocks
#print axioms incompletePopulationBlocks
#print axioms conflictingBoundsInfeasible
#print axioms addingRefinementCannotWeaken
#print axioms representationCannotChange
#print axioms unknownDistinctnessRejected
#print axioms scalarBoundEnforced
#print axioms inheritedListWitness
end UIF.FeatureContracts
