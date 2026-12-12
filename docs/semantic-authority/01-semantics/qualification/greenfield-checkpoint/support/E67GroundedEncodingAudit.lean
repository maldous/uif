import E67RelationPopulation

/- Detached, ground expression semantics. This module does not translate
   the Python source, check SMT-LIB serialization, or validate certificates. -/
namespace UIF.E67GroundedEncodingAudit

open UIF.E67ReferenceDenotation (Subject Exact)
open UIF.E67RelationPopulation (RoleDecl Binding RelationRow ResolvedParticipant
  roleRows roleRowsExact participantConforms belongs roleOK qualified)

inductive SortTag where | int | bool
inductive Expr : SortTag → Type where
  | integer : Int → Expr .int
  | boolean : Bool → Expr .bool
  | plus : Expr .int → Expr .int → Expr .int
  | chooseInt : Expr .bool → Expr .int → Expr .int → Expr .int
  | chooseBool : Expr .bool → Expr .bool → Expr .bool → Expr .bool
  | eqInt : Expr .int → Expr .int → Expr .bool
  | leInt : Expr .int → Expr .int → Expr .bool
  | eqBool : Expr .bool → Expr .bool → Expr .bool
  | and : Expr .bool → Expr .bool → Expr .bool
  | or : Expr .bool → Expr .bool → Expr .bool
  | not : Expr .bool → Expr .bool
  | impl : Expr .bool → Expr .bool → Expr .bool

abbrev Carrier : SortTag → Type
  | .int => Int
  | .bool => Bool

def eval : {s : SortTag} → Expr s → Carrier s
  | _, .integer n => n
  | _, .boolean b => b
  | _, .plus a b => eval a + eval b
  | _, .chooseInt c a b => if eval c then eval a else eval b
  | _, .chooseBool c a b => if eval c then eval a else eval b
  | _, .eqInt a b => eval a == eval b
  | _, .leInt a b => decide (eval a ≤ eval b)
  | _, .eqBool a b => eval a == eval b
  | _, .and a b => eval a && eval b
  | _, .or a b => eval a || eval b
  | _, .not a => !(eval a)
  | _, .impl a b => !(eval a) || eval b

abbrev F := Expr .bool
abbrev Z := Expr .int
def holds (f : F) : Prop := eval f = true
def int (n : Int) : Z := .integer n
def bool (x : Bool) : F := .boolean x

theorem hBool (b : Bool) : holds (bool b) ↔ b = true := Iff.rfl
theorem hAnd (a b : F) : holds (.and a b) ↔ holds a ∧ holds b := by
  simp [holds, eval]
theorem hOr (a b : F) : holds (.or a b) ↔ holds a ∨ holds b := by
  simp [holds, eval]
theorem hNot (a : F) : holds (.not a) ↔ ¬ holds a := by
  simp [holds, eval]
theorem hImpl (a b : F) : holds (.impl a b) ↔ (holds a → holds b) := by
  rw [show holds (.impl a b) = holds (.or (.not a) b) from rfl, hOr, hNot]
  by_cases h : holds a <;> simp [h]
theorem hEq (a b : Z) : holds (.eqInt a b) ↔ eval a = eval b := by
  simp [holds, eval, Carrier]
theorem hLe (a b : Z) : holds (.leInt a b) ↔ eval a ≤ eval b := by
  simp [holds, eval]
theorem hEqBool (a b : F) : holds (.eqBool a b) ↔ eval a = eval b := by
  simp [holds, eval, Carrier]
theorem hChoose (c : Bool) (a b : F) :
    holds (.chooseBool (bool c) a b) ↔ if c then holds a else holds b := by
  cases c <;> simp [holds, eval, bool]

def all (f : α → F) : List α → F
  | [] => bool true
  | x :: xs => .and (f x) (all f xs)

def any (f : α → F) : List α → F
  | [] => bool false
  | x :: xs => .or (f x) (any f xs)

