import Phase0CheckedAffineSMT
import E67AffineArithmetic

/- Scoped source link: the pinned C31 known Integer fragment, and C35/C43
   exact rational affine magnitudes on symbolic Integer coordinate inputs.
   Dimensions, bases, scales, unit kinds and source domain qualification
   must already be established; no rounding, arbitrary Rat variable, or
   source catalogue instance decoder is asserted. -/
namespace UIF.Phase0CheckedAffineSources
open UIF.Phase0CheckedAffineSMT
open UIF.E67TypedScalar (Value Expr Frame eval lookup strictTwo)
open UIF.E67ExactArithmetic (Dim Kind)
open UIF.E67AffineArithmetic (UnitSpec Quantity canonicalMagnitude compatible conversion
  addKind subKind affineResult)

structure Term (n : Nat) where
  coeffs : List Int
  width : coeffs.length = n
  constant : Int

def basisVector : Nat → Nat → List Int
  | 0, _ => []
  | n+1, 0 => 1 :: List.replicate n 0
  | n+1, i+1 => 0 :: basisVector n i

theorem basisWidth (n i : Nat) : (basisVector n i).length = n := by
  induction n generalizing i with
  | zero => rfl
  | succ n ih => cases i <;> simp [basisVector,ih]

theorem basisSelect (v : Nat → Int) (n i j : Nat) (h : i < n) :
    dot v j (basisVector n i) = v (j+i) := by
  induction n generalizing i j with
  | zero => omega
  | succ n ih =>
    cases i with
    | zero =>
      have hz := dotZero v (j+1) (List.replicate n 0) (by simp)
      simp [basisVector,dot,hz]
    | succ i =>
      have ht := ih i (j+1) (by omega)
      simp [basisVector,dot,ht,Nat.add_left_comm,Nat.add_comm]

def Term.const (n : Nat) (c : Int) : Term n := ⟨List.replicate n 0,by simp,c⟩
def Term.var (i : Fin n) : Term n := ⟨basisVector n i.val,basisWidth n i.val,0⟩
def Term.scale (z : Int) (x : Term n) : Term n :=
  ⟨x.coeffs.map (fun a => z*a),by simp [x.width],z*x.constant⟩
def Term.add (x y : Term n) : Term n :=
  ⟨List.zipWith (· + ·) x.coeffs y.coeffs,by simp [List.length_zipWith,x.width,y.width],
    x.constant+y.constant⟩
def Term.sub (x y : Term n) : Term n := x.add (y.scale (-1))
def Term.den (v : Nat → Int) (a : Term n) : Int := dot v 0 a.coeffs + a.constant

theorem constDen (n : Nat) (c : Int) (v : Nat → Int) : (Term.const n c).den v = c := by
  have hz := dotZero v 0 (List.replicate n 0) (by simp)
  simp [Term.const,Term.den,hz]
theorem varDen (i : Fin n) (v : Nat → Int) : (Term.var i).den v = v i.val := by
  simp [Term.var,Term.den,basisSelect v n i.val 0 i.isLt]
theorem scaleDen (v : Nat → Int) (z : Int) (a : Term n) :
    (a.scale z).den v = z*a.den v := by simp [Term.scale,Term.den,dotScale,Int.mul_add]
theorem addDen (v : Nat → Int) (a b : Term n) :
    (a.add b).den v = a.den v + b.den v := by
  simp only [Term.add,Term.den,dotAdd v 0 a.coeffs b.coeffs (a.width.trans b.width.symm)]
  ac_rfl
theorem subDen (v : Nat → Int) (a b : Term n) :
    (a.sub b).den v = a.den v - b.den v := by
  rw [Term.sub,addDen,scaleDen]
  omega

def leRow (a b : Term n) (gap : Int := 0) : Row :=
  let t := a.sub b
  ⟨t.coeffs, -t.constant-gap⟩

theorem leRowWidth (a b : Term n) (gap : Int) : (leRow a b gap).coeffs.length = n :=
  (a.sub b).width

theorem leRowExact (v : Nat → Int) (a b : Term n) (gap : Int) :
    (leRow a b gap).holds v ↔ a.den v + gap ≤ b.den v := by
  have h := subDen v a b
  unfold Row.holds leRow
  change dot v 0 (a.sub b).coeffs ≤ -(a.sub b).constant-gap ↔ _
  change dot v 0 (a.sub b).coeffs + (a.sub b).constant = a.den v - b.den v at h
  omega

def eqRows (a b : Term n) : List Row := [leRow a b,leRow b a]
def allRows (v : Nat → Int) (rs : List Row) : Prop := ∀ r ∈ rs, r.holds v
theorem eqRowsExact (v : Nat → Int) (a b : Term n) :
    allRows v (eqRows a b) ↔ a.den v = b.den v := by
  simp only [allRows,eqRows,List.mem_cons,List.not_mem_nil,or_false,
    forall_eq_or_imp,forall_eq,leRowExact,Int.add_zero]
  exact ⟨fun h => Int.le_antisymm h.1 h.2,fun h => ⟨by omega,by omega⟩⟩

