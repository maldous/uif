import Std

/- Greenfield phase-zero arithmetic/comparison proof slice for
   RC4.2-proposed Git blob 5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0.
   Pure exact arithmetic, strict status, an explicit decimal grid, affine quantity
   typing and dimension algebra. This is not the Python JSON parser's proof or
   a theorem from these lemmas alone about authenticated catalogue records. -/
set_option warningAsError true
namespace UIF.GreenArithmetic

inductive Value (α : Type) where
  | known : α → Value α
  | unknown | absent | notApplicable | withheld | invalid
  deriving DecidableEq

def strictBinary {α β γ : Type} (f : α → β → Value γ) :
    Value α → Value β → Value γ
  | .invalid, _ | _, .invalid => .invalid
  | .withheld, _ | _, .withheld => .withheld
  | .known x, .known y => f x y
  | _, _ => .unknown

theorem strictKnownRequiresOperands {α β γ : Type} (f : α → β → Value γ)
    (a : Value α) (b : Value β) (v : γ) :
    strictBinary f a b = .known v ↔
       ∃ x y, a = .known x ∧ b = .known y ∧ f x y = .known v := by
  cases a <;> cases b <;> simp [strictBinary]

theorem invalidDominatesLeft {α β γ : Type} (f : α → β → Value γ)
    (b : Value β) : strictBinary f .invalid b = .invalid := by cases b <;> rfl

theorem invalidDominatesRight {α β γ : Type} (f : α → β → Value γ)
    (a : Value α) : strictBinary f a .invalid = .invalid := by cases a <;> rfl

theorem withheldDominatesUnresolved {α β γ : Type} (f : α → β → Value γ)
    (b : Value β) (h : b ≠ .invalid) : strictBinary f .withheld b = .withheld := by
  cases b <;> simp_all [strictBinary]

inductive Comparison where
  | eq | neq | lt | le | gt | ge
  deriving DecidableEq

def cmp (o : Comparison) (a b : Rat) : Bool :=
  match o with
  | .eq => decide (a = b)
  | .neq => !(decide (a = b))
  | .lt => decide (a < b)
  | .le => decide (a ≤ b)
  | .gt => decide (b < a)
  | .ge => decide (b ≤ a)

theorem neqExactComplement (a b : Rat) : cmp .neq a b = !(cmp .eq a b) := rfl
theorem gtReverseLt (a b : Rat) : cmp .gt a b = cmp .lt b a := rfl
theorem geReverseLe (a b : Rat) : cmp .ge a b = cmp .le b a := rfl
theorem leIsExactLtOrEq (a b : Rat) :
    cmp .le a b = true ↔ cmp .lt a b = true ∨ cmp .eq a b = true := by
  simpa [cmp] using (Rat.le_iff_lt_or_eq (a:=a) (b:=b))

def typedCompare (op : Comparison) := strictBinary (fun a b => .known (cmp op a b))
theorem nonknownNotNegatedIntoTrue (r : Rat) :
    typedCompare .neq (.unknown : Value Rat) (.known r) = .unknown := rfl

inductive Arith where
  | add | sub | mul | div
  deriving DecidableEq

def exact (o : Arith) (a b : Rat) : Option Rat :=
  match o with
  | .add => some (a+b)
  | .sub => some (a-b)
  | .mul => some (a*b)
  | .div => if b = 0 then none else some (a/b)

theorem exactZeroDivisorRejected (a : Rat) : exact .div a 0 = none := by
  simp [exact]

theorem exactDivisionCharacterized (a b q : Rat) :
    exact .div a b = some q ↔ b ≠ 0 ∧ q*b=a := by
  by_cases hb : b=0
  · simp [exact,hb]
  · have he : exact .div a b = some (a/b) := by simp [exact,hb]
    rw [he, Option.some.injEq]
    constructor
    · intro h
      exact ⟨hb,by rw [← h,Rat.div_mul_cancel hb]⟩
    · intro h
      rw [← h.2,Rat.mul_div_cancel hb]

inductive RoundMode where
  | exact | towardZero | floor | ceiling | halfEven
  deriving DecidableEq