def pair (f : α → α → F) : List α → F
  | [] => bool true
  | x :: xs => .and (all (f x) xs) (pair f xs)

def tally (f : α → F) : List α → Z
  | [] => int 0
  | x :: xs => .plus (.chooseInt (f x) (int 1) (int 0)) (tally f xs)

theorem hAll (f : α → F) (xs : List α) : holds (all f xs) ↔ ∀ x ∈ xs, holds (f x) := by
  induction xs with
  | nil => simp [all, hBool]
  | cons x xs ih => simp [all, hAnd, ih]

theorem hAny (f : α → F) (xs : List α) : holds (any f xs) ↔ ∃ x ∈ xs, holds (f x) := by
  induction xs with
  | nil => simp [any, hBool]
  | cons x xs ih => simp [any, hOr, ih]

theorem hPair (f : α → α → F) (xs : List α) :
    holds (pair f xs) ↔ xs.Pairwise (fun a b => holds (f a b)) := by
  induction xs with
  | nil => simp [pair, hBool]
  | cons x xs ih => simp [pair, hAnd, ih, hAll, List.pairwise_cons]

theorem evalInt (x : Int) : eval (int x) = x := rfl
theorem evalBool (x : Bool) : eval (bool x) = x := rfl

theorem tallyEval (f : α → F) (xs : List α) :
    eval (tally f xs) = Int.ofNat (xs.countP (fun x => eval (f x))) := by
  induction xs with
  | nil => rfl
  | cons x xs ih =>
    change (if eval (f x) then (1 : Int) else 0) + eval (tally f xs) = _
    rw [ih, List.countP_cons]
    cases eval (f x) <;> simp [Int.add_comm]

theorem tallyFilter (f : α → F) (ys : List α) (p : α → Bool)
    (h : ∀ a, holds (f a) ↔ p a = true) :
    eval (tally f ys) = Int.ofNat (ys.filter p).length := by
  have hh : List.countP (fun a => eval (f a)) ys = List.countP p ys :=
    List.countP_congr (fun a _ => h a)
  rw [tallyEval, hh, List.countP_eq_length_filter]

def subjectEq (a b : Subject) : F :=
  .and (.eqInt (int a.namespaceId) (int b.namespaceId))
  (.and (.eqInt (int a.kind) (int b.kind)) (.eqInt (int a.logicalId) (int b.logicalId)))
def exactEq (a b : Exact) : F :=
  .and (subjectEq a.subject b.subject) (.eqInt (int a.revision) (int b.revision))

theorem hSubjectEq (a b : Subject) : holds (subjectEq a b) ↔ a = b := by
  cases a; cases b
  simp [subjectEq, hAnd, hEq, evalInt, Int.ofNat_inj]
theorem hExactEq (a b : Exact) : holds (exactEq a b) ↔ a = b := by
  cases a; cases b
  simp [exactEq, hAnd, hSubjectEq, hEq, evalInt, Int.ofNat_inj]

def optCode : Option Nat → Int
  | none => -1
  | some n => Int.ofNat n

theorem optMissing (x : Option Nat) : optCode x = -1 ↔ x = none := by
  cases x with
  | none => simp [optCode]
  | some n =>
    have h : (0 : Int) ≤ (n : Int) := Int.natCast_nonneg n
    simp only [optCode, Option.some_ne_none, iff_false]
    change (n : Int) ≠ -1
    intro hbad
    rw [hbad] at h
    omega

theorem optPresent (x : Option Nat) : (0 : Int) ≤ optCode x ↔ x ≠ none := by
  cases x with
  | none => simp [optCode]
  | some n => simp [optCode]

theorem optInjective (x y : Option Nat) : optCode x = optCode y ↔ x = y := by
  cases x with
  | none =>
    change (-1 : Int) = optCode y ↔ none = y
    exact eq_comm.trans ((optMissing y).trans eq_comm)
  | some x =>
    cases y with
    | none => exact optMissing (some x)
    | some y => simpa [optCode] using (Int.ofNat_inj (m := x) (n := y))