inductive KInt (n : Nat) where
  | lit : Int → KInt n
  | slot : Fin n → KInt n
  | add : KInt n → KInt n → KInt n
  | sub : KInt n → KInt n → KInt n

def KInt.source : KInt n → Expr Int
  | .lit c => .intLit (.known c)
  | .slot i => .intVar i.val
  | .add a b => .intAdd a.source b.source
  | .sub a b => .intSub a.source b.source

def KInt.compile : KInt n → Term n
  | .lit c => .const n c
  | .slot i => .var i
  | .add a b => a.compile.add b.compile
  | .sub a b => a.compile.sub b.compile

def frame (n : Nat) (v : Nat → Int) : Frame :=
  ⟨[],(List.range n).map (fun i => .known (v i))⟩

theorem knownIntBridge (n : Nat) (v : Nat → Int) (t : KInt n) :
    eval (frame n v) t.source = .known (t.compile.den v) := by
  induction t with
  | lit c => simp [KInt.source,KInt.compile,eval,constDen]
  | slot i => simp [KInt.source,KInt.compile,eval,frame,lookup,varDen]
  | add a b ha hb => simp [KInt.source,KInt.compile,eval,ha,hb,strictTwo,addDen]
  | sub a b ha hb => simp [KInt.source,KInt.compile,eval,ha,hb,strictTwo,subDen]

inductive KCondition (n : Nat) where
  | literal : Bool → KCondition n
  | lt : KInt n → KInt n → KCondition n
  | eq : KInt n → KInt n → KCondition n
  | both : KCondition n → KCondition n → KCondition n

def KCondition.source : KCondition n → Expr Bool
  | .literal b => .boolLit (.known b)
  | .lt a b => .intLt a.source b.source
  | .eq a b => .intEq a.source b.source
  | .both a b => .boolAnd a.source b.source

def KCondition.rows : KCondition n → List Row
  | .literal true => []
  | .literal false => [⟨(Term.const n 0).coeffs,-1⟩]
  | .lt a b => [leRow a.compile b.compile 1]
  | .eq a b => eqRows a.compile b.compile
  | .both a b => a.rows ++ b.rows

def KCondition.truth (v : Nat → Int) : KCondition n → Bool
  | .literal b => b
  | .lt a b => decide (a.compile.den v < b.compile.den v)
  | .eq a b => decide (a.compile.den v = b.compile.den v)
  | .both a b => a.truth v && b.truth v

theorem knownConditionBridge (n : Nat) (v : Nat → Int) (p : KCondition n) :
    eval (frame n v) p.source = .known (p.truth v) := by
  induction p with
  | literal b => rfl
  | lt a b => simp [KCondition.source,KCondition.truth,eval,knownIntBridge,strictTwo]
  | eq a b => simp [KCondition.source,KCondition.truth,eval,knownIntBridge,strictTwo]
  | both a b ha hb => simp [KCondition.source,KCondition.truth,eval,ha,hb,strictTwo]

theorem bothRows (v : Nat → Int) (a b : List Row) :
    allRows v (a++b) ↔ allRows v a ∧ allRows v b := by
  simp only [allRows,List.mem_append]
  constructor
  · intro h
    exact ⟨fun r hr => h r (.inl hr),fun r hr => h r (.inr hr)⟩
  · rintro ⟨ha,hb⟩ r (h|h)
    · exact ha r h
    · exact hb r h

theorem targetCondition (n : Nat) (v : Nat → Int) (p : KCondition n) :
    allRows v p.rows ↔ p.truth v = true := by
  induction p with
  | literal b =>
    cases b
    · have hz := dotZero v 0 ((Term.const n 0).coeffs) (by simp [Term.const])
      simp [KCondition.rows,KCondition.truth,allRows,Row.holds,hz]
    · simp [KCondition.rows,KCondition.truth,allRows]
  | lt a b =>
    simp [KCondition.rows,KCondition.truth,allRows,leRowExact]
    omega
  | eq a b =>
    simp [KCondition.rows,KCondition.truth,eqRowsExact]
  | both a b ha hb =>
    simp [KCondition.rows,KCondition.truth,bothRows,ha,hb]

theorem c31KnownConstraintExact (n : Nat) (v : Nat → Int) (p : KCondition n) :
    (Query.mk n p.rows).models v ↔ eval (frame n v) p.source = .known true := by
  rw [knownConditionBridge]
  simpa [Query.models,allRows] using targetCondition n v p

