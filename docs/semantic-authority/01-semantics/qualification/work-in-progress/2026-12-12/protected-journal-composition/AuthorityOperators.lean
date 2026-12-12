import E67TypedScalar
import E67Policy
import BootstrapProspective

/- RC4.2 proposed, commit 21fd6de9467c75175910588e26101cc3ee13f55c.
   C31/C38/C44/C47 typed composition for exact internal reference subjects.
   Trusted rows are independently selected, already decoded mathematical
   inputs; finite scalar predicate ASTs are actually evaluated. This neither
   authenticates source bytes nor defines every catalogue reference carrier. -/
namespace UIF.AuthorityOperators
open UIF.E67TypedScalar (Value)
open UIF.E67Policy (Decision Truth Effect Clause Combiner)
open UIF.BootstrapTrust (Stamp View Window visible inWindow)

inductive Kind where
  | subject | capability | contract | context | action | principal | policy
  deriving DecidableEq

-- Revision numbers abstract injectively resolved full exact identities.
structure Ref (kind : Kind) where
  revision : Nat
  deriving DecidableEq

structure Frame where
  language : Nat
  baseline : Nat
  scope : Nat
  context : Ref .context
  validAt : Nat
  recordedThrough : Nat
  view : View
  deriving DecidableEq

def coherent (f : Frame) : Bool :=
  decide (f.validAt = f.view.validAt ∧ f.recordedThrough = f.view.knownAt)

structure SubjectRow where
  subject : Ref .subject
  baseline : Nat
  scope : Nat
  context : Ref .context
  typeRevision : Nat
  arguments : UIF.E67TypedScalar.Frame
  stamp : Stamp
  valid : Window

structure ContractRow where
  contract : Ref .contract
  baseline : Nat
  scope : Nat
  context : Ref .context
  language : Nat
  argumentType : Nat
  boolCount : Nat
  intCount : Nat
  predicate : UIF.E67TypedScalar.Expr Bool
  stamp : Stamp
  valid : Window

structure CapRow where
  identity : Nat
  subject : Ref .subject
  capability : Ref .capability
  baseline : Nat
  scope : Nat
  context : Ref .context
  stamp : Stamp
  valid : Window
  conditions : List (Ref .contract)
  deriving DecidableEq

structure Facts where
  subjects : List SubjectRow
  contracts : List ContractRow
  capabilityRows : List CapRow
  submittedCapabilityRows : List CapRow

def exactScope (f : Frame) (baseline scope : Nat) (context : Ref .context) : Bool :=
  decide (f.baseline = baseline ∧ f.scope = scope ∧ f.context = context)

def subjectRows (facts : Facts) (f : Frame) (s : Ref .subject) : List SubjectRow :=
  facts.subjects.filter (fun r => decide (r.subject = s) &&
    exactScope f r.baseline r.scope r.context && decide (visible f.view r.stamp ∧ inWindow f.validAt r.valid))

def contractRows (facts : Facts) (f : Frame) (c : Ref .contract) : List ContractRow :=
  facts.contracts.filter (fun r => decide (r.contract = c) &&
    exactScope f r.baseline r.scope r.context && decide (visible f.view r.stamp ∧ inWindow f.validAt r.valid))

def continueStrict {α β : Type} (v : Value α) (k : α → Value β) : Value β :=
  match v with
  | .known x => k x
  | .invalid => .invalid
  | .withheld => .withheld
  | _ => .unknown

def evalPredicate (facts : Facts) (f : Frame) (s : Ref .subject)
    (c : Ref .contract) (ctx : Ref .context) : Value Bool :=
  if !coherent f || decide (ctx ≠ f.context) then .invalid
  else match subjectRows facts f s, contractRows facts f c with
  | [s], [c] =>
    if decide (s.typeRevision = c.argumentType ∧ f.language = c.language ∧
          s.arguments.bools.length = c.boolCount ∧ s.arguments.ints.length = c.intCount)
    then UIF.E67TypedScalar.eval s.arguments c.predicate
    else .invalid
  | _ :: _ :: _, _ | _, _ :: _ :: _ => .invalid
  | _, _ => .unknown

def isApplicable (facts : Facts) (f : Frame)
    (s : Value (Ref .subject)) (c : Value (Ref .contract)) (ctx : Value (Ref .context)) :
    Value Bool :=
  let args := UIF.E67TypedScalar.strictTwo Prod.mk (UIF.E67TypedScalar.strictTwo Prod.mk s c) ctx
  continueStrict args (fun ((s,c),ctx) => evalPredicate facts f s c ctx)