def roleEq (a b : RoleDecl) : F :=
  .and (exactEq a.identity b.identity)
  (.and (exactEq a.owner b.owner)
  (.and (exactEq a.participantType b.participantType)
  (.and (.eqInt (int a.minimum) (int b.minimum))
  (.and (.eqInt (int (optCode a.maximum)) (int (optCode b.maximum)))
  (.and (.eqBool (bool a.ordered) (bool b.ordered))
  (.and (.eqBool (bool a.distinct) (bool b.distinct))
        (exactEq a.referenceContract b.referenceContract)))))))

def bindingEq (a b : Binding) : F :=
  .and (exactEq a.identity b.identity)
  (.and (exactEq a.owner b.owner)
  (.and (exactEq a.role b.role)
  (.and (exactEq a.participant b.participant)
        (.eqInt (int (optCode a.position)) (int (optCode b.position))))))

theorem hRoleEq (a b : RoleDecl) : holds (roleEq a b) ↔ a = b := by
  cases a; cases b
  simp [roleEq, hAnd, hExactEq, hEq, evalInt, Int.ofNat_inj, optInjective, hEqBool, evalBool]

theorem hBindingEq (a b : Binding) : holds (bindingEq a b) ↔ a = b := by
  cases a; cases b
  simp [bindingEq, hAnd, hExactEq, hEq, evalInt, optInjective]

def bag (m : α → α → F) (xs ys : List α) : F :=
  .and (.eqInt (int xs.length) (int ys.length))
  (all (fun a => .eqInt (tally (m a) xs) (tally (m a) ys)) (xs ++ ys))

theorem tallyCount [BEq α] [LawfulBEq α] (m : α → α → F)
    (hm : ∀ a b, holds (m a b) ↔ a = b) (a : α) (xs : List α) :
    eval (tally (m a) xs) = Int.ofNat (xs.count a) := by
  rw [tallyEval, List.count_eq_countP]
  have h : List.countP (fun x => eval (m a x)) xs = List.countP (fun x => x == a) xs :=
    List.countP_congr (fun x _ => (hm a x).trans (eq_comm.trans beq_iff_eq.symm))
  rw [h]

theorem hBag [BEq α] [LawfulBEq α] (m : α → α → F)
    (hm : ∀ a b, holds (m a b) ↔ a = b) (xs ys : List α) :
    holds (bag m xs ys) ↔ xs.Perm ys := by
  simp only [bag, hAnd, hEq, hAll, evalInt, Int.ofNat_inj, tallyCount m hm]
  constructor
  · intro h
    apply List.perm_iff_count.mpr
    intro a
    by_cases ha : a ∈ xs ++ ys
    · exact Int.ofNat_inj.mp (h.2 a ha)
    · rw [List.count_eq_zero_of_not_mem (fun hb => ha (List.mem_append.mpr (Or.inl hb))),
          List.count_eq_zero_of_not_mem (fun hb => ha (List.mem_append.mpr (Or.inr hb)))]
  · intro h
    exact ⟨h.length_eq, fun a _ => congrArg Int.ofNat (h.count_eq a)⟩

def fNodup (p : α → Exact) (xs : List α) : F :=
  pair (fun x y => .not (exactEq (p x) (p y))) xs

theorem hNodup (p : α → Exact) (xs : List α) :
    holds (fNodup p xs) ↔ (xs.map p).Nodup := by
  simp [fNodup, hPair, List.nodup_iff_pairwise_ne, List.pairwise_map, hNot, hExactEq]

def conforms (ps : List ResolvedParticipant) (b : Binding) (r : RoleDecl) : F :=
  any (fun p => .and (exactEq p.identity b.participant)
    (any (fun t => exactEq r.participantType t) p.types)) ps