structure IntegerDomain where
  min : Int
  max : Int
  ordered : min ≤ max

def rangeRows (d : IntegerDomain) (t : Term n) : List Row :=
  [leRow (Term.const n d.min) t, leRow t (Term.const n d.max)]

theorem rangeRowsExact (v : Nat → Int) (d : IntegerDomain) (t : Term n) :
    allRows v (rangeRows d t) ↔ d.min ≤ t.den v ∧ t.den v ≤ d.max := by
  simp [allRows,rangeRows,leRowExact,constDen]

def KInt.domainRows (d : IntegerDomain) (t : KInt n) : List Row :=
  rangeRows d t.compile ++
  match t with
  | .lit _ => []
  | .slot _ => []
  | .add a b | .sub a b => a.domainRows d ++ b.domainRows d

def KInt.within (v : Nat → Int) (d : IntegerDomain) (t : KInt n) : Prop :=
  (d.min ≤ t.compile.den v ∧ t.compile.den v ≤ d.max) ∧
  match t with
  | .lit _ => True
  | .slot _ => True
  | .add a b | .sub a b => a.within v d ∧ b.within v d

theorem integerDomainExact (v : Nat → Int) (d : IntegerDomain) (t : KInt n) :
    allRows v (t.domainRows d) ↔ t.within v d := by
  have hempty : allRows v [] := by simp [allRows]
  induction t <;> simp_all [KInt.domainRows,KInt.within,bothRows,rangeRowsExact]

def KCondition.domainRows (d : IntegerDomain) : KCondition n → List Row
  | .literal _ => []
  | .lt a b | .eq a b => a.domainRows d ++ b.domainRows d
  | .both a b => a.domainRows d ++ b.domainRows d

def KCondition.within (v : Nat → Int) (d : IntegerDomain) : KCondition n → Prop
  | .literal _ => True
  | .lt a b | .eq a b => a.within v d ∧ b.within v d
  | .both a b => a.within v d ∧ b.within v d

theorem conditionDomainExact (v : Nat → Int) (d : IntegerDomain) (p : KCondition n) :
    allRows v (p.domainRows d) ↔ p.within v d := by
  have hempty : allRows v [] := by simp [allRows]
  induction p <;> simp_all [KCondition.domainRows,KCondition.within,bothRows,integerDomainExact]

theorem c31BoundedIntegerExact (n : Nat) (v : Nat → Int) (d : IntegerDomain) (p : KCondition n) :
    (Query.mk n (p.rows ++ p.domainRows d)).models v ↔
      eval (frame n v) p.source = .known true ∧ p.within v d := by
  change allRows v (p.rows ++ p.domainRows d) ↔ _
  rw [bothRows,conditionDomainExact]
  exact and_congr_left' (c31KnownConstraintExact n v p)

-- An independent common positive denominator allows exact fractional scales
-- and offsets. Coordinates are integral variables, not arbitrary rationals.
structure Basis where
  dimension : Dim
  identity : Nat
  denominator : Nat
  denomPos : 0 < denominator

structure BasisUnit (b : Basis) where
  scaleNumerator : Int
  scalePos : 0 < scaleNumerator
  offsetNumerator : Int

def bz (b : Basis) : Rat := (b.denominator : Rat)
theorem bzPos (b : Basis) : (0:Rat) < bz b := Rat.natCast_pos.mpr b.denomPos
theorem bzNonzero (b : Basis) : bz b ≠ 0 := fun hz => by
  have h := bzPos b
  rw [hz] at h
  exact Rat.lt_irrefl h

def BasisUnit.source {b : Basis} (u : BasisUnit b) : UnitSpec :=
  ⟨b.dimension,b.identity,(u.scaleNumerator:Rat) / bz b,(u.offsetNumerator:Rat) / bz b⟩

def quantity {b : Basis} (u : BasisUnit b) (k : Kind) (amount : Int) : Quantity :=
  ⟨(amount:Rat),u.source,k⟩

theorem sourceScalePositive {b : Basis} (u : BasisUnit b) : 0 < u.source.scale := by
  unfold BasisUnit.source
  rw [Rat.div_def]
  exact Rat.mul_pos (Rat.intCast_lt_intCast.mpr u.scalePos) (Rat.inv_pos.mpr (bzPos b))

theorem sameBasis {b : Basis} (u w : BasisUnit b) : compatible u.source w.source :=
  ⟨rfl,rfl,sourceScalePositive u,sourceScalePositive w⟩

def numerator {b : Basis} (u : BasisUnit b) (k : Kind) (x : Term n) : Term n :=
  match k with
  | .absolute => (x.scale u.scaleNumerator).add (.const n u.offsetNumerator)
  | .difference => x.scale u.scaleNumerator

