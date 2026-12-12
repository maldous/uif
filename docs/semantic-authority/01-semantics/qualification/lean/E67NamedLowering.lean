import E67NamedParameters

/- Scoped C31 name-to-position correspondence for the existing typed scalar
   grammar. Each scalar environment carries a name and a typed value.
   Exact domain qualification is a separate premise of the source
   environment. No claim about external catalogue decoding or execution. -/
namespace UIF.E67NamedLowering
open UIF.E67TypedScalar
open UIF.E67ScalarClosure (Shape wellScoped frameExact checkedEval)
open UIF.E67NamedParameters (Binding Payload)

abbrev Entries (α : Type) := List (Nat × Value α)

-- A missing name maps to the out-of-range position, never another value.
def position {α : Type} (name : Nat) : Entries α → Nat
  | [] => 0
  | (n,_) :: rest => if n = name then 0 else position name rest + 1

def namedLookup {α : Type} (name : Nat) : Entries α → Value α
  | [] => .invalid
  | (n,v) :: rest => if n = name then v else namedLookup name rest

def values {α : Type} (xs : Entries α) : List (Value α) :=
  xs.map Prod.snd

theorem lookupCorrespondence {α : Type} (name : Nat) (xs : Entries α) :
    lookup (values xs) (position name xs) = namedLookup name xs := by
  induction xs with
  | nil => rfl
  | cons a rest ih =>
    rcases a with ⟨n,v⟩
    by_cases h : n = name
    · simp [position,namedLookup,values,lookup,h]
    · simp [position,namedLookup,values,lookup,h] at *
      exact ih

theorem positionBound {α : Type} (name : Nat) (xs : Entries α) :
    position name xs < xs.length ↔ name ∈ xs.map Prod.fst := by
  induction xs with
  | nil => simp [position]
  | cons a rest ih =>
    rcases a with ⟨n,v⟩
    by_cases h : n = name
    · simp [position,h]
    · have hn : name ≠ n := Ne.symm h
      simp [position,h,hn,ih]

theorem positionWithinOrEnd {α : Type} (name : Nat) (xs : Entries α) :
    position name xs ≤ xs.length := by
  induction xs with
  | nil => exact Nat.zero_le _
  | cons a rest ih =>
    rcases a with ⟨n,v⟩
    by_cases h : n = name
    · simp [position,h]
    · simpa [position,h] using Nat.succ_le_succ ih

theorem absentInvalid {α : Type} (name : Nat) (xs : Entries α)
    (h : name ∉ xs.map Prod.fst) : namedLookup name xs = .invalid := by
  have hn : ¬ position name xs < xs.length :=
    fun hp => h ((positionBound name xs).mp hp)
  rw [← lookupCorrespondence]
  apply missingBinding
  simpa [values] using Nat.le_of_not_gt hn

theorem uniqueLookup {α : Type} (xs : Entries α)
    (hu : (xs.map Prod.fst).Nodup) (name : Nat) (v : Value α)
    (hm : (name,v) ∈ xs) : namedLookup name xs = v := by
  induction xs with
  | nil => simp at hm
  | cons a rest ih =>
    rcases a with ⟨n,w⟩
    have hn : n ∉ rest.map Prod.fst := (List.nodup_cons.mp hu).1
    have ht : (rest.map Prod.fst).Nodup := (List.nodup_cons.mp hu).2
    rcases List.mem_cons.mp hm with he | hr
    · cases he
      simp [namedLookup]
    · have hne : n ≠ name := by
        intro he
        apply hn
        rw [he]
        exact List.mem_map.mpr ⟨(name,v),hr,rfl⟩
      simp [namedLookup,hne,ih ht hr]

structure NamedFrame where
  bools : Entries Bool
  ints : Entries Int

def frameOf (f : NamedFrame) : Frame := ⟨values f.bools,values f.ints⟩
def shapeOf (f : NamedFrame) : Shape := ⟨f.bools.length,f.ints.length⟩

