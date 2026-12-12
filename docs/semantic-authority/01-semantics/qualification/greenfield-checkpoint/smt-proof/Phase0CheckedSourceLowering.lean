import Phase0CheckedBoolSMT
import E67GroundedEncodingAudit
import SEM005FixedViewAuditControls
import OrganisationalBridgeWitness

namespace UIF.Phase0CheckedSourceLowering
open UIF.Phase0CheckedBoolSMT
open UIF.E67TemporalLineage (View Stamp visible)
open UIF.LogicalWarrant (Polarity supports qualifiesValue)
open UIF.E67GroundedEncodingAudit (Expr)

def bIf (c a b : B) : B := .disj (.conj c a) (.conj (.neg c) b)
def bEq (a b : B) : B := bIf a b (.neg b)
def bImp (a b : B) : B := .disj (.neg a) b

theorem bIfCorrect (v : Nat → Bool) (c a b : B) :
    (bIf c a b).den v = (if c.den v then a.den v else b.den v) := by
  cases h : c.den v <;> simp [bIf,B.den,h]

theorem bEqCorrect (v : Nat → Bool) (a b : B) :
    (bEq a b).den v = (a.den v == b.den v) := by
  rw [bEq,bIfCorrect]
  cases a.den v <;> simp [B.den]

def ground : Expr .bool → B
  | .boolean b => .lit b
  | .chooseBool c a b => bIf (ground c) (ground a) (ground b)
  | .eqInt a b => .lit (UIF.E67GroundedEncodingAudit.eval a == UIF.E67GroundedEncodingAudit.eval b)
  | .leInt a b => .lit (decide (UIF.E67GroundedEncodingAudit.eval a ≤ UIF.E67GroundedEncodingAudit.eval b))
  | .eqBool a b => bEq (ground a) (ground b)
  | .and a b => .conj (ground a) (ground b)
  | .or a b => .disj (ground a) (ground b)
  | .not a => .neg (ground a)
  | .impl a b => bImp (ground a) (ground b)

theorem groundCorrect (v : Nat → Bool) :
    (f : Expr .bool) → (ground f).den v = UIF.E67GroundedEncodingAudit.eval f
  | .boolean _ => by simp [ground,B.den,UIF.E67GroundedEncodingAudit.eval]
  | .eqInt _ _ => by simp [ground,B.den,UIF.E67GroundedEncodingAudit.eval]
  | .leInt _ _ => by simp [ground,B.den,UIF.E67GroundedEncodingAudit.eval]
  | .chooseBool c a b => by
    simp [ground,bIfCorrect,groundCorrect v c,groundCorrect v a,groundCorrect v b,
      UIF.E67GroundedEncodingAudit.eval]
  | .eqBool a b => by
    simp [ground,bEqCorrect,groundCorrect v a,groundCorrect v b,UIF.E67GroundedEncodingAudit.eval]
  | .and a b => by simp [ground,B.den,groundCorrect v a,groundCorrect v b,UIF.E67GroundedEncodingAudit.eval]
  | .or a b => by simp [ground,B.den,groundCorrect v a,groundCorrect v b,UIF.E67GroundedEncodingAudit.eval]
  | .not a => by simp [ground,B.den,groundCorrect v a,UIF.E67GroundedEncodingAudit.eval]
  | .impl a b => by
    simp [ground,bImp,B.den,groundCorrect v a,groundCorrect v b,UIF.E67GroundedEncodingAudit.eval]

theorem groundScoped (n : Nat) :
    (f : Expr .bool) → (ground f).scoped n = true
  | .boolean _ => by simp [ground,B.scoped]
  | .eqInt _ _ => by simp [ground,B.scoped]
  | .leInt _ _ => by simp [ground,B.scoped]
  | .chooseBool c a b => by
    simp [ground,bIf,B.scoped,groundScoped n c,groundScoped n a,groundScoped n b]
  | .eqBool a b => by
    simp [ground,bEq,bIf,B.scoped,groundScoped n a,groundScoped n b]
  | .and a b => by simp [ground,B.scoped,groundScoped n a,groundScoped n b]
  | .or a b => by simp [ground,B.scoped,groundScoped n a,groundScoped n b]
  | .not a => by simp [ground,B.scoped,groundScoped n a]
  | .impl a b => by simp [ground,bImp,B.scoped,groundScoped n a,groundScoped n b]

def selectPolarity (v : Nat → Bool) : List (Nat × Polarity) → List Polarity
  | [] => []
  | (i,p) :: xs => if v i then p :: selectPolarity v xs else selectPolarity v xs

