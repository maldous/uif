import Phase0CheckedBoolSMT

/- Detached checker for conjunctions of exact affine Integer inequalities.
   UNSAT evidence consists of optional checked divisibility cuts of original
   rows and a nonnegative integer combination cancelling every coefficient and
   giving a negative RHS. Opaque solver answers have no authority here. -/
namespace UIF.Phase0CheckedAffineSMT
open Lean (ToJson FromJson)
open UIF.Phase0CheckedBoolSMT (lex varName readBit)

structure Row where
  coeffs : List Int
  bound : Int
  deriving DecidableEq, Repr, ToJson, FromJson

def dot (v : Nat → Int) (i : Nat) : List Int → Int
  | [] => 0
  | k :: ks => k * v i + dot v (i+1) ks

def Row.holds (v : Nat → Int) (r : Row) : Prop :=
  dot v 0 r.coeffs ≤ r.bound

def Row.check (v : Nat → Int) (r : Row) : Bool :=
  decide (dot v 0 r.coeffs ≤ r.bound)

theorem rowChecks (v : Nat → Int) (r : Row) : r.check v = true ↔ r.holds v := by
  simp [Row.check,Row.holds]

theorem dotAdd (v : Nat → Int) (i : Nat) (a b : List Int) (h : a.length = b.length) :
    dot v i (List.zipWith (· + ·) a b) = dot v i a + dot v i b := by
  induction a generalizing b i with
  | nil => cases b <;> simp_all [dot]
  | cons a as ih =>
    cases b with
    | nil => simp at h
    | cons b bs =>
      have hh : as.length = bs.length := by simpa using h
      simp only [List.zipWith_cons_cons, dot, ih (i+1) bs hh, Int.add_mul]
      ac_rfl

theorem dotScale (v : Nat → Int) (i : Nat) (w : Int) (xs : List Int) :
    dot v i (xs.map (fun x => w*x)) = w * dot v i xs := by
  induction xs generalizing i with
  | nil => simp [dot]
  | cons x xs ih => simp [dot, ih, Int.mul_add, Int.mul_assoc]

theorem dotZero (v : Nat → Int) (i : Nat) (xs : List Int)
    (h : ∀ x ∈ xs, x = 0) : dot v i xs = 0 := by
  induction xs generalizing i with
  | nil => rfl
  | cons x xs ih =>
    have hx := h x List.mem_cons_self
    have ht : ∀ a ∈ xs, a = 0 := fun a ha => h a (List.mem_cons_of_mem _ ha)
    simp [dot,hx,ih (i+1) ht]

theorem dotScope (v w : Nat → Int) (i : Nat) (cs : List Int)
    (h : ∀ j, i ≤ j → j < i + cs.length → v j = w j) :
    dot v i cs = dot w i cs := by
  induction cs generalizing i with
  | nil => rfl
  | cons k ks ih =>
    have hnow := h i (by omega) (by simp)
    have hl : ∀ j, i+1 ≤ j → j < (i+1) + ks.length → v j = w j := by
      intro j h1 h2
      apply h j <;> (try simp only [List.length_cons]) <;> omega
    simp only [dot,hnow,ih (i+1) hl]

def zeroRow (n : Nat) : Row := ⟨List.replicate n 0,0⟩
def scaleRow (w : Nat) (r : Row) : Row :=
  ⟨r.coeffs.map (fun x => (w:Int)*x),(w:Int)*r.bound⟩
def addRow (r t : Row) : Row := ⟨List.zipWith (· + ·) r.coeffs t.coeffs,r.bound+t.bound⟩

theorem scaleHolds (v : Nat → Int) (r : Row) (w : Nat) (h : r.holds v) :
    (scaleRow w r).holds v := by
  simp only [Row.holds,scaleRow,dotScale] at *
  exact Int.mul_le_mul_of_nonneg_left h (Int.natCast_nonneg w)

theorem addHolds (v : Nat → Int) (a b : Row) (h : a.coeffs.length = b.coeffs.length)
    (ha : a.holds v) (hb : b.holds v) : (addRow a b).holds v := by
  simpa only [Row.holds,addRow,dotAdd v 0 a.coeffs b.coeffs h] using
    Int.add_le_add ha hb

def combine (n : Nat) : List Row → List Nat → Row
  | r :: rs, w :: ws => addRow (scaleRow w r) (combine n rs ws)
  | _, _ => zeroRow n