theorem typedPredicateEvaluation (facts : Facts) (f : Frame) (s : Ref .subject)
    (c : Ref .contract) (r : SubjectRow) (p : ContractRow)
    (hf : coherent f = true) (hs : subjectRows facts f s = [r])
    (hc : contractRows facts f c = [p])
    (ht : r.typeRevision = p.argumentType ∧ f.language = p.language ∧
      r.arguments.bools.length = p.boolCount ∧ r.arguments.ints.length = p.intCount) :
    isApplicable facts f (.known s) (.known c) (.known f.context) =
      UIF.E67TypedScalar.eval r.arguments p.predicate := by
  simp [isApplicable,UIF.E67TypedScalar.strictTwo,continueStrict,evalPredicate,hf,hs,hc,ht]

theorem wrongPredicateType (facts : Facts) (f : Frame) (s : Ref .subject)
    (c : Ref .contract) (r : SubjectRow) (p : ContractRow)
    (hf : coherent f = true) (hs : subjectRows facts f s = [r])
    (hc : contractRows facts f c = [p]) (ht : r.typeRevision ≠ p.argumentType) :
    isApplicable facts f (.known s) (.known c) (.known f.context) = .invalid := by
  simp [isApplicable,UIF.E67TypedScalar.strictTwo,continueStrict,evalPredicate,hf,hs,hc,ht]

theorem applicabilityInvalidDominates (facts : Facts) (f : Frame)
    (s : Value (Ref .subject)) (ctx : Value (Ref .context)) :
    isApplicable facts f s .invalid ctx = .invalid := by
  cases s <;> cases ctx <;> rfl

theorem applicabilityAbsenceNotFalse (facts : Facts) (f : Frame)
    (s : Ref .subject) (c : Ref .contract) :
    isApplicable facts f (.known s) (.known c) .absent = .unknown := rfl

def sameRows {α : Type} [DecidableEq α] (xs ys : List α) : Bool :=
  xs.all (fun x => decide (x ∈ ys)) && ys.all (fun y => decide (y ∈ xs))

theorem sameRowsExact {α : Type} [DecidableEq α] (xs ys : List α) :
    sameRows xs ys = true ↔ ∀ x, x ∈ xs ↔ x ∈ ys := by
  simp only [sameRows,Bool.and_eq_true,List.all_eq_true,decide_eq_true_eq]
  exact ⟨fun h x => ⟨h.1 x,h.2 x⟩,fun h => ⟨fun x => (h x).mp,fun x => (h x).mpr⟩⟩

def capRelevant (f : Frame) (s : Ref .subject) (c : Ref .capability) (r : CapRow) : Bool :=
  decide (r.subject = s ∧ r.capability = c) && exactScope f r.baseline r.scope r.context &&
    decide (visible f.view r.stamp ∧ inWindow f.validAt r.valid)

def capSelected (f : Frame) (s : Ref .subject) (c : Ref .capability) (rows : List CapRow) :
    List CapRow := rows.filter (capRelevant f s c)

def capClosed (expected submitted : List CapRow) : Bool :=
  decide ((expected.map CapRow.identity).Nodup ∧ (submitted.map CapRow.identity).Nodup) &&
    sameRows expected submitted

def conds (facts : Facts) (f : Frame) (s : Ref .subject) : List (Ref .contract) → Value Bool
  | [] => .known true
  | c :: cs => UIF.E67TypedScalar.strictTwo (· && ·) (evalPredicate facts f s c f.context)
                 (conds facts f s cs)

def capTruth (xs : List (Value Bool)) : Value Bool :=
  if xs.any (fun x => decide (x = .known true)) then .known true
  else if xs.all (fun x => decide (x = .known false)) then .known false
  else .unknown

def capKnown (facts : Facts) (f : Frame) (s : Ref .subject) (c : Ref .capability) : Value Bool :=
  let expected := capSelected f s c facts.capabilityRows
  let submitted := capSelected f s c facts.submittedCapabilityRows
  if !coherent f then .invalid
  else if capClosed expected submitted then capTruth (expected.map (fun r => conds facts f s r.conditions))
  else .unknown

def hasCapability (facts : Facts) (f : Frame)
    (s : Value (Ref .subject)) (c : Value (Ref .capability)) : Value Bool :=
  continueStrict (UIF.E67TypedScalar.strictTwo Prod.mk s c) (fun (s,c) => capKnown facts f s c)