def roundTick (m : RoundMode) (q : Rat) : Option Int :=
  match m with
  | .exact => if (q.floor : Rat)=q then some q.floor else none
  | .towardZero => if q < 0 then some q.ceil else some q.floor
  | .floor => some q.floor
  | .ceiling => some q.ceil
  | .halfEven =>
    let f := q.floor
    let remainder := q - (f : Rat)
    if remainder < 1/2 then some f
    else if 1/2 < remainder then some (f+1)
    else if f % 2=0 then some f else some (f+1)

theorem everyRoundingModePreservesExactTick (m : RoundMode) (n : Int) :
    roundTick m (n : Rat) = some n := by
  have ht : (0 : Rat) < 2 := by decide
  have hz : (0 : Rat) < 1/2 := (Rat.lt_div_iff ht).mpr (by rw [Rat.zero_mul]; decide)
  cases m <;> simp [roundTick,Rat.floor_intCast,Rat.ceil_intCast,Rat.sub_self,hz]

theorem exactTickReflectsRepresentation (x : Rat) (n : Int) :
    roundTick .exact x = some n ↔ x=(n : Rat) := by
  constructor
  · intro h
    change (if (x.floor : Rat)=x then some x.floor else none) = some n at h
    by_cases hx : (x.floor : Rat)=x
    · have ht : x.floor=n := by simpa [hx] using h
      rw [← ht]
      exact hx.symm
    · simp [hx] at h
  · intro h
    rw [h,everyRoundingModePreservesExactTick]

def boundedGrid (m : RoundMode) (scale lo hi x : Rat) : Option Rat :=
  if 0 < scale then
    match roundTick m (x*scale) with
    | none => none
    | some n =>
      let y := (n : Rat)/scale
      if lo ≤ y ∧ y ≤ hi then some y else none
  else none

theorem exactGridPointPreservedUnderAllModes
    (m : RoundMode) (scale lo hi x : Rat) (n : Int)
    (positive : 0 < scale) (grid : x*scale=(n:Rat)) (lower : lo ≤ x) (upper : x ≤ hi) :
    boundedGrid m scale lo hi x = some x := by
  have ns : scale ≠ 0 := Ne.symm (Rat.ne_of_lt positive)
  have hy : (n : Rat)/scale=x := by rw [←grid,Rat.mul_div_cancel ns]
  simp [boundedGrid,positive,grid,everyRoundingModePreservesExactTick,hy,lower,upper]

theorem gridKnownMustRespectDeclaredBound
    (m : RoundMode) (scale lo hi x y : Rat)
    (h : boundedGrid m scale lo hi x = some y) : lo ≤ y ∧ y ≤ hi := by
  by_cases hp : 0 < scale
  · cases hh : roundTick m (x*scale) with
    | none => simp [boundedGrid,hp,hh] at h
    | some n =>
      by_cases hb : lo ≤ (n:Rat)/scale ∧ (n:Rat)/scale ≤ hi
      · have hy : (n:Rat)/scale=y := by simpa [boundedGrid,hp,hh,hb] using h
        simpa [hy] using hb
      · simp [boundedGrid,hp,hh,hb] at h
  · simp [boundedGrid,hp] at h

inductive QuantityKind where
  | absolute | difference
  deriving DecidableEq

def qResultKind (op : Arith) (a b : QuantityKind) : Option QuantityKind :=
  match op, a, b with
  | .add, .absolute, .absolute => none
  | .add, .absolute, .difference | .add, .difference, .absolute => some .absolute
  | .sub, .absolute, .difference => some .absolute
  | .sub, .absolute, .absolute => some .difference
  | .sub, .difference, .absolute => none
  | _, .difference, .difference => some .difference
  | _, _, _ => none

theorem affineOriginNeverMultiplied (a b : QuantityKind) :
    qResultKind .mul a b = some .difference ↔ a=.difference ∧ b=.difference := by
  cases a <;> cases b <;> decide

theorem affineOriginNeverDivided (a b : QuantityKind) :
    qResultKind .div a b = some .difference ↔ a=.difference ∧ b=.difference := by
  cases a <;> cases b <;> decide

