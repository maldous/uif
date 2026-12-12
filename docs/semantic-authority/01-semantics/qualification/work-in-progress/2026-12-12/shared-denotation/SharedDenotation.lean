import StrictComposition

/- Greenfield one-denotation bridge for abstract RC4.2 actual Expression keys
   and variants in a selected language. Blank out-of-scope AST fields have
   already been checked before entering Raw. Exact language/type declarations
   are inputs; no derivation of authentication or full package conformance. -/
set_option warningAsError true
namespace UIF.SharedDenotation
open UIF.StrictComposition (Key Language Status unique uniqueIff strict)
open UIF.GreenArithmetic (Arith Comparison RoundMode exact cmp roundTick boundedGrid)

inductive Grade where
  | integer | decimal | boolean | support | statusEnum
  deriving DecidableEq, Repr

inductive Payload where
  | integer (i : Int) | decimal (q : Rat) | boolean (b : Bool)
  | support (p n : Bool) | statusEnum (s : Status)
  deriving DecidableEq

structure Val where
  domain : Key
  status : Status
  payload : Option Payload
  deriving DecidableEq

inductive Op where
  | arithmetic (a : Arith) | comparison (c : Comparison)
  | boolNot | boolAnd | boolOr | supportNot | supportAnd | supportOr
  | liftKnown | qualifies | status | cond
  deriving DecidableEq

def code : Op → String
  | .arithmetic .add => "add"
  | .arithmetic .sub => "sub"
  | .arithmetic .mul => "mul"
  | .arithmetic .div => "div"
  | .comparison .eq => "eq"
  | .comparison .neq => "neq"
  | .comparison .lt => "lt"
  | .comparison .le => "le"
  | .comparison .gt => "gt"
  | .comparison .ge => "ge"
  | .boolNot => "boolNot" | .boolAnd => "boolAnd" | .boolOr => "boolOr"
  | .supportNot => "supportNot" | .supportAnd => "supportAnd" | .supportOr => "supportOr"
  | .liftKnown => "liftKnown" | .qualifies => "qualifies" | .status => "status" | .cond => "if"

def statusCode : Status → String
  | .known => "known" | .unknown => "unknown" | .absent => "absent"
  | .withheld => "withheld" | .invalid => "invalid" | .notApplicable => "notApplicable"

structure Route where
  language : Language
  op : Op
  inputs : List Key
  output : Key
  deriving DecidableEq

structure Profile where
  language : Language
  domains : List (Key × Grade)
  routes : List Route
  rounding : RoundMode
  scale : Rat
  lower : Rat
  upper : Rat

def sortAt (p : Profile) (d : Key) : Option Grade :=
  if d.recordKind="ValueDomain" then
    (unique (p.domains.filter (fun x => decide (x.1=d)))).map Prod.snd
  else none

theorem nonDomainRecordKindCannotResolve (p : Profile) (d : Key)
    (h : d.recordKind ≠ "ValueDomain") : sortAt p d = none := by simp [sortAt,h]

def known (d : Key) (x : Payload) : Val := ⟨d,.known,some x⟩
def nonknown (d : Key) (s : Status) : Val := ⟨d,s,none⟩
def invalid (d : Key) : Val := nonknown d .invalid

def payloadConforms (p : Profile) : Grade → Payload → Bool
  | .integer, .integer n => decide (p.lower ≤ (n:Rat) ∧ (n:Rat) ≤ p.upper)
  | .decimal, .decimal x =>
    decide (0 < p.scale ∧ p.lower ≤ x ∧ x ≤ p.upper) &&
      (roundTick .exact (x*p.scale)).isSome
  | .boolean, .boolean _ => true
  | .support, .support _ _ => true
  | .statusEnum, .statusEnum _ => true
  | _,_ => false

def valOK (p : Profile) (d : Key) (v : Val) : Bool :=
  decide (v.domain=d) &&
    match sortAt p d, v.status, v.payload with
    | some sort,.known,some b => payloadConforms p sort b
    | some _,.known,none => false
    | some _,_,none => true
    | _,_,_ => false