theorem combinationInvariant (n : Nat) (v : Nat → Int) (rows : List Row) (weights : List Nat)
    (hs : rows.length = weights.length)
    (hd : ∀ r ∈ rows, r.coeffs.length = n)
    (hv : ∀ r ∈ rows, r.holds v) :
    (combine n rows weights).coeffs.length = n ∧ (combine n rows weights).holds v := by
  induction rows generalizing weights with
  | nil =>
    cases weights with
    | nil =>
      refine ⟨by simp [combine,zeroRow],?_⟩
      have h := dotZero v 0 (List.replicate n 0) (by simp)
      simp [combine,zeroRow,Row.holds,h]
    | cons _ _ => simp at hs
  | cons r rs ih =>
    cases weights with
    | nil => simp at hs
    | cons w ws =>
      have hr := hd r List.mem_cons_self
      have ht := ih ws (by simpa using hs)
        (fun t h => hd t (List.mem_cons_of_mem _ h)) (fun t h => hv t (List.mem_cons_of_mem _ h))
      have hscale : (scaleRow w r).coeffs.length = n := by simp [scaleRow,hr]
      have hdim : (scaleRow w r).coeffs.length = (combine n rs ws).coeffs.length :=
        hscale.trans ht.1.symm
      constructor
      · simp [combine,addRow,hscale,ht.1,List.length_zipWith]
      · exact addHolds v _ _ hdim (scaleHolds v r w (hv r List.mem_cons_self)) ht.2

structure Query where
  n : Nat
  rows : List Row
  deriving DecidableEq, Repr, ToJson, FromJson

def Query.scoped (q : Query) : Bool := q.rows.all (fun r => r.coeffs.length == q.n)
def Query.models (q : Query) (v : Nat → Int) : Prop := ∀ r ∈ q.rows, r.holds v

theorem queryScope (q : Query) (v w : Nat → Int) (h : q.scoped = true)
    (hv : ∀ i, i < q.n → v i = w i) : q.models v ↔ q.models w := by
  unfold Query.models
  constructor <;> intro hm r hr
  all_goals
    have hlen : r.coeffs.length = q.n := by
      simpa using (List.all_eq_true.mp h r hr)
    have hdot := dotScope v w 0 r.coeffs (fun j _ hlt => hv j (by simpa [hlen] using hlt))
  · rw [Row.holds,← hdot]
    exact hm r hr
  · rw [Row.holds,hdot]
    exact hm r hr

structure Cut where
  rowIndex : Nat
  divisor : Nat
  quotientCoeffs : List Int
  deriving Repr, ToJson, FromJson

def derive (q : Query) (c : Cut) : Option Row := do
  let r ← q.rows[c.rowIndex]?
  if 0 < c.divisor ∧ c.quotientCoeffs.length = q.n ∧
      c.quotientCoeffs.map (fun a => (c.divisor:Int)*a) = r.coeffs then
    some ⟨c.quotientCoeffs, r.bound / (c.divisor:Int)⟩
  else none

-- Division is Euclidean floor for positive d. Integral quotient coefficients
-- must multiply back to the original exactly. No independently assumed cut.
theorem deriveSound (q : Query) (v : Nat → Int) (hm : q.models v) (c : Cut) (r : Row)
    (h : derive q c = some r) : r.coeffs.length = q.n ∧ r.holds v := by
  unfold derive at h
  cases hi : q.rows[c.rowIndex]? with
  | none => simp [hi] at h
  | some src =>
    rw [hi] at h
    change (if 0 < c.divisor ∧ c.quotientCoeffs.length = q.n ∧
      c.quotientCoeffs.map (fun a => (c.divisor:Int)*a) = src.coeffs then
      some ⟨c.quotientCoeffs, src.bound / (c.divisor:Int)⟩ else none) = some r at h
    split at h
    · rename_i hc
      injection h with he
      subst r
      refine ⟨hc.2.1,?_⟩
      have hpos : (0:Int) < (c.divisor:Int) := Int.natCast_pos.mpr hc.1
      apply (Int.le_ediv_iff_mul_le hpos).mpr
      have horig := hm src (List.mem_of_getElem? hi)
      unfold Row.holds at horig
      rw [← hc.2.2, dotScale, Int.mul_comm] at horig
      exact horig
    · simp at h