theorem hConforms (ps : List ResolvedParticipant) (b : Binding) (r : RoleDecl) :
    holds (conforms ps b r) ↔ participantConforms ps b r := by
  simp [conforms, participantConforms, hAny, hAnd, hExactEq]

def fBelongs (rel : RelationRow) (ps : List ResolvedParticipant)
    (rs : List RoleDecl) (b : Binding) : F :=
  .and (exactEq b.owner rel.identity)
    (any (fun r => .and (exactEq r.identity b.role)
      (.and (exactEq r.owner rel.relationType) (conforms ps b r))) rs)

theorem hBelongs (rel : RelationRow) (ps : List ResolvedParticipant)
    (rs : List RoleDecl) (b : Binding) :
    holds (fBelongs rel ps rs b) ↔ belongs rel ps rs b := by
  simp [fBelongs, belongs, hAny, hAnd, hExactEq, hConforms]

def matchRole (r : RoleDecl) (b : Binding) : F := exactEq b.role r.identity
theorem hMatches (r : RoleDecl) (b : Binding) :
    holds (matchRole r b) ↔ b.role = r.identity := by
  simp [matchRole, hExactEq]

def card (r : RoleDecl) (xs : List Binding) : Z := tally (matchRole r) xs
theorem cardEval (r : RoleDecl) (xs : List Binding) :
    eval (card r xs) = Int.ofNat (roleRows r xs).length := by
  apply tallyFilter
  intro b
  rw [hMatches, decide_eq_true_eq]

def guardRows (r : RoleDecl) (fs : Binding → F) (bs : List Binding) : F :=
  all (fun b => .impl (matchRole r b) (fs b)) bs

theorem hGuardRows (r : RoleDecl) (fs : Binding → F) (bs : List Binding) :
    holds (guardRows r fs bs) ↔ ∀ b ∈ roleRows r bs, holds (fs b) := by
  simp only [guardRows, hAll, hImpl, hMatches, roleRowsExact]
  exact ⟨fun h b hb => h b hb.1 hb.2, fun h b hb hi => h b ⟨hb,hi⟩⟩

def pairGuard (r : RoleDecl) (bs : List Binding) (c : Bool) (f : Binding → Binding → F) : F :=
  pair (fun b d => .impl (matchRole r b) (.impl (matchRole r d) (.impl (bool c) (f b d)))) bs

theorem hGuardPair (r : RoleDecl) (bs : List Binding) (c : Bool) (f : Binding → Binding → F) :
    holds (pairGuard r bs c f) ↔ (c = true →
      (roleRows r bs).Pairwise (fun a b => holds (f a b))) := by
  cases c with
  | false =>
    simp only [pairGuard, hPair, hImpl, hMatches, hBool, Bool.false_eq_true, false_implies, implies_true]
    induction bs with
    | nil => simp
    | cons b bs ih => simp [List.pairwise_cons, ih]
  | true =>
    simp only [pairGuard, hPair, hImpl, hMatches, hBool, true_implies]
    rw [roleRows, List.pairwise_filter]
    simp only [decide_eq_true_eq]

def maxOk (r : RoleDecl) (bs : List Binding) : F :=
  .or (.eqInt (int (optCode r.maximum)) (int (-1)))
    (.leInt (card r bs) (int (optCode r.maximum)))

theorem hMaxOk (r : RoleDecl) (bs : List Binding) :
    holds (maxOk r bs) ↔ ∀ n, r.maximum = some n → (roleRows r bs).length ≤ n := by
  cases h : r.maximum <;> simp [maxOk, hOr, hEq, hLe, h, evalInt, cardEval, optCode, Int.ofNat_le]

def fPositions (r : RoleDecl) (bs : List Binding) : F :=
  .and (guardRows r (fun b =>
     .chooseBool (bool r.ordered) (.leInt (int 0) (int (optCode b.position)))
                                 (.eqInt (int (optCode b.position)) (int (-1)))) bs)
  (pairGuard r bs r.ordered (fun b c => .not (.eqInt (int (optCode b.position))
                                                      (int (optCode c.position)))))