def numSort (s : Option Grade) : Bool :=
  match s with | some .integer | some .decimal => true | _ => false

def sortIs (p : Profile) (d : Key) (s : Grade) : Bool :=
  decide (sortAt p d = some s)

def numericPair (p : Profile) (s : Route) (same : Bool) : Bool :=
  match s.inputs with
  | [x,y] =>
    numSort (sortAt p x) && numSort (sortAt p y) && numSort (sortAt p s.output) &&
      (!same || decide (x=y ∧ x=s.output))
  | _ => false

def comparisonSignature (p : Profile) (s : Route) (ordered : Bool) : Bool :=
  match s.inputs with
  | [x,y] =>
    decide (x=y) && sortIs p s.output .boolean &&
      (numSort (sortAt p x) || (!ordered && (sortIs p x .boolean || sortIs p x .support)))
  | _ => false

def unarySignature (p : Profile) (s : Route) (a r : Grade) : Bool :=
  match s.inputs with
  | [x] => sortIs p x a && sortIs p s.output r
  | _ => false

def variadicSignature (p : Profile) (s : Route) (grade : Grade) : Bool :=
  sortIs p s.output grade && s.inputs.all (fun x => sortIs p x grade && decide (x=s.output))

def compatible (p : Profile) (s : Route) : Bool :=
  match s.op with
  | .arithmetic .add | .arithmetic .sub => numericPair p s true
  | .arithmetic .mul | .arithmetic .div => numericPair p s false
  | .comparison .eq | .comparison .neq => comparisonSignature p s false
  | .comparison _ => comparisonSignature p s true
  | .boolNot => unarySignature p s .boolean .boolean
  | .boolAnd | .boolOr => variadicSignature p s .boolean
  | .supportNot => unarySignature p s .support .support
  | .supportAnd | .supportOr => variadicSignature p s .support
  | .liftKnown => unarySignature p s .boolean .support
  | .qualifies => unarySignature p s .support .boolean
  | .status =>
    match s.inputs with
    | [x] => (sortAt p x).isSome && sortIs p s.output .statusEnum
    | _ => false
  | .cond =>
    match s.inputs with
    | [guard,yes,no] => sortIs p guard .boolean && (sortAt p s.output).isSome &&
                          decide (yes=s.output ∧ no=s.output)
    | _ => false

def routeMatches (p : Profile) (l : Language) (d : Key) (o : String)
    (keys : List Key) (s : Route) : Prop :=
  l=p.language ∧ s.language=l ∧ s.output=d ∧ code s.op=o ∧ s.inputs=keys ∧ compatible p s=true

instance (p : Profile) (l : Language) (d : Key) (o : String) (keys : List Key) (s : Route) :
    Decidable (routeMatches p l d o keys s) := by
  unfold routeMatches
  infer_instance

def chooseRoute (p : Profile) (l : Language) (d : Key) (o : String) (keys : List Key) :=
  unique (p.routes.filter (fun s => decide (routeMatches p l d o keys s)))

theorem chooseRouteSound (p : Profile) (l : Language) (d : Key) (o : String)
    (ks : List Key) (s : Route) (h : chooseRoute p l d o ks = some s) :
    s ∈ p.routes ∧ routeMatches p l d o ks s := by
  have he := (uniqueIff _ _).mp h
  have hm : s ∈ p.routes.filter (fun r => decide (routeMatches p l d o ks r)) := by
    rw [he]; simp
  have hk := List.mem_filter.mp hm
  exact ⟨hk.1,of_decide_eq_true hk.2⟩

structure Declaration where
  name : String
  domain : Key
  deriving DecidableEq

structure Binding where
  name : String
  value : Val
  deriving DecidableEq

structure Frame where
  language : Language
  values : List Binding

def declared (env : List Declaration) (n : String) :=
  unique (env.filter (fun a => decide (a.name=n)))

def supplied (f : Frame) (n : String) :=
  unique (f.values.filter (fun b => decide (b.name=n)))

def isBound (env : List Declaration) (n : String) (k : Key) : Bool :=
  match declared env n with
  | some info => decide (info.domain=k)
  | none => false

