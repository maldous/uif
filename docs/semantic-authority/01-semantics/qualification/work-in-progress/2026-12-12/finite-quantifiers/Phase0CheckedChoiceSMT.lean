import Phase0CheckedAffineSMT

/- Detached exact-byte verifier for finite disjunctions of Boolean guards
   and affine integer conjunctions, with shared affine premises.
   A cover proves ALL parsed branches, not a submitted subset. -/
namespace UIF.Phase0CheckedChoiceSMT
open Lean (ToJson FromJson)
open UIF.Phase0CheckedBoolSMT (lex)
open UIF.Phase0CheckedAffineSMT (Row numeral dotText readDot readNumeral readDecls
  rowChecks valuation)

structure Guard where
  slot : Nat
  wanted : Bool
  deriving DecidableEq, Repr, ToJson, FromJson

def Guard.holds (v : Nat → Bool) (g : Guard) : Prop := v g.slot = g.wanted
def Guard.check (v : Nat → Bool) (g : Guard) : Bool := v g.slot == g.wanted

theorem guardChecks (v : Nat → Bool) (g : Guard) : g.check v = true ↔ g.holds v := by
  simp [Guard.check,Guard.holds]

structure Branch where
  guards : List Guard
  rows : List Row
  deriving DecidableEq, Repr, ToJson, FromJson

def Branch.models (b : Branch) (v : Nat → Bool) (w : Nat → Int) : Prop :=
  (∀ g ∈ b.guards, g.holds v) ∧ (∀ r ∈ b.rows, r.holds w)

def Branch.scoped (b : Branch) (bools ints : Nat) : Bool :=
  b.guards.all (fun g => decide (g.slot < bools)) &&
  b.rows.all (fun r => r.coeffs.length == ints)

structure Query where
  bools : Nat
  ints : Nat
  shared : List Row
  branches : List Branch
  deriving DecidableEq, Repr, ToJson, FromJson

def Query.base (q : Query) : UIF.Phase0CheckedAffineSMT.Query := ⟨q.ints,q.shared⟩

def Query.scoped (q : Query) : Bool :=
  q.base.scoped && q.branches.all (fun b => b.scoped q.bools q.ints)

def Query.models (q : Query) (v : Nat → Bool) (w : Nat → Int) : Prop :=
  q.base.models w ∧ ∃ b ∈ q.branches, b.models v w

def joint (q : Query) (b : Branch) : UIF.Phase0CheckedAffineSMT.Query :=
  ⟨q.ints,q.shared ++ b.rows⟩

def clashes (b : Branch) (a c : Nat) : Bool :=
  match b.guards[a]?, b.guards[c]? with
  | some x, some y => (x.slot == y.slot) && !(x.wanted == y.wanted)
  | _,_ => false

theorem clashSound (b : Branch) (v : Nat → Bool) (w : Nat → Int)
    (i j : Nat) (h : clashes b i j = true) : ¬ b.models v w := by
  intro hb
  unfold clashes at h
  cases hi : b.guards[i]? with
  | none => simp [hi] at h
  | some a =>
    cases hj : b.guards[j]? with
    | none => simp [hi,hj] at h
    | some c =>
      have h0 : a.slot = c.slot ∧ a.wanted ≠ c.wanted := by
        simpa [hi,hj,Bool.and_eq_true] using h
      have ha := hb.1 a (List.mem_of_getElem? hi)
      have hc := hb.1 c (List.mem_of_getElem? hj)
      unfold Guard.holds at ha hc
      rw [h0.1] at ha
      exact h0.2 (ha.symm.trans hc)

inductive BranchProof where
  | clash : Nat → Nat → BranchProof
  | affine : UIF.Phase0CheckedAffineSMT.Refutation → BranchProof
  deriving Repr, ToJson, FromJson

def checkBranch (q : Query) (b : Branch) : BranchProof → Bool
  | .clash i j => clashes b i j
  | .affine a => (joint q b).scoped && a.check (joint q b)

theorem branchSound (q : Query) (b : Branch) (p : BranchProof)
    (h : checkBranch q b p = true) (v : Nat → Bool) (w : Nat → Int) :
    ¬ (q.base.models w ∧ b.models v w) := by
  rintro ⟨hq,hb⟩
  cases p with
  | clash i j => exact clashSound b v w i j h hb
  | affine a =>
    have hc : ((joint q b).scoped = true) ∧ a.check (joint q b) = true := by
      simpa [checkBranch,Bool.and_eq_true] using h
    apply UIF.Phase0CheckedAffineSMT.refutationSound (joint q b) a hc.1 hc.2 w
    intro r hr
    change r ∈ q.shared ++ b.rows at hr
    rcases List.mem_append.mp hr with hl|hr
    · exact hq r hl
    · exact hb.2 r hr

-- Intentionally not zip. A missing/extra certificate is a failed cover.
-- Branches and proof obligations remain in their exact occurrence order.
def cover (q : Query) : List Branch → List BranchProof → Bool
  | [], [] => true
  | b :: bs, p :: ps => checkBranch q b p && cover q bs ps
  | _, _ => false