theorem hPositions (r : RoleDecl) (bs : List Binding) :
    holds (fPositions r bs) ↔
      (if r.ordered then (∀ b, b ∈ roleRows r bs → b.position ≠ none) ∧
        ((roleRows r bs).map Binding.position).Nodup
       else ∀ b, b ∈ roleRows r bs → b.position = none) := by
  simp only [fPositions, hAnd, hGuardRows, hChoose, hLe, evalInt, hEq, optPresent,
    optMissing, hGuardPair, hNot, optInjective, List.nodup_iff_pairwise_ne, List.pairwise_map]
  cases r.ordered <;> simp

def fRoleOK (r : RoleDecl) (bs : List Binding) : F :=
  .and (.leInt (int r.minimum) (card r bs))
  (.and (maxOk r bs) (.and (fPositions r bs)
    (pairGuard r bs r.distinct (fun a b => .not (subjectEq a.participant.subject b.participant.subject)))))

theorem hRoleOK (r : RoleDecl) (bs : List Binding) :
    holds (fRoleOK r bs) ↔ roleOK r bs := by
  simp [fRoleOK, roleOK, hAnd, hLe, evalInt, cardEval, Int.ofNat_le, hMaxOk, hPositions,
    hGuardPair, hNot, hSubjectEq, List.nodup_iff_pairwise_ne, List.pairwise_map]

def fQual (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) : F :=
  .and (bag roleEq rs er) (.and (bag bindingEq bs eb)
  (.and (fNodup RoleDecl.identity rs) (.and (fNodup Binding.identity bs)
  (.and (fNodup ResolvedParticipant.identity ps)
  (.and (.leInt (int 2) (int rs.length)) (.and (.leInt (int 2) (int bs.length))
  (.and (all (fun r => exactEq r.owner rel.relationType) rs)
  (.and (all (fBelongs rel ps rs) bs) (all (fun r => fRoleOK r bs) rs)))))))))

theorem groundedQualification (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) :
    holds (fQual rel ps er rs eb bs) ↔ qualified rel ps er rs eb bs := by
  have hCast2 (n : Nat) : (2 : Int) ≤ (n : Int) ↔ 2 ≤ n := Int.ofNat_le
  simp only [fQual, qualified, hAnd, hBag roleEq hRoleEq, hBag bindingEq hBindingEq, hNodup,
     hLe, evalInt, hCast2, hAll, hExactEq, hBelongs, hRoleOK]

def capOK (cap : Nat) (b : Binding) : F :=
  .and (.leInt (int (-1)) (int (optCode b.position)))
       (.leInt (int (optCode b.position)) (int cap))

theorem capOKIff (cap : Nat) (b : Binding) :
    holds (capOK cap b) ↔ ∀ n, b.position = some n → n ≤ cap := by
  cases h : b.position <;> simp [capOK, hAnd, hLe, evalInt, optCode, Int.ofNat_le, h]
  all_goals omega

def fBounded (cap : Nat) (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) : F :=
  .and (all (capOK cap) (eb ++ bs)) (fQual rel ps er rs eb bs)

theorem groundedBoundedQualification (cap : Nat) (rel : RelationRow)
    (ps : List ResolvedParticipant) (er rs : List RoleDecl) (eb bs : List Binding) :
    holds (fBounded cap rel ps er rs eb bs) ↔
      (∀ b ∈ eb ++ bs, ∀ n, b.position = some n → n ≤ cap) ∧ qualified rel ps er rs eb bs := by
  simp [fBounded, hAnd, hAll, capOKIff, groundedQualification]

#print axioms tallyFilter
#print axioms hBag
#print axioms hGuardPair
#print axioms hRoleOK
#print axioms groundedQualification
#print axioms groundedBoundedQualification

end UIF.E67GroundedEncodingAudit