def frameConforms (p : Profile) (env : List Declaration) (f : Frame) : Bool :=
  decide (f.language=p.language) &&
  env.all (fun a => isBound env a.name a.domain &&
    match supplied f a.name with
    | some b => valOK p a.domain b.value
    | none => false) &&
  f.values.all (fun b => isBound env b.name b.value.domain)

def frameValue (p : Profile) (f : Frame) (n : String) (d : Key) : Val :=
  match supplied f n with
  | some b => if valOK p d b.value then b.value else invalid d
  | none => invalid d

theorem boundFromCompleteFrame (p : Profile) (env : List Declaration)
    (f : Frame) (a : Declaration)
    (h : frameConforms p env f = true) (ha : a ∈ env) :
    ∃ b, supplied f a.name = some b ∧ valOK p a.domain b.value = true := by
  have hall := (Bool.and_eq_true_iff.mp (Bool.and_eq_true_iff.mp h).1).2
  have acc := (List.all_eq_true.mp hall a ha)
  have hval := (Bool.and_eq_true_iff.mp acc).2
  cases he : supplied f a.name with
  | none => simp [he] at hval
  | some b => exact ⟨b,rfl,by simpa [he] using hval⟩

theorem boundVariableReadsExactNameAndDomain (p : Profile) (env : List Declaration)
    (f : Frame) (a : Declaration)
    (h : frameConforms p env f = true) (ha : a ∈ env) :
    ∃ b, supplied f a.name = some b ∧ frameValue p f a.name a.domain = b.value ∧ b.value.domain=a.domain := by
  obtain ⟨b,hb,hv⟩ := boundFromCompleteFrame p env f a h ha
  have hk := of_decide_eq_true (Bool.and_eq_true_iff.mp hv).1
  exact ⟨b,hb,by simp [frameValue,hb,hv],hk⟩

def checkedOutput (p : Profile) (d : Key) (v : Val) : Val :=
  if valOK p d v then v else invalid d

theorem sealedExactResultDomain (p : Profile) (d : Key) (v : Val) :
    (checkedOutput p d v).domain=d := by
  unfold checkedOutput
  split
  · rename_i h
    exact of_decide_eq_true (Bool.and_eq_true_iff.mp h).1
  · rfl

def rawRat : Payload → Option Rat
  | .integer n => some (n : Rat)
  | .decimal x => some x
  | _ => none

def rawBool : Payload → Option Bool
  | .boolean b => some b
  | _ => none

def rawSupport : Payload → Option (Bool × Bool)
  | .support p n => some (p,n)
  | _ => none

def runNumbers (p : Profile) (s : Route) (op : Arith) (a b : Payload) : Option Payload := do
  let a ← rawRat a
  let b ← rawRat b
  let q ← exact op a b
  match sortAt p s.output with
  | some .integer => return .integer (← roundTick p.rounding q)
  | some .decimal => return .decimal (← boundedGrid p.rounding p.scale p.lower p.upper q)
  | _ => none

def runComparison (op : Comparison) (a b : Payload) : Option Payload :=
  match rawRat a, rawRat b with
  | some x,some y => some (.boolean (cmp op x y))
  | _,_ =>
    match op with
    | .eq => some (.boolean (decide (a=b)))
    | .neq => some (.boolean (decide (a≠b)))
    | _ => none

def perform (p : Profile) (s : Route) (data : List Payload) : Option Payload :=
  match s.op, data with
  | .arithmetic op,[a,b] => runNumbers p s op a b
  | .comparison op,[a,b] => runComparison op a b
  | .boolNot,[.boolean a] => some (.boolean (!a))
  | .boolAnd,x => (x.mapM rawBool).map (fun bs => .boolean (bs.all id))
  | .boolOr,x => (x.mapM rawBool).map (fun bs => .boolean (bs.any id))
  | .supportNot,[.support a b] => some (.support b a)
  | .supportAnd,x => (x.mapM rawSupport).map (fun xs => .support (xs.all Prod.fst) (xs.any Prod.snd))
  | .supportOr,x => (x.mapM rawSupport).map (fun xs => .support (xs.any Prod.fst) (xs.all Prod.snd))
  | .liftKnown,[.boolean a] => some (.support a (!a))
  | .qualifies,[.support a b] => some (.boolean (a && !b))
  | _,_ => none

