import E67TypedScalar

/- C31/C35/C43 scoped exact rational arithmetic and dimensional
   product/quotient on already canonicalised difference quantities.
   Unit conversion, finite decimal rounding, precision bounds, exact
   catalogue decoding and linear absolute quantity profiles are open.
   This is a mathematical denotation, not an operational implementation. -/
namespace UIF.E67ExactArithmetic
open UIF.E67TypedScalar (Value strictTwo)

def rationalMul (x y : Value Rat) : Value Rat := strictTwo (· * ·) x y

def rationalDiv : Value Rat → Value Rat → Value Rat
  | .invalid, _ | _, .invalid => .invalid
  | .withheld, _ | _, .withheld => .withheld
  | .known a, .known b => if b = 0 then .invalid else .known (a / b)
  | _, _ => .unknown

theorem knownMul (a b : Rat) :
    rationalMul (.known a) (.known b) = .known (a*b) := rfl

theorem knownNonzeroDiv (a b : Rat) (h : b ≠ 0) :
    rationalDiv (.known a) (.known b) = .known (a/b) := by
  simp [rationalDiv,h]

theorem zeroDivInvalid (a : Rat) :
    rationalDiv (.known a) (.known 0) = .invalid := by
  simp [rationalDiv]

theorem divKnownIff (a b : Value Rat) (v : Rat) :
    rationalDiv a b = .known v ↔
      ∃ x y, a = .known x ∧ b = .known y ∧ y ≠ 0 ∧ x / y = v := by
  cases a <;> cases b <;> simp [rationalDiv]
  split <;> simp_all

theorem invalidDominatesLeft (b : Value Rat) :
    rationalDiv .invalid b = .invalid := by cases b <;> rfl

theorem invalidDominatesRight (a : Value Rat) :
    rationalDiv a .invalid = .invalid := by cases a <;> rfl

theorem withheldUnknown :
    rationalDiv .withheld .unknown = .withheld := rfl

abbrev Dim := Nat → Int

def productDim (a b : Dim) : Dim := fun i => a i + b i
def quotientDim (a b : Dim) : Dim := fun i => a i - b i

def finiteSupport (d : Dim) (indices : List Nat) : Prop :=
  ∀ i, i ∉ indices → d i = 0

theorem productFinite (a b : Dim) (xs ys : List Nat)
    (ha : finiteSupport a xs) (hb : finiteSupport b ys) :
    finiteSupport (productDim a b) (xs ++ ys) := by
  intro i hi
  have hx : i ∉ xs := fun h => hi (List.mem_append.mpr (Or.inl h))
  have hy : i ∉ ys := fun h => hi (List.mem_append.mpr (Or.inr h))
  simp [productDim,ha i hx,hb i hy]

theorem quotientFinite (a b : Dim) (xs ys : List Nat)
    (ha : finiteSupport a xs) (hb : finiteSupport b ys) :
    finiteSupport (quotientDim a b) (xs ++ ys) := by
  intro i hi
  have hx : i ∉ xs := fun h => hi (List.mem_append.mpr (Or.inl h))
  have hy : i ∉ ys := fun h => hi (List.mem_append.mpr (Or.inr h))
  simp [quotientDim,ha i hx,hb i hy]

theorem sameDimQuotient (d : Dim) :
    quotientDim d d = (fun _ => 0) := by
  funext i
  simp [quotientDim]

inductive Kind where
  | absolute | difference
  deriving DecidableEq

structure Canonical where
  magnitude : Rat
  dimension : Dim
  kind : Kind

-- The expected result dimension and the fact of canonical basis
-- compatibility are explicit; no affine origin is multiplied.
def resultOK (divide : Bool) (a b : Canonical) (result : Dim) : Prop :=
  a.kind = .difference ∧ b.kind = .difference ∧
    result = (if divide then quotientDim a.dimension b.dimension
              else productDim a.dimension b.dimension)

noncomputable def arithmetic (divide : Bool) (basisQualified : Bool)
    (a b : Canonical) (result : Dim) : Value Rat := by
  classical
  exact if basisQualified = true ∧ resultOK divide a b result then
    if divide then rationalDiv (.known a.magnitude) (.known b.magnitude)
    else rationalMul (.known a.magnitude) (.known b.magnitude)
  else .invalid

theorem absoluteLeftRejected (divide basis : Bool) (a b : Canonical) (d : Dim)
    (h : a.kind = .absolute) : arithmetic divide basis a b d = .invalid := by
  classical
  simp [arithmetic,resultOK,h]

theorem absoluteRightRejected (divide basis : Bool) (a b : Canonical) (d : Dim)
    (h : b.kind = .absolute) : arithmetic divide basis a b d = .invalid := by
  classical
  simp [arithmetic,resultOK,h]

theorem unqualifiedBasisRejected (divide : Bool) (a b : Canonical) (d : Dim) :
    arithmetic divide false a b d = .invalid := by
  classical
  simp [arithmetic]

theorem knownRequiresResult (divide basis : Bool) (a b : Canonical)
    (d : Dim) (v : Rat) (h : arithmetic divide basis a b d = .known v) :
    basis = true ∧ resultOK divide a b d := by
  classical
  by_cases hc : basis = true ∧ resultOK divide a b d
  · exact hc
  · simp [arithmetic,hc] at h

theorem canonicalProduct (a b : Canonical)
    (ha : a.kind = .difference) (hb : b.kind = .difference) :
    arithmetic false true a b (productDim a.dimension b.dimension) =
      .known (a.magnitude*b.magnitude) := by
  classical
  simp [arithmetic,resultOK,ha,hb,knownMul]

theorem canonicalQuotient (a b : Canonical)
    (ha : a.kind = .difference) (hb : b.kind = .difference) (hz : b.magnitude ≠ 0) :
    arithmetic true true a b (quotientDim a.dimension b.dimension) =
      .known (a.magnitude/b.magnitude) := by
  classical
  simp [arithmetic,resultOK,ha,hb,knownNonzeroDiv,hz]

theorem canonicalZeroDiv (a b : Canonical) (d : Dim) (hz : b.magnitude = 0) :
    arithmetic true true a b d = .invalid := by
  classical
  by_cases h : resultOK true a b d
  · simp [arithmetic,h,hz,zeroDivInvalid]
  · simp [arithmetic,h]

#print axioms knownMul
#print axioms knownNonzeroDiv
#print axioms zeroDivInvalid
#print axioms divKnownIff
#print axioms invalidDominatesLeft
#print axioms invalidDominatesRight
#print axioms withheldUnknown
#print axioms productFinite
#print axioms quotientFinite
#print axioms sameDimQuotient
#print axioms absoluteLeftRejected
#print axioms absoluteRightRejected
#print axioms unqualifiedBasisRejected
#print axioms knownRequiresResult
#print axioms canonicalProduct
#print axioms canonicalQuotient
#print axioms canonicalZeroDiv
end UIF.E67ExactArithmetic