theorem coverLengthExact (q : Query) (bs : List Branch) (ps : List BranchProof)
    (h : cover q bs ps = true) : bs.length = ps.length := by
  induction bs generalizing ps with
  | nil => cases ps <;> simp_all [cover]
  | cons b bs ih =>
    cases ps with
    | nil => simp [cover] at h
    | cons p ps =>
      have ht : cover q bs ps = true := ((Bool.and_eq_true _ _).mp h).2
      simp [ih ps ht]

theorem everyCovered (q : Query) (bs : List Branch) (ps : List BranchProof)
    (h : cover q bs ps = true) (v : Nat → Bool) (w : Nat → Int) :
    ∀ b ∈ bs, ¬ (q.base.models w ∧ b.models v w) := by
  induction bs generalizing ps with
  | nil => simp
  | cons b bs ih =>
    cases ps with
    | nil => simp [cover] at h
    | cons p ps =>
      have hh : checkBranch q b p = true ∧ cover q bs ps = true := (Bool.and_eq_true _ _).mp h
      intro x hx
      rcases List.mem_cons.mp hx with he|ht
      · subst x
        exact branchSound q b p hh.1 v w
      · exact ih ps hh.2 x ht

theorem coverSound (q : Query) (ps : List BranchProof) (h : cover q q.branches ps = true) :
    ∀ v w, ¬ q.models v w := by
  intro v w
  rintro ⟨hs,b,hb,hm⟩
  exact everyCovered q q.branches ps h v w b hb ⟨hs,hm⟩

def boolName (i : Nat) : String := "b" ++ toString i

def Guard.text (g : Guard) : String :=
  if g.wanted then boolName g.slot else "(not " ++ boolName g.slot ++ ")"

def guardText : List Guard → String
  | [] => "true"
  | g :: gs => "(and " ++ g.text ++ " " ++ guardText gs ++ ")"

def rowAtom (r : Row) : String := "(<= " ++ dotText 0 r.coeffs ++ " " ++ numeral r.bound ++ ")"

def rowText : List Row → String
  | [] => "true"
  | r :: rs => "(and " ++ rowAtom r ++ " " ++ rowText rs ++ ")"

def Branch.text (b : Branch) : String :=
  "(and " ++ guardText b.guards ++ " " ++ rowText b.rows ++ ")"

def choicesText : List Branch → String
  | [] => "false"
  | b :: bs => "(or " ++ b.text ++ " " ++ choicesText bs ++ ")"

def Query.text (q : Query) : String :=
  "(set-logic QF_LIA)\n" ++
  String.join ((List.range q.bools).map (fun i => "(declare-const " ++ boolName i ++ " Bool)\n")) ++
  String.join ((List.range q.ints).map (fun i =>
    "(declare-const " ++ UIF.Phase0CheckedBoolSMT.varName i ++ " Int)\n")) ++
  String.join (q.shared.map Row.text) ++
  "(assert " ++ choicesText q.branches ++ ")\n(check-sat)\n"

def Query.bytes (q : Query) : ByteArray := q.text.toUTF8

-- Separate reader for the tiny canonical mixed grammar.
def readBoolName (s : String) : Option Nat :=
  match s.toList with | 'b' :: rest => (String.ofList rest).toNat? | _ => none
def readGuard : List String → Option (Guard × List String)
  | "(" :: "not" :: n :: ")" :: rest => (readBoolName n).map (fun i => (⟨i,false⟩,rest))
  | n :: rest => (readBoolName n).map (fun i => (⟨i,true⟩,rest))
  | [] => none

def readGuards : Nat → List String → Option (List Guard × List String)
  | 0, _ => none
  | _+1, "true" :: rest => some ([],rest)
  | fuel+1, "(" :: "and" :: ts => do
    let (x,t) ← readGuard ts
    let (xs,")" :: rest) ← readGuards fuel t | none
    some (x::xs,rest)
  | _+1, _ => none

def readRowContent (ts : List String) : Option (Row × List String) := do
  let (cs,t) ← readDot ts.length 0 ts
  let (b,")" :: rest) ← readNumeral t | none
  some (⟨cs,b⟩,rest)

def readAffineRows : Nat → List String → Option (List Row × List String)
  | 0, _ => none
  | _+1, "true" :: rest => some ([],rest)
  | fuel+1, "(" :: "and" :: "(" :: "<=" :: ts => do
    let (r,t) ← readRowContent ts
    let (rs,")" :: rest) ← readAffineRows fuel t | none
    some (r::rs,rest)
  | _+1, _ => none

def readBranch : List String → Option (Branch × List String)
  | "(" :: "and" :: ts => do
    let (gs,t) ← readGuards ts.length ts
    let (rs,")" :: rest) ← readAffineRows t.length t | none
    some (⟨gs,rs⟩,rest)
  | _ => none

def readChoices : Nat → List String → Option (List Branch × List String)
  | 0, _ => none
  | _+1, "false" :: ts => some ([],ts)
  | fuel+1, "(" :: "or" :: ts => do
    let (b,t) ← readBranch ts
    let (bs,")" :: rest) ← readChoices fuel t | none
    some (b::bs,rest)
  | _+1, _ => none