theorem numeratorExact {b : Basis} (v : Nat → Int) (u : BasisUnit b) (k : Kind) (x : Term n) :
    canonicalMagnitude (quantity u k (x.den v)) * bz b = ((numerator u k x).den v : Rat) := by
  have hc : ((u.scaleNumerator : Rat) / bz b) * (x.den v : Rat) * bz b =
      (u.scaleNumerator : Rat) * (x.den v : Rat) := by
    rw [Rat.mul_assoc, Rat.mul_comm (x.den v : Rat) (bz b), ← Rat.mul_assoc,
        Rat.div_mul_cancel (bzNonzero b)]
  cases k with
  | absolute =>
    simp only [canonicalMagnitude,quantity,BasisUnit.source,numerator,addDen,scaleDen,constDen,
      Rat.add_mul, Rat.intCast_add, Rat.intCast_mul]
    rw [hc, Rat.div_mul_cancel (bzNonzero b)]
  | difference =>
    simp only [canonicalMagnitude,quantity,BasisUnit.source,numerator,scaleDen,Rat.intCast_mul]
    exact hc

theorem sameScaledMagnitude {b : Basis} (p q : Rat) : p * bz b = q * bz b ↔ p = q := by
  constructor
  · intro h
    have hz := bzNonzero b
    simpa only [Rat.mul_div_cancel hz] using congrArg (fun t : Rat => t/(bz b)) h
  · intro h; rw [h]

def conversionRows {b : Basis} (u w : BasisUnit b) (k : Kind) (x y : Term n) : List Row :=
  eqRows (numerator u k x) (numerator w k y)

theorem c43ConversionExact {b : Basis} (v : Nat → Int) (u w : BasisUnit b) (k : Kind) (x y : Term n) :
    allRows v (conversionRows u w k x y) ↔
      conversion (quantity u k (x.den v)) (quantity w k (y.den v)) := by
  rw [conversionRows,eqRowsExact,← Rat.intCast_inj,← numeratorExact v u k x,
      ← numeratorExact v w k y,sameScaledMagnitude]
  constructor
  · intro h
    exact ⟨sameBasis u w,rfl,h⟩
  · exact fun h => h.2.2

def combineNumerator (subtract : Bool) (a b : Term n) : Term n :=
  if subtract then a.sub b else a.add b

def operationRows {b : Basis} (subtract : Bool) (u w r : BasisUnit b)
    (ka kb kr : Kind) (a c z : Term n) : Option (List Row) :=
  if (if subtract then subKind ka kb else addKind ka kb) = some kr then
    some (eqRows (numerator r kr z)
            (combineNumerator subtract (numerator u ka a) (numerator w kb c)))
  else none

theorem c43OperationExact {b : Basis} (v : Nat → Int) (subtract : Bool)
    (u w r : BasisUnit b) (ka kb kr : Kind) (a c z : Term n) :
    (∃ rs, operationRows subtract u w r ka kb kr a c z = some rs ∧ allRows v rs) ↔
      affineResult subtract (quantity u ka (a.den v)) (quantity w kb (c.den v))
        (quantity r kr (z.den v)) := by
  have update :
      ((combineNumerator subtract (numerator u ka a) (numerator w kb c)).den v : Rat) =
        (if subtract then
           canonicalMagnitude (quantity u ka (a.den v)) -
           canonicalMagnitude (quantity w kb (c.den v))
         else
           canonicalMagnitude (quantity u ka (a.den v)) +
           canonicalMagnitude (quantity w kb (c.den v))) * bz b := by
    cases subtract
    · simp [combineNumerator,addDen,Rat.intCast_add,← numeratorExact,Rat.add_mul]
    · simp [combineNumerator,subDen,Rat.intCast_sub,← numeratorExact,Rat.sub_eq_add_neg,Rat.add_mul,Rat.neg_mul]
  let check := (if subtract then subKind ka kb else addKind ka kb) = some kr
  by_cases hk : check
  · simp only [operationRows,show (if subtract then subKind ka kb else addKind ka kb) = some kr from hk,
      ite_true,Option.some.injEq,exists_eq_left', eqRowsExact, ← Rat.intCast_inj, update,
      ← numeratorExact v r kr z,sameScaledMagnitude]
    constructor
    · intro h
      exact ⟨sameBasis u w,sameBasis u r,hk,h⟩
    · exact fun h => h.2.2.2
  · simp only [operationRows,affineResult,quantity]
    change (∃ rs, (if check then _ else none) = some rs ∧ allRows v rs) ↔ _
    simp [hk,check] at *

#print axioms knownIntBridge
#print axioms c31KnownConstraintExact
#print axioms c31BoundedIntegerExact
#print axioms numeratorExact
#print axioms c43ConversionExact
#print axioms c43OperationExact

end UIF.Phase0CheckedAffineSources
