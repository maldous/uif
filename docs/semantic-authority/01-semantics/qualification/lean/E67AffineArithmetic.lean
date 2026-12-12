import E67ExactArithmetic

/- Scoped C35/C43 affine interpretation on exact rationals. Dimension
   identity and canonical basis must be established independently.
   The affine profile excludes absolute + absolute and difference -
   absolute. Linear absolute profiles, finite decimal rounding and
   catalogue unit/quantity decoding are not established here. -/
namespace UIF.E67AffineArithmetic
open UIF.E67ExactArithmetic (Dim Kind)

structure UnitSpec where
  dimension : Dim
  basis : Nat
  scale : Rat
  offset : Rat

structure Quantity where
  amount : Rat
  unitSpec : UnitSpec
  kind : Kind

def canonicalMagnitude (q : Quantity) : Rat :=
  match q.kind with
  | .absolute => q.unitSpec.scale * q.amount + q.unitSpec.offset
  | .difference => q.unitSpec.scale * q.amount

def compatible (a b : UnitSpec) : Prop :=
  a.dimension = b.dimension ∧ a.basis = b.basis ∧
  0 < a.scale ∧ 0 < b.scale

-- Conversion is specified by exact equality of canonical magnitude,
-- not host arithmetic, rounding or a candidate-supplied pass flag.
def conversion (a b : Quantity) : Prop :=
  compatible a.unitSpec b.unitSpec ∧ a.kind = b.kind ∧
  canonicalMagnitude a = canonicalMagnitude b

theorem differenceIgnoresOffset (a : Rat) (u : UnitSpec) (o : Rat) :
    canonicalMagnitude ⟨a,{u with offset := o},.difference⟩ =
    canonicalMagnitude ⟨a,u,.difference⟩ := rfl

theorem absoluteUsesOffset (a : Rat) (u : UnitSpec) :
    canonicalMagnitude ⟨a,u,.absolute⟩ = u.scale*a+u.offset := rfl

theorem conversionReflexive (q : Quantity) (h : 0 < q.unitSpec.scale) :
    conversion q q := ⟨⟨rfl,rfl,h,h⟩,rfl,rfl⟩

theorem conversionSymmetric (a b : Quantity) (h : conversion a b) :
    conversion b a :=
  ⟨⟨h.1.1.symm,h.1.2.1.symm,h.1.2.2.2,h.1.2.2.1⟩,h.2.1.symm,h.2.2.symm⟩

theorem conversionTransitive (a b c : Quantity)
    (h : conversion a b) (h' : conversion b c) : conversion a c :=
  ⟨⟨h.1.1.trans h'.1.1,h.1.2.1.trans h'.1.2.1,h.1.2.2.1,h'.1.2.2.2⟩,
    h.2.1.trans h'.2.1,h.2.2.trans h'.2.2⟩

theorem wrongBasisRejected (a b : Quantity) (h : a.unitSpec.basis ≠ b.unitSpec.basis) :
    ¬ conversion a b := fun hc => h hc.1.2.1

theorem wrongDimensionRejected (a b : Quantity) (h : a.unitSpec.dimension ≠ b.unitSpec.dimension) :
    ¬ conversion a b := fun hc => h hc.1.1

theorem differentKindRejected (a b : Quantity) (h : a.kind ≠ b.kind) :
    ¬ conversion a b := fun hc => h hc.2.1

def addKind : Kind → Kind → Option Kind
  | .absolute,.absolute => none
  | .difference,.difference => some .difference
  | _,_ => some .absolute

def subKind : Kind → Kind → Option Kind
  | .absolute,.absolute => some .difference
  | .absolute,.difference => some .absolute
  | .difference,.difference => some .difference
  | .difference,.absolute => none

def affineResult (subtract : Bool) (a b result : Quantity) : Prop :=
  compatible a.unitSpec b.unitSpec ∧ compatible a.unitSpec result.unitSpec ∧
    (if subtract then subKind a.kind b.kind else addKind a.kind b.kind) = some result.kind ∧
    canonicalMagnitude result =
      (if subtract then canonicalMagnitude a - canonicalMagnitude b
       else canonicalMagnitude a + canonicalMagnitude b)

theorem absoluteSumRejected (a b r : Quantity)
    (ha : a.kind = .absolute) (hb : b.kind = .absolute) :
    ¬ affineResult false a b r := by
  intro h
  have hk := h.2.2.1
  simp [ha,hb,addKind] at hk

theorem absoluteSubtractionDifference (a b r : Quantity)
    (ha : a.kind = .absolute) (hb : b.kind = .absolute)
    (h : affineResult true a b r) : r.kind = .difference := by
  have hk := h.2.2.1
  simp [ha,hb,subKind] at hk
  exact hk.symm

theorem absolutePlusDifferenceAbsolute (a b r : Quantity)
    (ha : a.kind = .absolute) (hb : b.kind = .difference)
    (h : affineResult false a b r) : r.kind = .absolute := by
  have hk := h.2.2.1
  simp [ha,hb,addKind] at hk
  exact hk.symm

theorem differenceMinusAbsoluteRejected (a b r : Quantity)
    (ha : a.kind = .difference) (hb : b.kind = .absolute) :
    ¬ affineResult true a b r := by
  intro h
  have hk := h.2.2.1
  simp [ha,hb,subKind] at hk

theorem resultMagnitudeExact (subtract : Bool) (a b r : Quantity)
    (h : affineResult subtract a b r) :
    canonicalMagnitude r =
      (if subtract then canonicalMagnitude a-canonicalMagnitude b
       else canonicalMagnitude a+canonicalMagnitude b) := h.2.2.2

-- Concrete offset witness using independently fixed dimension and basis.
def sampleUnit : UnitSpec := ⟨fun _ => 0, 1, 2, 3⟩
def canonicalUnit : UnitSpec := ⟨fun _ => 0, 1, 1, 0⟩

-- Kernel-checkable witnesses without native computation axioms.
-- The nontrivial 4 -> 11 and 4 -> 8 numerical conversions are separately
-- checked by Z3; their Lean arithmetic normalization remains outstanding.
theorem absoluteConversionWitness :
    conversion ⟨4,sampleUnit,.absolute⟩ ⟨4,sampleUnit,.absolute⟩ :=
  conversionReflexive _ (by decide)

theorem differenceConversionWitness :
    conversion ⟨4,sampleUnit,.difference⟩
      ⟨4,{sampleUnit with offset := 0},.difference⟩ := by
  exact ⟨⟨rfl,rfl,by decide,by decide⟩,rfl,rfl⟩

#print axioms differenceIgnoresOffset
#print axioms absoluteUsesOffset
#print axioms conversionReflexive
#print axioms conversionSymmetric
#print axioms conversionTransitive
#print axioms wrongBasisRejected
#print axioms wrongDimensionRejected
#print axioms differentKindRejected
#print axioms absoluteSumRejected
#print axioms absoluteSubtractionDifference
#print axioms absolutePlusDifferenceAbsolute
#print axioms differenceMinusAbsoluteRejected
#print axioms resultMagnitudeExact
#print axioms absoluteConversionWitness
#print axioms differenceConversionWitness
end UIF.E67AffineArithmetic
