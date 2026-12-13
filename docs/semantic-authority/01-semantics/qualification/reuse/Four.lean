import ValueInference

/- The B4 matrix in Shramko & Wansing, Truth Values, SEP Summer 2026 §2.2.
   https://plato.stanford.edu/archives/sum2026/entries/truth-values/
   Compare completed truth values. Omitted evidence is outside this algebra. -/
namespace UIF.Four
open UIF.ValueInference
inductive Truth where
  | t | b | n | f
  deriving DecidableEq
open Truth
def neg : Truth → Truth
  | t => f | f => t | x => x
def meet : Truth → Truth → Truth
  | t, x | x, t => x
  | b, b => b
  | n, n => n
  | _, _ => f
def join : Truth → Truth → Truth
  | f, x | x, f => x
  | b, b => b
  | n, n => n
  | _, _ => t
def designated : Truth → Bool
  | t | b => true
  | _ => false
def enc : Truth → Support
  | t => ⟨true,false⟩
  | b => ⟨true,true⟩
  | n => ⟨false,false⟩
  | f => ⟨false,true⟩
def dec : Support → Truth
  | ⟨true,false⟩ => t
  | ⟨true,true⟩ => b
  | ⟨false,false⟩ => n
  | ⟨false,true⟩ => f
theorem leftInv (x : Truth) : dec (enc x) = x := by cases x <;> rfl
theorem rightInv (s : Support) : enc (dec s) = s := by
  rcases s with ⟨p,m⟩
  cases p <;> cases m <;> rfl
theorem complement (x : Truth) : enc (neg x) = supportNot (enc x) := by cases x <;> rfl
theorem conjunction (x y : Truth) : enc (meet x y) = supportAnd (enc x) (enc y) := by
  cases x <;> cases y <;> rfl
theorem disjunction (x y : Truth) : enc (join x y) = supportOr (enc x) (enc y) := by
  cases x <;> cases y <;> rfl
theorem admission (x : Truth) :
    qualifies (enc x) = (designated x && !designated (neg x)) := by cases x <;> rfl
theorem conflictWitness : designated b = true ∧ qualifies (enc b) = false := ⟨rfl,rfl⟩
theorem unsafeRecursion : knowledgeLE (enc t) (enc b) ∧
    qualifies (enc t) = true ∧ qualifies (enc b) = false :=
  ⟨⟨fun _ => rfl, fun _ => rfl⟩,rfl,rfl⟩
def infoJoin : Truth → Truth → Truth
  | n, x | x, n => x
  | t, t => t
  | f, f => f
  | _, _ => b
theorem accumulation (x y : Truth) : enc (infoJoin x y) = knowledgeJoin (enc x) (enc y) := by
  cases x <;> cases y <;> rfl
theorem order (x y : Truth) : infoJoin x y = y ↔ knowledgeLE (enc x) (enc y) := by
  cases x <;> cases y <;> simp [infoJoin, knowledgeLE, enc]
inductive Expr where
  | atom (i : Nat)
  | inv (x : Expr)
  | both (x y : Expr)
  | either (x y : Expr)
def source (v : Nat → Truth) : Expr → Truth
  | .atom i => v i
  | .inv x => neg (source v x)
  | .both x y => meet (source v x) (source v y)
  | .either x y => join (source v x) (source v y)
def target (v : Nat → Support) : Expr → Support
  | .atom i => v i
  | .inv x => supportNot (target v x)
  | .both x y => supportAnd (target v x) (target v y)
  | .either x y => supportOr (target v x) (target v y)
theorem preservation (v : Nat → Truth) (e : Expr) :
    enc (source v e) = target (enc ∘ v) e := by
  induction e <;> simp_all [source,target,complement,conjunction,disjunction]
theorem reflection (v : Nat → Support) (e : Expr) :
    dec (target v e) = source (dec ∘ v) e := by
  have h := preservation (dec ∘ v) e
  have eq : enc ∘ dec ∘ v = v := funext (fun i => rightInv (v i))
  rw [eq] at h
  rw [← h, leftInv]
theorem allValues (xs : List Truth) :
    enc (xs.foldr meet t) = (xs.map enc).foldr supportAnd ⟨true,false⟩ := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp only [List.foldr_cons, List.map_cons, conjunction, ih]
theorem anyValue (xs : List Truth) :
    enc (xs.foldr join f) = (xs.map enc).foldr supportOr ⟨false,true⟩ := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp only [List.foldr_cons, List.map_cons, disjunction, ih]
-- Independent queries for both polarities distinguish every completed value.
theorem distinguish (x y : Truth)
    (hp : designated x = designated y)
    (hn : designated (neg x) = designated (neg y)) : x = y := by
  cases x <;> cases y <;> simp [designated, neg] at *
theorem losslessRequiresInjection {α : Type} (code : Truth → α) (pos negated : α → Bool)
    (hp : ∀ x, pos (code x) = designated x)
    (hn : ∀ x, negated (code x) = designated (neg x)) :
    ∀ x y, code x = code y → x = y := by
  intro x y h
  apply distinguish
  · rw [← hp x, ← hp y, h]
  · rw [← hn x, ← hn y, h]
#print axioms allValues
#print axioms anyValue
#print axioms distinguish
#print axioms losslessRequiresInjection
#print axioms leftInv
#print axioms rightInv
#print axioms complement
#print axioms conjunction
#print axioms disjunction
#print axioms admission
#print axioms conflictWitness
#print axioms unsafeRecursion
#print axioms order
#print axioms accumulation
#print axioms preservation
#print axioms reflection
end UIF.Four