theorem incompleteCapabilityUnresolved (facts : Facts) (f : Frame)
    (s : Ref .subject) (c : Ref .capability)
    (hf : coherent f = true)
    (hm : capClosed (capSelected f s c facts.capabilityRows)
      (capSelected f s c facts.submittedCapabilityRows) = false) :
    hasCapability facts f (.known s) (.known c) = .unknown := by
  simp [hasCapability,continueStrict,UIF.E67TypedScalar.strictTwo,capKnown,hf,hm]

theorem capabilityPositiveWitness (xs : List (Value Bool)) (h : capTruth xs = .known true) :
    .known true ∈ xs := by
  by_cases h' : xs.any (fun x => decide (x = .known true)) = true
  · obtain ⟨x,hx,he⟩ := List.any_eq_true.mp h'
    exact of_decide_eq_true he ▸ hx
  · cases ha : xs.all (fun x => decide (x = .known false)) <;> simp [capTruth,h',ha] at h

theorem capabilityNegativeClosed (facts : Facts) (f : Frame)
    (s : Ref .subject) (c : Ref .capability)
    (h : hasCapability facts f (.known s) (.known c) = .known false) :
    capClosed (capSelected f s c facts.capabilityRows)
      (capSelected f s c facts.submittedCapabilityRows) = true := by
  cases hf : coherent f <;>
    cases hm : capClosed (capSelected f s c facts.capabilityRows)
      (capSelected f s c facts.submittedCapabilityRows) <;>
    simp_all [hasCapability,continueStrict,UIF.E67TypedScalar.strictTwo,capKnown]

theorem capabilityFalseAll (xs : List (Value Bool)) (h : capTruth xs = .known false) :
    ∀ x, x ∈ xs → x = .known false := by
  intro x hx
  by_cases he : xs.any (fun x => decide (x = .known true)) = true
  · simp [capTruth,he] at h
  · by_cases hn : xs.all (fun x => decide (x = .known false)) = true
    · exact of_decide_eq_true (List.all_eq_true.mp hn x hx)
    · simp [capTruth,he,hn] at h

theorem capabilityTrueExactRelation (facts : Facts) (f : Frame)
    (s : Ref .subject) (c : Ref .capability)
    (h : hasCapability facts f (.known s) (.known c) = .known true) :
    ∃ r, r ∈ facts.capabilityRows ∧ capRelevant f s c r = true ∧
      conds facts f s r.conditions = .known true := by
  cases hf : coherent f with
  | false => simp [hasCapability,continueStrict,UIF.E67TypedScalar.strictTwo,capKnown,hf] at h
  | true =>
    cases hc : capClosed (capSelected f s c facts.capabilityRows)
        (capSelected f s c facts.submittedCapabilityRows) with
    | false => simp [hasCapability,continueStrict,UIF.E67TypedScalar.strictTwo,capKnown,hf,hc] at h
    | true =>
      have he := capabilityPositiveWitness _ (by
        simpa [hasCapability,continueStrict,UIF.E67TypedScalar.strictTwo,capKnown,hf,hc] using h)
      obtain ⟨r, hm, hr⟩ := List.mem_map.mp he
      exact ⟨r,(List.mem_filter.mp hm).1,(List.mem_filter.mp hm).2,hr⟩

def toTruth : Value Bool → Truth
  | .known true => .yes
  | .known false => .no
  | _ => .unresolved

inductive Guard where
  | contract : Ref .contract → Guard
  | capability : Ref .capability → Guard
  | both : Guard → Guard → Guard
  deriving DecidableEq

def guard (facts : Facts) (f : Frame) (s : Ref .subject) : Guard → Value Bool
  | .contract c => isApplicable facts f (.known s) (.known c) (.known f.context)
  | .capability c => hasCapability facts f (.known s) (.known c)
  | .both a b => UIF.E67TypedScalar.strictTwo (· && ·) (guard facts f s a) (guard facts f s b)

structure Request where
  action : Ref .action
  subject : Ref .subject
  principal : Ref .principal
  context : Ref .context
  deriving DecidableEq

structure PolicyRow where
  identity : Ref .policy
  key : Request
  baseline : Nat
  scope : Nat
  stamp : Stamp
  valid : Window
  applicability : Guard
  combiner : Combiner
  precedence : Int
  deriving DecidableEq

structure RuleRow where
  identity : Nat
  owner : Ref .policy
  stamp : Stamp
  valid : Window
  condition : Guard
  effect : Effect
  priority : Int
  deriving DecidableEq

structure Policies where
  trustedPolicies : List PolicyRow
  trustedRules : List RuleRow
  submittedPolicies : List PolicyRow
  submittedRules : List RuleRow

def policySelected (f : Frame) (q : Request) (rows : List PolicyRow) : List PolicyRow :=
  rows.filter (fun r => decide (r.key = q ∧ r.baseline = f.baseline ∧ r.scope = f.scope ∧
    visible f.view r.stamp ∧ inWindow f.validAt r.valid))

def ruleSelected (f : Frame) (ps : List PolicyRow) (rows : List RuleRow) : List RuleRow :=
  rows.filter (fun r => ps.any (fun p => decide (p.identity = r.owner)) &&
    decide (visible f.view r.stamp ∧ inWindow f.validAt r.valid))

def policyClosed (f : Frame) (q : Request) (p : Policies) : Bool :=
  let ps := policySelected f q p.trustedPolicies
  let rs := ruleSelected f ps p.trustedRules
  decide ((ps.map PolicyRow.identity).Nodup ∧ (rs.map RuleRow.identity).Nodup ∧
    (p.submittedPolicies.map PolicyRow.identity).Nodup ∧ (p.submittedRules.map RuleRow.identity).Nodup) &&
    sameRows ps p.submittedPolicies && sameRows rs p.submittedRules

def clause (facts : Facts) (f : Frame) (q : Request) (r : RuleRow) : Clause :=
  ⟨toTruth (guard facts f q.subject r.condition),r.effect,r.priority⟩

def decidePolicy (facts : Facts) (f : Frame) (q : Request)
    (rules : List RuleRow) (row : PolicyRow) : Decision :=
  match toTruth (guard facts f q.subject row.applicability) with
  | .no => .notApplicable
  | .unresolved => .indeterminate
  | .yes => UIF.E67Policy.evaluate row.combiner
    ((rules.filter (fun r => decide (r.owner = row.identity))).map (clause facts f q))

def decideRequest (facts : Facts) (f : Frame) (p : Policies) (q : Request) : Decision :=
  if !coherent f || decide (q.context ≠ f.context) then .indeterminate
  else
    let ps := policySelected f q p.trustedPolicies
    let rs := ruleSelected f ps p.trustedRules
    UIF.E67Policy.core (policyClosed f q p) (ps.map (decidePolicy facts f q rs))

-- C31 special output sort. Nonknown (but syntactically typed) operands make
-- the decision unresolved, NOT an absent PolicyDecision payload.
def policyDecision (facts : Facts) (f : Frame) (p : Policies)
    (action : Value (Ref .action)) (subject : Value (Ref .subject))
    (principal : Value (Ref .principal)) (context : Value (Ref .context)) : Value Decision :=
  .known (match action,subject,principal,context with
    | .known a,.known s,.known i,.known x => decideRequest facts f p ⟨a,s,i,x⟩
    | _,_,_,_ => .indeterminate)

theorem policyResultAlwaysKnown (facts : Facts) (f : Frame) (p : Policies)
    (a : Value (Ref .action)) (s : Value (Ref .subject))
    (i : Value (Ref .principal)) (c : Value (Ref .context)) :
    ∃ d, policyDecision facts f p a s i c = .known d :=
  ⟨_,rfl⟩

theorem unknownPolicySubjectIsIndeterminate (facts : Facts) (f : Frame) (p : Policies)
    (a : Value (Ref .action)) (i : Value (Ref .principal)) (c : Value (Ref .context)) :
    policyDecision facts f p a .unknown i c = .known .indeterminate := by
  cases a <;> rfl

theorem incompletePolicyIsIndeterminate (facts : Facts) (f : Frame) (p : Policies)
    (q : Request) (h : policyClosed f q p = false) :
    decideRequest facts f p q = .indeterminate := by
  unfold decideRequest
  split <;> simp [h, UIF.E67Policy.core]

theorem permitRequiresPolicyClosure (facts : Facts) (f : Frame) (p : Policies)
    (q : Request) (h : decideRequest facts f p q = .permit) :
    policyClosed f q p = true := by
  cases he : policyClosed f q p with
  | true => rfl
  | false => rw [incompletePolicyIsIndeterminate facts f p q he] at h; cases h

theorem permitRequiresTypedContext (facts : Facts) (f : Frame) (p : Policies)
    (q : Request) (h : decideRequest facts f p q = .permit) :
    coherent f = true ∧ q.context = f.context := by
  unfold decideRequest at h
  split at h
  · cases h
  · rename_i hn
    simpa using hn

-- Bind the structurally typed operator request to exact bootstrap action and
-- subject pins; do not turn a policy permit or capability into competence.
abbrev BAction := UIF.BootstrapTrust.Action
abbrev BContext := UIF.BootstrapTrust.Context
abbrev BSeed := UIF.BootstrapTrust.Seed
abbrev BGrant := UIF.BootstrapTrust.Grant
abbrev BRequest := UIF.BootstrapTrust.Request

def mappedAction (actionMap : List (Ref .action × BAction)) (a : Ref .action) : Option BAction :=
  match actionMap.filter (fun x => decide (x.1 = a)) with
  | [(_,b)] => some b
  | _ => none

def aligned (frame : Frame) (q : Request) (ctx : BContext) (b : BRequest)
    (actionMap : List (Ref .action × BAction)) : Prop :=
  mappedAction actionMap q.action = some b.action ∧
  q.subject.revision = b.subject.subject ∧ q.principal.revision = b.actor ∧
  q.context.revision = b.subject.context ∧ q.context = frame.context ∧
  frame.baseline = ctx.pin.selection.candidate ∧ b.subject.candidate = frame.baseline ∧
  frame.scope = b.scope ∧ b.scope = b.subject.partition ∧ frame.view = b.view

def competentGenesis (frame : Frame) (q : Request) (ctx : BContext)
    (seed : List BSeed) (b : BRequest) (g : BGrant) (actionMap : List (Ref .action × BAction))
    (materialised : Stamp) (withdrawn : List UIF.BootstrapProspective.Withdrawal) : Prop :=
  aligned frame q ctx b actionMap ∧ UIF.BootstrapTrust.seedRoot seed ctx g ∧
  b.actor = g.principal ∧ b.scope = g.scope ∧ b.action ∈ g.actions ∧
  b.subject ∈ ctx.pin.population.subjects ∧
  inWindow b.view.validAt g.valid ∧ inWindow b.view.validAt b.subject.segment ∧
  visible b.view materialised ∧ UIF.BootstrapProspective.clearAt withdrawn g b.view

def authorises (facts : Facts) (frame : Frame) (p : Policies) (q : Request)
    (ctx : BContext) (seed : List BSeed) (b : BRequest) (g : BGrant)
    (actionMap : List (Ref .action × BAction)) (stamp : Stamp)
    (withdrawn : List UIF.BootstrapProspective.Withdrawal) : Prop :=
  decideRequest facts frame p q = .permit ∧
  competentGenesis frame q ctx seed b g actionMap stamp withdrawn

theorem permitAndCapabilityNeverCreateSeed (facts : Facts) (frame : Frame) (p : Policies)
    (q : Request) (ctx : BContext) (b : BRequest) (g : BGrant)
    (actionMap : List (Ref .action × BAction)) (stamp : Stamp)
    (withdrawn : List UIF.BootstrapProspective.Withdrawal) :
    ¬ authorises facts frame p q ctx [] b g actionMap stamp withdrawn := by
  simp [authorises,competentGenesis,UIF.BootstrapTrust.seedRoot]

theorem aCompetentGrantNeedsPermit (facts : Facts) (frame : Frame) (p : Policies)
    (q : Request) (ctx : BContext) (seed : List BSeed) (b : BRequest) (g : BGrant)
    (actionMap : List (Ref .action × BAction)) (stamp : Stamp)
    (withdrawn : List UIF.BootstrapProspective.Withdrawal)
    (h : authorises facts frame p q ctx seed b g actionMap stamp withdrawn) :
    decideRequest facts frame p q = .permit ∧
      competentGenesis frame q ctx seed b g actionMap stamp withdrawn := h

#print axioms typedPredicateEvaluation
#print axioms wrongPredicateType
#print axioms applicabilityInvalidDominates
#print axioms applicabilityAbsenceNotFalse
#print axioms sameRowsExact
#print axioms incompleteCapabilityUnresolved
#print axioms capabilityPositiveWitness
#print axioms capabilityNegativeClosed
#print axioms capabilityFalseAll
#print axioms capabilityTrueExactRelation
#print axioms policyResultAlwaysKnown
#print axioms unknownPolicySubjectIsIndeterminate
#print axioms incompletePolicyIsIndeterminate
#print axioms permitRequiresPolicyClosure
#print axioms permitRequiresTypedContext
#print axioms permitAndCapabilityNeverCreateSeed
#print axioms aCompetentGrantNeedsPermit
end UIF.AuthorityOperators

