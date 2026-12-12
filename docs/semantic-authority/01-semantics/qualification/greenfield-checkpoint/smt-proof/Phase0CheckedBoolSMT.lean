import Lean
import E67BooleanLowering

/- Independent, solver-free validator for the exact serialized Boolean SMT-LIB
   fragment specified by bytes. No use of Z3, oracle answers or SMT proof parser.
   It checks a truth-cover certificate or a SAT valuation, not Z3 proof syntax. -/
namespace UIF.Phase0CheckedBoolSMT
open Lean (ToJson FromJson)
open UIF.E67BooleanLowering (Formula eval)

-- Use a serializable closed syntax; checked correspondence with the source tree
-- is separate and quantified over every valuation.
inductive B where
  | bit : Nat → B
  | lit : Bool → B
  | neg : B → B
  | conj : B → B → B
  | disj : B → B → B
  deriving Repr, ToJson, FromJson

def B.den (v : Nat → Bool) : B → Bool
  | .bit n => v n
  | .lit b => b
  | .neg x => !(x.den v)
  | .conj x y => x.den v && y.den v
  | .disj x y => x.den v || y.den v

def fromFormula : Formula Nat → B
  | .atom n => .bit n
  | .lit b => .lit b
  | .neg x => .neg (fromFormula x)
  | .conj x y => .conj (fromFormula x) (fromFormula y)
  | .disj x y => .disj (fromFormula x) (fromFormula y)

theorem fromFormulaCorrect (v : Nat → Bool) (f : Formula Nat) :
    (fromFormula f).den v = eval v f := by
  induction f <;> simp_all [fromFormula,B.den,eval]

def B.scoped (n : Nat) : B → Bool
  | .bit i => decide (i < n)
  | .lit _ => true
  | .neg x => x.scoped n
  | .conj x y | .disj x y => x.scoped n && y.scoped n

theorem denScope (n : Nat) (v w : Nat → Bool) (h : ∀ i < n, v i = w i) (f : B)
    (hf : f.scoped n = true) : f.den v = f.den w := by
  induction f <;> simp_all [B.scoped,B.den]

def varName (i : Nat) : String := "v" ++ toString i
def B.print : B → String
  | .bit i => varName i
  | .lit true => "true"
  | .lit false => "false"
  | .neg x => "(not " ++ x.print ++ ")"
  | .conj x y => "(and " ++ x.print ++ " " ++ y.print ++ ")"
  | .disj x y => "(or " ++ x.print ++ " " ++ y.print ++ ")"

structure Query where
  n : Nat
  root : B
  deriving ToJson, FromJson

def Query.text (q : Query) : String :=
  "(set-logic QF_UF)\n" ++
  String.join ((List.range q.n).map (fun i => "(declare-const " ++ varName i ++ " Bool)\n")) ++
  "(assert " ++ q.root.print ++ ")\n(check-sat)\n"

def Query.bytes (q : Query) : ByteArray := q.text.toUTF8

def pAnd : Option Bool → Option Bool → Option Bool
  | some false, _ | _, some false => some false
  | some true, some true => some true
  | _, _ => none

def pOr : Option Bool → Option Bool → Option Bool
  | some true, _ | _, some true => some true
  | some false, some false => some false
  | _, _ => none

def B.partial (p : Nat → Option Bool) : B → Option Bool
  | .bit i => p i
  | .lit b => some b
  | .neg a => (a.partial p).map (! ·)
  | .conj a b => pAnd (a.partial p) (b.partial p)
  | .disj a b => pOr (a.partial p) (b.partial p)

def Agrees (p : Nat → Option Bool) (v : Nat → Bool) : Prop :=
  ∀ i b, p i = some b → v i = b

theorem pAndSound (x y : Option Bool) (a b : Bool)
    (ha : ∀ t, x = some t → a = t) (hb : ∀ t, y = some t → b = t)
    (r : Bool) (hr : pAnd x y = some r) : (a && b) = r := by
  rcases x with _ | (_ | _) <;> rcases y with _ | (_ | _) <;>
    cases a <;> cases b <;> cases r <;> simp_all [pAnd]