abbrev Thunk := Unit → Val
abbrev Thunks := List Thunk

def strictOperation (p : Profile) (s : Route) (xs : List Val) : Val :=
  let state := strict (xs.map Val.status) .known
  if state=.known then
    match xs.mapM Val.payload >>= perform p s with
    | some out => known s.output out
    | none => invalid s.output
  else nonknown s.output state

-- Single primitive semantics for both raw evaluation and checked plans.
-- All strict children are forced exactly as a list in order. A conditional
-- passes branches as thunks so neither branch may affect a nonknown guard.
def sharedOp (p : Profile) (s : Route) (xs : Thunks) : Val :=
  let output :=
    match s.op,xs with
    | .cond,[arg,yes,no] =>
      let g := arg ()
      match g.status,g.payload with
      | .known,some (.boolean true) => yes ()
      | .known,some (.boolean false) => no ()
      | .known,_ => invalid s.output
      | t,_ => nonknown s.output (strict [t] .known)
    | .cond,_ => invalid s.output
    | .status,[v] => known s.output (.statusEnum (v ()).status)
    | .status,_ => invalid s.output
    | _,_ => strictOperation p s (xs.map (fun x => x ()))
  checkedOutput p s.output output

mutual
inductive Raw where
  | literal (language : Language) (resultDomain : Key) (literal : Val)
  | variable (language : Language) (resultDomain : Key) (variableName : String)
  | apply (language : Language) (resultDomain : Key) (operator : String) (operands : RawArgs)
inductive RawArgs where
  | nil
  | cons (first : Raw) (rest : RawArgs)
end

def rawDomain : Raw → Key
  | .literal _ d _ | .variable _ d _ | .apply _ d _ _ => d

def rawPorts : RawArgs → List Key
  | .nil => []
  | .cons r rs => rawDomain r::rawPorts rs

mutual
inductive Plan where
  | literal (language : Language) (domain : Key) (literal : Val)
  | variable (language : Language) (domain : Key) (lexicalName : String)
  | apply (route : Route) (operands : PlanArgs)
inductive PlanArgs where
  | nil
  | cons (first : Plan) (rest : PlanArgs)
end

def planDomain : Plan → Key
  | .literal _ d _ | .variable _ d _ => d
  | .apply r _ => r.output

mutual
def reify : Plan → Raw
  | .literal l d v => .literal l d v
  | .variable l d n => .variable l d n
  | .apply s rs => .apply s.language s.output (code s.op) (reifyArgs rs)
def reifyArgs : PlanArgs → RawArgs
  | .nil => .nil
  | .cons r rs => .cons (reify r) (reifyArgs rs)
end

theorem reifyKeepsDomain (p : Plan) : rawDomain (reify p) = planDomain p := by cases p <;> rfl

mutual
def evalRaw (p : Profile) (env : List Declaration) (f : Frame) : Raw → Val
  | .literal l d v =>
    if l=p.language ∧ valOK p d v=true then v else invalid d
  | .variable l d n =>
    if l=p.language ∧ (sortAt p d).isSome=true ∧ isBound env n d=true then frameValue p f n d else invalid d
  | .apply l d op rs =>
    match chooseRoute p l d op (rawPorts rs) with
    | some s => sharedOp p s (rawThunks p env f rs)
    | none => invalid d
def rawThunks (p : Profile) (env : List Declaration) (f : Frame) : RawArgs → Thunks
  | .nil => []
  | .cons r rs => (fun _ => evalRaw p env f r)::rawThunks p env f rs
end

mutual
def evalPlan (p : Profile) (f : Frame) : Plan → Val
  | .literal _ _ v => v
  | .variable _ d n => frameValue p f n d
  | .apply s args => sharedOp p s (planThunks p f args)
def planThunks (p : Profile) (f : Frame) : PlanArgs → Thunks
  | .nil => []
  | .cons r rs => (fun _ => evalPlan p f r)::planThunks p f rs
