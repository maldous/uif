import SharedDenotation

/- Exact structural variant normalization for the pinned abstract Expression
   carrier in the handled fragment. These field objects are after independent
   JSON format handling, not the proprietary/wire syntax of a runtime. -/
set_option warningAsError true
namespace UIF.SharedDenotation.AbstractFields
open UIF.StrictComposition (Key Language)
open UIF.SharedDenotation

mutual
inductive Expr where
  | fields (kind : String) (resultDomain : Key) (language : Language)
      (literal : Option Val) (variableName : Option String) (operator : Option String)
      (operands : ExprList) (nonFragmentFields : List String)
inductive ExprList where
  | nil
  | cons (head : Expr) (tail : ExprList)
end

mutual
def flatten : Raw → Expr
  | .literal l d v => .fields "literal" d l (some v) none none .nil []
  | .variable l d n => .fields "variable" d l none (some n) none .nil []
  | .apply l d o args => .fields "apply" d l none none (some o) (flattenList args) []
def flattenList : RawArgs → ExprList
  | .nil => .nil
  | .cons r rs => .cons (flatten r) (flattenList rs)
end

structure Encoded (e : Expr) where
  raw : Raw
  exact : flatten raw=e

structure EncodedList (e : ExprList) where
  raw : RawArgs
  exact : flattenList raw=e

mutual
def normalize : (e : Expr) → Option (Encoded e)
  | .fields kind d l (some v) none none .nil [] =>
    if h : kind="literal" then
      some ⟨.literal l d v,by simp [flatten,h]⟩ else none
  | .fields kind d l none (some n) none .nil [] =>
    if h : kind="variable" then
      some ⟨.variable l d n,by simp [flatten,h]⟩ else none
  | .fields kind d l none none (some o) ops [] =>
    if h : kind="apply" then
      match normalizeList ops with
      | some xs => some ⟨.apply l d o xs.raw,by simp [flatten,xs.exact,h]⟩
      | none => none
    else none
  | _ => none
def normalizeList : (es : ExprList) → Option (EncodedList es)
  | .nil => some ⟨.nil,rfl⟩
  | .cons head tail =>
    match normalize head, normalizeList tail with
    | some h,some t => some ⟨.cons h.raw t.raw,by simp [flattenList,h.exact,t.exact]⟩
    | _,_ => none
end

theorem exactFieldGuardRejectsExtraneousMember (kind : String) (d : Key) (l : Language)
    (v : Option Val) (n o : Option String) (xs : ExprList) (extra : String) (more : List String) :
    (normalize (.fields kind d l v n o xs (extra::more))).isNone=true := by
  cases v <;> cases n <;> cases o <;> cases xs <;> rfl

structure RootExpression where
  fields : Expr
  parameters : List Declaration

structure Checked (p : Profile) (tree : RootExpression) where
  raw : Raw
  shapeExact : flatten raw=tree.fields
  checked : Certified p tree.parameters raw

def decodeFields (p : Profile) (tree : RootExpression) : Option (Checked p tree) := do
  let r ← normalize tree.fields
  let c ← decode p tree.parameters r.raw
  return ⟨r.raw,r.exact,c⟩

def publicExpression (p : Profile) (f : Frame) (tree : RootExpression) : Option Val :=
  (decodeFields p tree).map (fun c => runClosedPlan p tree.parameters f c.checked.plan)

theorem acceptedAbstractFieldsStayExact (p : Profile) (tree : RootExpression)
    (c : Checked p tree) (_h : decodeFields p tree = some c) :
    flatten (reify c.checked.plan)=tree.fields := by
  rw [c.checked.preservesSource,c.shapeExact]

theorem acceptedFieldEvaluationPreservesOneDenotation (p : Profile) (tree : RootExpression)
    (f : Frame) (c : Checked p tree) (h : decodeFields p tree = some c) :
    publicExpression p f tree = some (runClosedRaw p tree.parameters f c.raw) := by
  simp [publicExpression,h,certifiedEvaluationIsOneDenotation c.checked f]

#print axioms normalize
#print axioms normalizeList
#print axioms exactFieldGuardRejectsExtraneousMember
#print axioms acceptedAbstractFieldsStayExact
#print axioms acceptedFieldEvaluationPreservesOneDenotation
end UIF.SharedDenotation.AbstractFields