def lower (f : NamedFrame) {α : Type} : Expr α → Expr α
  | .boolLit v => .boolLit v
  | .intLit v => .intLit v
  | .boolVar n => .boolVar (position n f.bools)
  | .intVar n => .intVar (position n f.ints)
  | .boolNot x => .boolNot (lower f x)
  | .boolAnd a b => .boolAnd (lower f a) (lower f b)
  | .boolOr a b => .boolOr (lower f a) (lower f b)
  | .intEq a b => .intEq (lower f a) (lower f b)
  | .intLt a b => .intLt (lower f a) (lower f b)
  | .intAdd a b => .intAdd (lower f a) (lower f b)
  | .intSub a b => .intSub (lower f a) (lower f b)
  | .ite c a b => .ite (lower f c) (lower f a) (lower f b)

def namedEval (f : NamedFrame) {α : Type} : Expr α → Value α
  | .boolLit v => v
  | .intLit v => v
  | .boolVar n => namedLookup n f.bools
  | .intVar n => namedLookup n f.ints
  | .boolNot x => strictOne Bool.not (namedEval f x)
  | .boolAnd a b => strictTwo (· && ·) (namedEval f a) (namedEval f b)
  | .boolOr a b => strictTwo (· || ·) (namedEval f a) (namedEval f b)
  | .intEq a b => strictTwo (fun x y => decide (x = y)) (namedEval f a) (namedEval f b)
  | .intLt a b => strictTwo (fun x y => decide (x < y)) (namedEval f a) (namedEval f b)
  | .intAdd a b => strictTwo (· + ·) (namedEval f a) (namedEval f b)
  | .intSub a b => strictTwo (· - ·) (namedEval f a) (namedEval f b)
  | .ite c a b => select (namedEval f c) (fun _ => namedEval f a) (fun _ => namedEval f b)

def namedScoped (f : NamedFrame) {α : Type} : Expr α → Bool
  | .boolLit _ => true
  | .intLit _ => true
  | .boolVar n => decide (n ∈ f.bools.map Prod.fst)
  | .intVar n => decide (n ∈ f.ints.map Prod.fst)
  | .boolNot a => namedScoped f a
  | .boolAnd a b => namedScoped f a && namedScoped f b
  | .boolOr a b => namedScoped f a && namedScoped f b
  | .intEq a b => namedScoped f a && namedScoped f b
  | .intLt a b => namedScoped f a && namedScoped f b
  | .intAdd a b => namedScoped f a && namedScoped f b
  | .intSub a b => namedScoped f a && namedScoped f b
  | .ite c a b => namedScoped f c && namedScoped f a && namedScoped f b

theorem evaluationPreserved (f : NamedFrame) {α : Type} (e : Expr α) :
    eval (frameOf f) (lower f e) = namedEval f e := by
  induction e <;>
    simp_all only [lower,eval,namedEval,frameOf,lookupCorrespondence]

theorem scopePreserved (f : NamedFrame) {α : Type} (e : Expr α) :
    wellScoped (shapeOf f) (lower f e) = namedScoped f e := by
  induction e <;>
    simp_all only [lower,wellScoped,namedScoped,shapeOf,positionBound]

theorem exactFrame (f : NamedFrame) : frameExact (shapeOf f) (frameOf f) = true := by
  simp [frameExact,shapeOf,frameOf,values]

def checkedNamed (f : NamedFrame) {α : Type} (e : Expr α) : Value α :=
  if namedScoped f e then namedEval f e else .invalid

theorem checkedPreserved (f : NamedFrame) {α : Type} (e : Expr α) :
    checkedEval (shapeOf f) (frameOf f) (lower f e) = checkedNamed f e := by
  simp [checkedEval,checkedNamed,exactFrame,scopePreserved,evaluationPreserved]

theorem absentInUnselectedBranch :
    checkedNamed ⟨[],[]⟩
      (.ite (.boolLit (.known true)) (.intLit (.known 9)) (.intVar 4)) = .invalid := rfl

#print axioms lookupCorrespondence
#print axioms positionBound
#print axioms positionWithinOrEnd
#print axioms absentInvalid
#print axioms uniqueLookup
#print axioms evaluationPreserved
#print axioms scopePreserved
#print axioms exactFrame
#print axioms checkedPreserved
#print axioms absentInUnselectedBranch
end UIF.E67NamedLowering