theorem pOrSound (x y : Option Bool) (a b : Bool)
    (ha : ∀ t, x = some t → a = t) (hb : ∀ t, y = some t → b = t)
    (r : Bool) (hr : pOr x y = some r) : (a || b) = r := by
  rcases x with _ | (_ | _) <;> rcases y with _ | (_ | _) <;>
    cases a <;> cases b <;> cases r <;> simp_all [pOr]

theorem partialSound (p : Nat → Option Bool) (v : Nat → Bool) (h : Agrees p v)
    (f : B) : ∀ b, f.partial p = some b → f.den v = b := by
  induction f with
  | bit i => exact h i
  | lit b => simp [B.partial,B.den]
  | neg a ih =>
    intro b hb
    cases hx : a.partial p with
    | none => simp [B.partial,hx] at hb
    | some x =>
      have he := ih x hx
      simp only [B.den,he]
      simpa [B.partial,hx] using hb
  | conj a b iha ihb => exact pAndSound _ _ _ _ iha ihb
  | disj a b iha ihb => exact pOrSound _ _ _ _ iha ihb

def extend (p : Nat → Option Bool) (i : Nat) (b : Bool) (j : Nat) : Option Bool :=
  if j = i then some b else p j

theorem agreeExtend (p : Nat → Option Bool) (v : Nat → Bool)
    (h : Agrees p v) (i : Nat) : Agrees (extend p i (v i)) v := by
  intro j b hj
  by_cases he : j = i
  · subst j
    simpa [extend] using hj
  · exact h j b (by simpa [extend,he] using hj)

inductive Refutation where
  | closed
  | split : Nat → Refutation → Refutation → Refutation
  deriving Repr, ToJson, FromJson

def Refutation.check (q : Query) (p : Nat → Option Bool) : Refutation → Bool
  | .closed => q.root.partial p == some false
  | .split i a b => decide (i < q.n) && (p i).isNone &&
      a.check q (extend p i false) && b.check q (extend p i true)

theorem refutationSound (q : Query) (v : Nat → Bool) (cert : Refutation)
    (p : Nat → Option Bool) (h : Agrees p v) (hc : cert.check q p = true) :
    q.root.den v = false := by
  induction cert generalizing p with
  | closed =>
    have hclose : q.root.partial p = some false := by simpa [Refutation.check] using hc
    exact partialSound p v h q.root false hclose
  | split i fl tr ihf iht =>
    have H : (fl.check q (extend p i false) = true) ∧
             (tr.check q (extend p i true) = true) := by
      simp only [Refutation.check, Bool.and_eq_true] at hc
      exact ⟨hc.1.2, hc.2⟩
    cases hi : v i with
    | false => apply ihf (extend p i false) _ H.1
               simpa [hi] using agreeExtend p v h i
    | true => apply iht (extend p i true) _ H.2
              simpa [hi] using agreeExtend p v h i

inductive Evidence where
  | sat : List Bool → Evidence
  | unsat : Refutation → Evidence
  deriving Repr, ToJson, FromJson

structure Envelope where
  query : Query
  evidence : Evidence
  deriving ToJson, FromJson

def valuation (bs : List Bool) (i : Nat) : Bool := (bs[i]?).getD false

def verify (e : Envelope) (raw : ByteArray) : Bool :=
  (raw == e.query.bytes) && e.query.root.scoped e.query.n &&
  match e.evidence with
  | .sat bs => (bs.length == e.query.n) && e.query.root.den (valuation bs)
  | .unsat cert => cert.check e.query (fun _ => none)

def Verdict (e : Envelope) : Prop :=
  match e.evidence with
  | .sat bs => bs.length = e.query.n ∧ e.query.root.den (valuation bs) = true
  | .unsat _ => ∀ v, e.query.root.den v = false

theorem verifiedExactBytes (e : Envelope) (raw : ByteArray) (h : verify e raw = true) :
    raw = e.query.bytes ∧ e.query.root.scoped e.query.n = true ∧ Verdict e := by
  rcases e with ⟨q,ev⟩
  cases ev with
  | sat bs =>
    simpa [verify,Verdict, Bool.and_eq_true, and_assoc] using h
  | unsat cert =>
    simp only [verify, Bool.and_eq_true, beq_iff_eq] at h
    refine ⟨h.1.1,h.1.2,?_⟩
    intro v
    apply refutationSound q v cert (fun _ => none) _ h.2
    simp [Agrees]