end

structure Certified (p : Profile) (env : List Declaration) (r : Raw) where
  plan : Plan
  preservesSource : reify plan = r
  semantics : ∀ f, evalPlan p f plan = evalRaw p env f r

structure CertifiedArgs (p : Profile) (env : List Declaration) (xs : RawArgs) where
  plans : PlanArgs
  preservesSource : reifyArgs plans = xs
  semantics : ∀ f, planThunks p f plans = rawThunks p env f xs

mutual
def decode (p : Profile) (env : List Declaration) :
    (r : Raw) → Option (Certified p env r)
  | .literal l d v =>
    if h : l=p.language ∧ valOK p d v=true then
      some ⟨.literal l d v,rfl,by intro f; simp [evalPlan,evalRaw,h]⟩
    else none
  | .variable l d n =>
    if h : l=p.language ∧ (sortAt p d).isSome=true ∧ isBound env n d=true then
      some ⟨.variable l d n,rfl,by intro f; simp [evalPlan,evalRaw,h]⟩
    else none
  | .apply l d o rs =>
    match h : chooseRoute p l d o (rawPorts rs) with
    | none => none
    | some s =>
      match decodeArgs p env rs with
      | none => none
      | some a =>
        let hit := (chooseRouteSound p l d o (rawPorts rs) s h).2
        some ⟨.apply s a.plans,
          by simp [reify,hit.2.1,hit.2.2.1,hit.2.2.2.1,a.preservesSource],
          by intro f; simp [evalPlan,evalRaw,h,a.semantics f]⟩
def decodeArgs (p : Profile) (env : List Declaration) :
    (xs : RawArgs) → Option (CertifiedArgs p env xs)
  | .nil => some ⟨.nil,rfl,by intro f; rfl⟩
  | .cons head tail =>
    match decode p env head, decodeArgs p env tail with
    | some h,some t =>
      some ⟨.cons h.plan t.plans,
        by simp [reifyArgs,h.preservesSource,t.preservesSource],
        by intro f; simp [planThunks,rawThunks,h.semantics f,t.semantics f]⟩
    | _,_ => none
end

def runClosedRaw (p : Profile) (env : List Declaration) (f : Frame) (r : Raw) : Val :=
  if frameConforms p env f then evalRaw p env f r else invalid (rawDomain r)
def runClosedPlan (p : Profile) (env : List Declaration) (f : Frame) (t : Plan) : Val :=
  if frameConforms p env f then evalPlan p f t else invalid (planDomain t)

theorem exactResultDomainPreservedByDecoder {p : Profile} {env : List Declaration} {r : Raw}
    (d : Certified p env r) :
    planDomain d.plan=rawDomain r := by
  rw [←reifyKeepsDomain d.plan,d.preservesSource]

theorem certifiedEvaluationIsOneDenotation {p : Profile} {env : List Declaration} {r : Raw}
    (d : Certified p env r) (f : Frame) :
    runClosedPlan p env f d.plan=runClosedRaw p env f r := by
  by_cases h : frameConforms p env f=true
  · simp [runClosedPlan,runClosedRaw,h,d.semantics f]
  · simp [runClosedPlan,runClosedRaw,h,exactResultDomainPreservedByDecoder d]

theorem decoderRepresentationTheorem
    (p : Profile) (env : List Declaration) (r : Raw)
    (d : Certified p env r) (_h : decode p env r = some d) :
    reify d.plan = r ∧ ∀ f, runClosedPlan p env f d.plan = runClosedRaw p env f r :=
  ⟨d.preservesSource,certifiedEvaluationIsOneDenotation d⟩

theorem unboundVariableCannotDecode
    (p : Profile) (env : List Declaration) (l : Language) (d : Key) (n : String)
    (h : isBound env n d=false) :
    (decode p env (.variable l d n)).isNone=true := by simp [decode,h]

theorem missingFixedSignatureCannotDecode
    (p : Profile) (env : List Declaration) (l : Language) (d : Key) (o : String) (args : RawArgs)
    (h : chooseRoute p l d o (rawPorts args)=none) :
    (decode p env (.apply l d o args)).isNone=true := by
  simp only [decode]
  split
  · rfl
  · rename_i s hs
    simp [h] at hs