def derived (q : Query) : List Cut → Option (List Row)
  | [] => some []
  | c :: cs => do
    let r ← derive q c
    let rs ← derived q cs
    some (r::rs)

theorem derivedSound (q : Query) (v : Nat → Int) (hm : q.models v) (cs : List Cut) (rs : List Row)
    (h : derived q cs = some rs) : ∀ r ∈ rs, r.coeffs.length = q.n ∧ r.holds v := by
  induction cs generalizing rs with
  | nil =>
    cases rs <;> simp_all [derived]
  | cons c cs ih =>
    unfold derived at h
    cases he : derive q c with
    | none => simp [he] at h
    | some r =>
      cases ht : derived q cs with
      | none => simp [he,ht] at h
      | some ts =>
        rw [he,ht] at h
        change some (r::ts) = some rs at h
        simp only [Option.some.injEq] at h
        subst rs
        intro x hx
        rcases List.mem_cons.mp hx with h_eq | h_mem
        · subst x
          exact deriveSound q v hm c r he
        · exact ih ts ht x h_mem

structure Refutation where
  cuts : List Cut
  weights : List Nat
  deriving Repr, ToJson, FromJson

def weightedCheck (n : Nat) (rows : List Row) (ws : List Nat) : Bool :=
  (rows.length == ws.length) &&
    let summary := combine n rows ws
    summary.coeffs.all (fun a => a == 0) && decide (summary.bound < 0)

def Refutation.check (q : Query) (p : Refutation) : Bool :=
  match derived q p.cuts with
  | none => false
  | some cs => weightedCheck q.n (q.rows ++ cs) p.weights

theorem weightedSound (n : Nat) (v : Nat → Int) (rows : List Row) (w : List Nat)
    (hd : ∀ r ∈ rows, r.coeffs.length = n) (hm : ∀ r ∈ rows, r.holds v)
    (hc : weightedCheck n rows w = true) : False := by
  simp only [weightedCheck, Bool.and_eq_true, beq_iff_eq, decide_eq_true_eq] at hc
  have hh := (combinationInvariant n v rows w hc.1 hd hm).2
  have hzero := dotZero v 0 (combine n rows w).coeffs
    (fun a ha => by simpa using List.all_eq_true.mp hc.2.1 a ha)
  unfold Row.holds at hh
  rw [hzero] at hh
  omega

theorem refutationSound (q : Query) (p : Refutation) (hscope : q.scoped = true)
    (h : p.check q = true) : ∀ v, ¬ q.models v := by
  intro v hm
  unfold Refutation.check at h
  cases hc : derived q p.cuts with
  | none => simp [hc] at h
  | some cuts =>
    have hp := derivedSound q v hm p.cuts cuts hc
    have ht : ∀ r ∈ q.rows ++ cuts, r.coeffs.length = q.n ∧ r.holds v := by
      intro r hr
      rcases List.mem_append.mp hr with hq | hd
      · exact ⟨by simpa using List.all_eq_true.mp hscope r hq,hm r hq⟩
      · exact hp r hd
    exact weightedSound q.n v (q.rows ++ cuts) p.weights
      (fun r hr => (ht r hr).1) (fun r hr => (ht r hr).2) (by simpa [hc] using h)

def numeral (z : Int) : String :=
  if z < 0 then "(- " ++ toString z.natAbs ++ ")" else toString z.natAbs

def dotText (i : Nat) : List Int → String
  | [] => "0"
  | k :: ks => "(+ (* " ++ numeral k ++ " " ++ varName i ++ ") " ++ dotText (i+1) ks ++ ")"

def Row.text (r : Row) : String :=
  "(assert (<= " ++ dotText 0 r.coeffs ++ " " ++ numeral r.bound ++ "))\n"

def Query.text (q : Query) : String :=
  "(set-logic QF_LIA)\n" ++
  String.join ((List.range q.n).map (fun i => "(declare-const " ++ varName i ++ " Int)\n")) ++
  String.join (q.rows.map Row.text) ++ "(check-sat)\n"

def Query.bytes (q : Query) : ByteArray := q.text.toUTF8