-- An independent reader of the restricted SMT-LIB grammar. It doesn't use
-- B.print. Noncanonical lexemes may parse, but exact re-serialization is still
-- checked before any verdict. No macros, comments, definitions, or extensions.
def flush (word : List Char) (out : List String) : List String :=
  if word.isEmpty then out else String.ofList word.reverse :: out

def lexAux : List Char → List Char → List String → List String
  | [], word, out => (flush word out).reverse
  | ch :: rest, word, out =>
    if ch = '(' ∨ ch = ')' then lexAux rest [] (String.singleton ch :: flush word out)
    else if ch.isWhitespace then lexAux rest [] (flush word out)
    else lexAux rest (ch :: word) out

def lex (s : String) : List String := lexAux s.toList [] []

def readBit (s : String) : Option Nat :=
  match s.toList with
  | 'v' :: rest => (String.ofList rest).toNat?
  | _ => none

def readB : Nat → List String → Option (B × List String)
  | 0, _ => none
  | n+1, "(" :: "not" :: ts => do
    let (x, ")" :: tail) ← readB n ts | none
    some (.neg x, tail)
  | n+1, "(" :: "and" :: ts => do
    let (x, t) ← readB n ts
    let (y, ")" :: tail) ← readB n t | none
    some (.conj x y, tail)
  | n+1, "(" :: "or" :: ts => do
    let (x, t) ← readB n ts
    let (y, ")" :: tail) ← readB n t | none
    some (.disj x y, tail)
  | _+1, "true" :: ts => some (.lit true, ts)
  | _+1, "false" :: ts => some (.lit false, ts)
  | _+1, name :: ts => (readBit name).map (fun i => (.bit i,ts))
  | _+1, [] => none

def readDecls : Nat → Nat → List String → Option (Nat × List String)
  | 0, _, _ => none
  | fuel+1, n, "(" :: "declare-const" :: name :: "Bool" :: ")" :: rem =>
      if readBit name = some n then readDecls fuel (n+1) rem else none
  | _+1, n, ts => some (n,ts)

def readQuery (s : String) : Option Query :=
  match lex s with
  | "(" :: "set-logic" :: "QF_UF" :: ")" :: rem => do
    let (n, "(" :: "assert" :: ts) ← readDecls rem.length 0 rem | none
    let (x, [")","(","check-sat",")"]) ← readB ts.length ts | none
    some ⟨n,x⟩
  | _ => none

def fromBytes (raw : ByteArray) : Option Query :=
  (String.fromUTF8? raw).bind readQuery

def verifyParsed (raw : ByteArray) (e : Evidence) : Bool :=
  match fromBytes raw with
  | some q => verify ⟨q,e⟩ raw
  | none => false

theorem parsedEvidenceSound (raw : ByteArray) (e : Evidence) (h : verifyParsed raw e = true) :
    ∃ q, fromBytes raw = some q ∧ raw = q.bytes ∧ q.root.scoped q.n = true ∧ Verdict ⟨q,e⟩ := by
  unfold verifyParsed at h
  cases hq : fromBytes raw with
  | none => simp [hq] at h
  | some q =>
    have hv : verify ⟨q,e⟩ raw = true := by simpa [hq] using h
    exact ⟨q,rfl,verifiedExactBytes ⟨q,e⟩ raw hv⟩

-- An independent candidate generator, untrusted by verify.
def synthRefutation (q : Query) (i : Nat) (p : Nat → Option Bool) :
    Nat → Option Refutation
  | 0 => if q.root.partial p = some false then some .closed else none
  | more+1 => match q.root.partial p with
    | some false => some .closed
    | some true => none
    | none => do
      let fl ← synthRefutation q (i+1) (extend p i false) more
      let tr ← synthRefutation q (i+1) (extend p i true) more
      some (.split i fl tr)

#print axioms fromFormulaCorrect
#print axioms denScope
#print axioms partialSound
#print axioms refutationSound
#print axioms verifiedExactBytes
#print axioms parsedEvidenceSound

end UIF.Phase0CheckedBoolSMT