-- Public value judgment. It never runs a rejected AST, including an
-- ill-shaped branch that the unchecked reference evaluator might skip.
def denoteClosed (p : Profile) (env : List Declaration) (f : Frame) (r : Raw) : Val :=
  match decode p env r with
  | some checked => runClosedPlan p env f checked.plan
  | none => invalid (rawDomain r)

theorem acceptedDenotationEqualsDirectRawDenotation
    (p : Profile) (env : List Declaration) (f : Frame) (r : Raw)
    (d : Certified p env r) (h : decode p env r = some d) :
    denoteClosed p env f r = runClosedRaw p env f r := by
  simp [denoteClosed,h,certifiedEvaluationIsOneDenotation d]

theorem rejectedTermCannotProduceRuntimeValue
    (p : Profile) (env : List Declaration) (f : Frame) (r : Raw)
    (h : decode p env r = none) :
    denoteClosed p env f r = invalid (rawDomain r) := by simp [denoteClosed,h]

theorem checkedValueHasExactDomain (p : Profile) (d : Key) (v : Val)
    (h : valOK p d v = true) : v.domain=d :=
  of_decide_eq_true ((Bool.and_eq_true_iff.mp h).1)

theorem frameValueKeepsExactOutputKey (p : Profile) (f : Frame) (n : String) (d : Key) :
    (frameValue p f n d).domain=d := by
  unfold frameValue
  split
  · rename_i b _
    split
    · rename_i h
      exact checkedValueHasExactDomain p d b.value h
    · rfl
  · rfl

theorem directEvaluationResultHasDeclaredExactDomain (p : Profile)
    (env : List Declaration) (f : Frame) (r : Raw) :
    (evalRaw p env f r).domain=rawDomain r := by
  cases r with
  | literal l d v =>
    simp only [evalRaw,rawDomain]
    split
    · rename_i h
      exact checkedValueHasExactDomain p d v h.2
    · rfl
  | «variable» l d n =>
    simp only [evalRaw,rawDomain]
    split
    · exact frameValueKeepsExactOutputKey p f n d
    · rfl
  | apply l d o rs =>
    simp only [evalRaw,rawDomain]
    split
    · rename_i s h
      show (checkedOutput p s.output _).domain = d
      rw [sealedExactResultDomain]
      exact (chooseRouteSound p l d o (rawPorts rs) s h).2.2.2.1
    · rfl

theorem publicDenotationResultHasDeclaredExactDomain (p : Profile)
    (env : List Declaration) (f : Frame) (r : Raw) :
    (denoteClosed p env f r).domain=rawDomain r := by
  cases h : decode p env r with
  | none => rw [rejectedTermCannotProduceRuntimeValue p env f r h]; rfl
  | some d =>
    rw [acceptedDenotationEqualsDirectRawDenotation p env f r d h]
    unfold runClosedRaw
    split
    · exact directEvaluationResultHasDeclaredExactDomain p env f r
    · rfl

#print axioms nonDomainRecordKindCannotResolve
#print axioms chooseRouteSound
#print axioms boundFromCompleteFrame
#print axioms boundVariableReadsExactNameAndDomain
#print axioms sealedExactResultDomain
#print axioms reifyKeepsDomain
#print axioms decode
#print axioms decodeArgs
#print axioms exactResultDomainPreservedByDecoder
#print axioms certifiedEvaluationIsOneDenotation
#print axioms decoderRepresentationTheorem
#print axioms unboundVariableCannotDecode
#print axioms missingFixedSignatureCannotDecode
#print axioms acceptedDenotationEqualsDirectRawDenotation
#print axioms rejectedTermCannotProduceRuntimeValue
#print axioms checkedValueHasExactDomain
#print axioms frameValueKeepsExactOutputKey
#print axioms directEvaluationResultHasDeclaredExactDomain
#print axioms publicDenotationResultHasDeclaredExactDomain
end UIF.SharedDenotation