def readBody : Nat → List String → Option (List Row × List Branch)
  | 0, _ => none
  | fuel+1, "(" :: "assert" :: "(" :: "<=" :: ts => do
    let (r,")" :: t) ← readRowContent ts | none
    let (rs,bs) ← readBody fuel t
    some (r::rs,bs)
  | _+1, "(" :: "assert" :: ts => do
    let (bs,[")","(","check-sat",")"]) ← readChoices ts.length ts | none
    some ([],bs)
  | _+1, _ => none

def boolDecls : Nat → Nat → List String → Option (Nat × List String)
  | 0, _, _ => none
  | fuel+1, i, "(" :: "declare-const" :: n :: "Bool" :: ")" :: ts =>
    if readBoolName n = some i then boolDecls fuel (i+1) ts else none
  | _+1, i, ts => some (i,ts)

def readQuery (s : String) : Option Query := do
  let "(" :: "set-logic" :: "QF_LIA" :: ")" :: ts := lex s | none
  let (nb,t) ← boolDecls ts.length 0 ts
  let (ni,r) ← readDecls t.length 0 t
  let (rs,bs) ← readBody r.length r
  some ⟨nb,ni,rs,bs⟩

def fromBytes (raw : ByteArray) : Option Query := (String.fromUTF8? raw).bind readQuery

structure Model where
  boolValues : List Bool
  intValues : List Int
  branch : Nat
  deriving Repr, ToJson, FromJson

def Model.boolAt (m : Model) (i : Nat) : Bool := (m.boolValues[i]?).getD false
def Model.intAt (m : Model) : Nat → Int := valuation m.intValues

def Model.check (q : Query) (m : Model) : Bool :=
  match q.branches[m.branch]? with
  | none => false
  | some b =>
      (m.boolValues.length == q.bools) && (m.intValues.length == q.ints) &&
      q.shared.all (Row.check m.intAt) && b.rows.all (Row.check m.intAt) &&
      b.guards.all (Guard.check m.boolAt)

theorem modelSound (q : Query) (m : Model) (h : m.check q = true) :
    m.boolValues.length = q.bools ∧ m.intValues.length = q.ints ∧
      ∃ b, q.branches[m.branch]? = some b ∧ q.base.models m.intAt ∧ b.models m.boolAt m.intAt := by
  unfold Model.check at h
  cases hb : q.branches[m.branch]? with
  | none => simp [hb] at h
  | some b =>
    simp only [hb,Bool.and_eq_true,beq_iff_eq,List.all_eq_true,rowChecks,
      guardChecks] at h
    exact ⟨h.1.1.1.1,h.1.1.1.2,b,rfl,h.1.1.2,h.2,h.1.2⟩

inductive Evidence where
  | sat : Model → Evidence
  | unsat : List BranchProof → Evidence
  deriving Repr, ToJson, FromJson

structure Envelope where
  query : Query
  evidence : Evidence
  deriving Repr, ToJson, FromJson

def verify (q : Query) (e : Evidence) (raw : ByteArray) : Bool :=
  (raw == q.bytes) && q.scoped &&
  match e with
  | .sat m => m.check q
  | .unsat ps => cover q q.branches ps

def Verdict (q : Query) : Evidence → Prop
  | .sat m => m.boolValues.length = q.bools ∧ m.intValues.length = q.ints ∧ q.models m.boolAt m.intAt
  | .unsat ps => q.branches.length = ps.length ∧ ∀ v w, ¬ q.models v w

theorem verifySound (q : Query) (e : Evidence) (raw : ByteArray) (h : verify q e raw = true) :
    raw = q.bytes ∧ q.scoped = true ∧ Verdict q e := by
  cases e with
  | sat m =>
    have hh : (raw = q.bytes ∧ q.scoped = true) ∧ m.check q = true := by
      simpa [verify,Bool.and_eq_true] using h
    obtain ⟨hs,hi,b,hb,hm,hbm⟩ := modelSound q m hh.2
    exact ⟨hh.1.1,hh.1.2,hs,hi,hm,b,List.mem_of_getElem? hb,hbm⟩
  | unsat ps =>
    have hh : (raw = q.bytes ∧ q.scoped = true) ∧ cover q q.branches ps = true := by
      simpa [verify,Bool.and_eq_true] using h
    exact ⟨hh.1.1,hh.1.2,coverLengthExact q q.branches ps hh.2,coverSound q ps hh.2⟩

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

theorem fewerCannotVerify (e : Envelope) (ps : List BranchProof) (raw : ByteArray)
    (he : e.evidence = .unsat ps) (hshort : ps.length < e.query.branches.length) :
    verifyParsed e raw ≠ true := by
  intro h
  have hv := (parsedEvidenceSound e raw h).2.2.2
  rw [he] at hv
  rcases hv with ⟨hlen,_⟩
  omega

#print axioms branchSound
#print axioms coverLengthExact
#print axioms coverSound
#print axioms modelSound
#print axioms parsedEvidenceSound
#print axioms fewerCannotVerify

end UIF.Phase0CheckedChoiceSMT