theorem pointDifferenceTags :
    qResultKind .sub .absolute .absolute = some .difference ∧
    qResultKind .add .absolute .difference = some .absolute ∧
    qResultKind .add .absolute .absolute = none := by decide

def point (scale offset x : Rat) : Rat := x*scale+offset
def difference (scale x : Rat) : Rat := x*scale
def fromPoint (scale offset x : Rat) : Rat := (x-offset)/scale
def fromDifference (scale x : Rat) : Rat := x/scale

theorem pointRoundTrip (s o x : Rat) (h : s ≠ 0) :
    fromPoint s o (point s o x)=x := by
  rw [fromPoint,point,Rat.add_sub_cancel,Rat.mul_div_cancel h]

theorem differenceRoundTrip (s x : Rat) (h : s ≠ 0) :
    fromDifference s (difference s x)=x := by
  rw [fromDifference,difference,Rat.mul_div_cancel h]

theorem coordinateRoundTrip (s o x : Rat) (h : s ≠ 0) :
    point s o (fromPoint s o x)=x := by
  rw [fromPoint,point,Rat.div_mul_cancel h,Rat.sub_add_cancel]

theorem offsetCancelsForPointDifference (s o x y : Rat) :
    point s o x - point s o y = difference s (x-y) := by
  unfold point difference
  rw [Rat.sub_eq_add_neg (x*s+o) (y*s+o), Rat.neg_add,
      Rat.add_assoc (x*s) o (-(y*s)+(-o)), Rat.add_left_comm o (-(y*s)) (-o),
      Rat.add_neg_cancel, Rat.add_zero,
      Rat.sub_eq_add_neg x y,Rat.add_mul,Rat.neg_mul]

theorem positiveScalePreservesPointOrder (s o x y : Rat) (hs : 0 < s)
    (h : x < y) : point s o x < point s o y := by
  exact Rat.add_lt_add_right.mpr (Rat.mul_lt_mul_of_pos_right h hs)

abbrev Dimensions (Base : Type) := Base → Int
def dimsMul {Base : Type} (a b : Dimensions Base) : Dimensions Base := fun d => a d+b d
def dimsDiv {Base : Type} (a b : Dimensions Base) : Dimensions Base := fun d => a d-b d

theorem dimensionProductQuotientCancel {Base : Type} (a b : Dimensions Base) :
    dimsDiv (dimsMul a b) b=a := by
  funext d
  simp [dimsDiv,dimsMul]

theorem dimensionQuotientSelf {Base : Type} (a : Dimensions Base) :
    dimsDiv a a=fun _ => 0 := by
  funext d
  simp [dimsDiv]

theorem dimensionProductAssociative {Base : Type} (a b c : Dimensions Base) :
    dimsMul (dimsMul a b) c=dimsMul a (dimsMul b c) := by
  funext d
  simp [dimsMul,Int.add_assoc]

#print axioms strictKnownRequiresOperands
#print axioms invalidDominatesLeft
#print axioms invalidDominatesRight
#print axioms withheldDominatesUnresolved
#print axioms neqExactComplement
#print axioms gtReverseLt
#print axioms geReverseLe
#print axioms leIsExactLtOrEq
#print axioms nonknownNotNegatedIntoTrue
#print axioms exactZeroDivisorRejected
#print axioms exactDivisionCharacterized
#print axioms everyRoundingModePreservesExactTick
#print axioms exactTickReflectsRepresentation
#print axioms exactGridPointPreservedUnderAllModes
#print axioms gridKnownMustRespectDeclaredBound
#print axioms affineOriginNeverMultiplied
#print axioms affineOriginNeverDivided
#print axioms pointDifferenceTags
#print axioms pointRoundTrip
#print axioms differenceRoundTrip
#print axioms coordinateRoundTrip
#print axioms offsetCancelsForPointDifference
#print axioms positiveScalePreservesPointOrder
#print axioms dimensionProductQuotientCancel
#print axioms dimensionQuotientSelf
#print axioms dimensionProductAssociative
end UIF.GreenArithmetic