def hasPolarity (p : Polarity) : List (Nat × Polarity) → B
  | [] => .lit false
  | (i,r) :: xs => if p = r then .disj (.bit i) (hasPolarity p xs) else hasPolarity p xs

theorem polarityMembership (v : Nat → Bool) (p : Polarity) (xs : List (Nat × Polarity)) :
    (hasPolarity p xs).den v = true ↔ p ∈ selectPolarity v xs := by
  induction xs with
  | nil => simp [hasPolarity,selectPolarity,B.den]
  | cons a xs ih =>
    rcases a with ⟨i,r⟩
    by_cases hp : p = r
    · subst r
      cases h : v i <;> simp [selectPolarity,hasPolarity,h,B.den,ih]
    · cases h : v i <;> simp [selectPolarity,hasPolarity,hp,h,ih]

def sem005 (completionBit : Nat) (xs : List (Nat × Polarity)) : B :=
  .conj (.bit completionBit)
    (.conj (hasPolarity .positive xs) (.neg (hasPolarity .negative xs)))

theorem semanticSEM005Gate (v : Nat → Bool) (c : Nat) (xs : List (Nat × Polarity)) :
    (sem005 c xs).den v = qualifiesValue (supports (v c) (selectPolarity v xs)) := by
  apply Bool.eq_iff_iff.mpr
  rw [UIF.LogicalWarrant.qualifyExactly]
  have hNeg : (hasPolarity .negative xs).den v = false ↔ .negative ∉ selectPolarity v xs := by
    rw [← polarityMembership]
    cases (hasPolarity .negative xs).den v <;> simp
  simp [sem005,B.den, Bool.and_eq_true, polarityMembership, hNeg]

def lowerVisible (v : View) (s : Stamp) : B :=
  .conj (.lit (decide (s.journal = v.journal)))
    (.conj (.lit (decide (s.sequence ≤ v.watermark))) (.lit (decide (s.recordedAt ≤ v.knownAt))))

theorem visibilityTarget (w : Nat → Bool) (v : View) (s : Stamp) :
    (lowerVisible v s).den w = true ↔ visible v s := by
  simp [lowerVisible,B.den,visible,Bool.and_eq_true]

def visibleRows (v : View) (xs : List (Nat × Polarity × Stamp)) : List (Nat × Polarity) :=
  xs.filterMap (fun (i,p,s) => if (lowerVisible v s).den (fun _ => false) then some (i,p) else none)

noncomputable def visibleSourceRows (v : View) (xs : List (Nat × Polarity × Stamp)) :
    List (Nat × Polarity) := by
  classical
  exact xs.filterMap (fun (i,p,s) => if visible v s then some (i,p) else none)

theorem visibilitySelection (v : View) (xs : List (Nat × Polarity × Stamp)) :
    visibleRows v xs = visibleSourceRows v xs := by
  classical
  unfold visibleRows visibleSourceRows
  congr
  funext row
  rcases row with ⟨i,p,s⟩
  simp [visibilityTarget]

theorem semanticVisibleSEM005 (w : Nat → Bool) (c : Nat) (v : View)
    (xs : List (Nat × Polarity × Stamp)) :
    (sem005 c (visibleRows v xs)).den w =
      qualifiesValue (supports (w c) (selectPolarity w (visibleSourceRows v xs))) := by
  rw [semanticSEM005Gate,visibilitySelection]

theorem c06BoundedTarget (v : Nat → Bool) (cap : Nat)
    (rel : UIF.E67RelationPopulation.RelationRow)
    (ps : List UIF.E67RelationPopulation.ResolvedParticipant)
    (er rs : List UIF.E67RelationPopulation.RoleDecl)
    (eb bs : List UIF.E67RelationPopulation.Binding) :
    (ground (UIF.E67GroundedEncodingAudit.fBounded cap rel ps er rs eb bs)).den v = true ↔
      (∀ b ∈ eb ++ bs, ∀ n, b.position = some n → n ≤ cap) ∧
      UIF.E67RelationPopulation.qualified rel ps er rs eb bs := by
  rw [groundCorrect]
  exact UIF.E67GroundedEncodingAudit.groundedBoundedQualification cap rel ps er rs eb bs

#print axioms groundCorrect
#print axioms groundScoped
#print axioms polarityMembership
#print axioms semanticSEM005Gate
#print axioms visibilityTarget
#print axioms visibilitySelection
#print axioms semanticVisibleSEM005
#print axioms c06BoundedTarget

end UIF.Phase0CheckedSourceLowering