-- Separate reader, no calls to print functions in the parser.
def readNumeral : List String → Option (Int × List String)
  | "(" :: "-" :: n :: ")" :: ts => (n.toNat?).map (fun a => (-(a:Int),ts))
  | n :: ts => (n.toNat?).map (fun a => ((a:Int),ts))
  | [] => none

def readDot : Nat → Nat → List String → Option (List Int × List String)
  | 0, _, _ => none
  | _+1, _, "0" :: ts => some ([],ts)
  | more+1, i, "(" :: "+" :: "(" :: "*" :: ts => do
    let (k, name :: ")" :: tail) ← readNumeral ts | none
    if readBit name ≠ some i then none else
    let (cs, ")" :: rest) ← readDot more (i+1) tail | none
    some (k::cs,rest)
  | _+1, _, _ => none

def readDecls : Nat → Nat → List String → Option (Nat × List String)
  | 0, _, _ => none
  | more+1, i, "(" :: "declare-const" :: name :: "Int" :: ")" :: rest =>
    if readBit name = some i then readDecls more (i+1) rest else none
  | _+1, i, ts => some (i,ts)

def readRows : Nat → List String → Option (List Row)
  | 0, _ => none
  | _+1, ["(","check-sat",")"] => some []
  | more+1, "(" :: "assert" :: "(" :: "<=" :: ts => do
    let (cs, tail) ← readDot ts.length 0 ts
    let (b, ")" :: ")" :: rest) ← readNumeral tail | none
    let rs ← readRows more rest
    some (⟨cs,b⟩ :: rs)
  | _+1, _ => none

def readQuery (s : String) : Option Query := do
  let "(" :: "set-logic" :: "QF_LIA" :: ")" :: ts := lex s | none
  let (n,tail) ← readDecls ts.length 0 ts
  let rs ← readRows tail.length tail
  some ⟨n,rs⟩

def fromBytes (raw : ByteArray) : Option Query := (String.fromUTF8? raw).bind readQuery

inductive Evidence where
  | sat : List Int → Evidence
  | unsat : Refutation → Evidence
  deriving Repr, ToJson, FromJson

structure Envelope where
  query : Query
  evidence : Evidence
  deriving Repr, ToJson, FromJson

def valuation (xs : List Int) (i : Nat) : Int := (xs[i]?).getD 0

def verify (q : Query) (e : Evidence) (raw : ByteArray) : Bool :=
  (raw == q.bytes) && q.scoped &&
  match e with
  | .sat xs => (xs.length == q.n) && q.rows.all (Row.check (valuation xs))
  | .unsat p => p.check q

def Verdict (q : Query) : Evidence → Prop
  | .sat xs => xs.length = q.n ∧ q.models (valuation xs)
  | .unsat _ => ∀ v, ¬ q.models v

theorem verifySound (q : Query) (e : Evidence) (raw : ByteArray) (h : verify q e raw = true) :
    raw = q.bytes ∧ q.scoped = true ∧ Verdict q e := by
  cases e with
  | sat xs => simpa [verify,Verdict,Query.models, Bool.and_eq_true, and_assoc,
      List.all_eq_true,rowChecks] using h
  | unsat p =>
    simp only [verify,Bool.and_eq_true,beq_iff_eq] at h
    exact ⟨h.1.1,h.1.2,refutationSound q p h.1.2 h.2⟩

def verifyParsed (e : Envelope) (raw : ByteArray) : Bool :=
  match fromBytes raw with
  | none => false
  | some q => (q == e.query) && verify q e.evidence raw

theorem parsedEvidenceSound (e : Envelope) (raw : ByteArray) (h : verifyParsed e raw = true) :
    fromBytes raw = some e.query ∧ raw = e.query.bytes ∧ e.query.scoped = true ∧ Verdict e.query e.evidence := by
  unfold verifyParsed at h
  cases hp : fromBytes raw with
  | none => simp [hp] at h
  | some q =>
    have hh : q = e.query ∧ verify q e.evidence raw = true := by simpa [hp,Bool.and_eq_true] using h
    refine ⟨congrArg some hh.1,?_⟩
    rw [← hh.1]
    exact verifySound q e.evidence raw hh.2

#print axioms dotAdd
#print axioms dotScale
#print axioms queryScope
#print axioms deriveSound
#print axioms weightedSound
#print axioms refutationSound
#print axioms parsedEvidenceSound

end UIF.Phase0CheckedAffineSMT
