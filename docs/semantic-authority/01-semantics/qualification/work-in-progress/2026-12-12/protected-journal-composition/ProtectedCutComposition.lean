import FreshDeterminationWitnesses

/- RC4.2 C44 exact three-journal protected cut composition. The left and
   right pair projections must be independently established. This finite,
   no-transfer fragment checks exact compatible middle context, cut and
   revision membership, then uses the already checked direct replay. It
   authenticates neither external links nor catalogue bytes. -/
namespace UIF.ProtectedCutComposition
open UIF.FreshDetermination
open UIF.AuthorityOperators
open UIF.BootstrapTrust (Stamp View SubjectKey visible)

inductive Lane where | evidence | mediation | authority
  deriving DecidableEq

structure RevisionKey where
  namespaceId : Nat
  recordKind : Nat
  logicalId : Nat
  revisionId : Nat
  deriving DecidableEq

structure Member where
  exact : RevisionKey
  stamp : Stamp
  deriving DecidableEq

structure Scope where
  subject : SubjectKey
  profile : Nat
  language : Nat
  selector : Nat
  deriving DecidableEq

structure Pin where
  lane : Lane
  cut : View
  scope : Scope
  members : List Member
  deriving DecidableEq

structure MediationBook where
  journal : Nat
  scope : Scope
  data : List Member

structure Left where
  purpose : Purpose
  source : Pin
  outward : Pin

structure Right where
  inward : Pin
  target : Pin
  direct : Composition

def subjectOf : Purpose → SubjectKey
  | .record k _ => k.subject
  | .replace k _ _ _ => k.subject

def member (k id : Nat) (stamp : Stamp) : Member :=
  ⟨⟨0,k,id,id⟩,stamp⟩

-- Anchors use the exact record/stamp carriers of the checked authority
-- bridge. Nat keys stand for externally decoded unique exact revisions.
def evidenceMembers (e : Env) : List Member :=
  (e.observations.map (fun o => member 0 o.identity o.stamp)) ++
    e.determinations.map (fun d => member 1 d.identity d.recorded)

def authorityMembers (e : Env) : List Member :=
  member 2 e.grant.identity e.materialised ::
  e.facts.subjects.map (fun s => member 3 s.subject.revision s.stamp) ++
  e.facts.contracts.map (fun c => member 4 c.contract.revision c.stamp) ++
  e.facts.capabilityRows.map (fun c => member 5 c.identity c.stamp) ++
  e.policyRows.map (fun p => member 6 p.identity.revision p.stamp) ++
  e.ruleRows.map (fun r => member 7 r.identity r.stamp) ++
  e.withdrawals.map (fun w => member 8 w.stamp.sequence w.stamp)

def eligible (v : View) (data : List Member) : List Member :=
  data.filter (fun r => decide (visible v r.stamp))

def wellformed (j : Nat) (rows : List Member) : Bool :=
  decide ((rows.map Member.exact).Nodup ∧ (rows.map (fun r => r.stamp.sequence)).Nodup) &&
    rows.all (fun r => decide (r.stamp.journal = j))

def checkRoster (cut : View) (actual proposed : List Member) : Bool :=
  wellformed cut.journal actual && wellformed cut.journal proposed &&
    sameRows (eligible cut actual) proposed

def middleData (books : List MediationBook) (p : Pin) : List MediationBook :=
  books.filter (fun b => decide (b.journal = p.cut.journal ∧ b.scope = p.scope))

def validPin (e : Env) (books : List MediationBook) (p : Pin) : Bool :=
  match p.lane with
  | .evidence => decide (p.cut.journal = e.evidenceJournal ∧ p.scope.selector = 1) &&
      checkRoster p.cut (evidenceMembers e) p.members
  | .authority => decide (p.cut.journal = e.materialised.journal ∧ p.scope.selector = 2) &&
      checkRoster p.cut (authorityMembers e) p.members
  | .mediation =>
    match middleData books p with
    | [b] => checkRoster p.cut b.data p.members
    | _ => false

theorem rosterMissingNeverChecks (cut : View) (raw proposed : List Member)
    (r : Member) (hin : r ∈ eligible cut raw) (hout : r ∉ proposed) :
    checkRoster cut raw proposed = false := by
  have h : sameRows (eligible cut raw) proposed = false := by
    cases he : sameRows (eligible cut raw) proposed
    · rfl
    · exact False.elim (hout (((sameRowsExact _ _).mp he r).mp hin))
  simp [checkRoster,h]

def scopeFor (e : Env) (p : Purpose) (f : Pin) : Bool :=
  decide (f.scope.subject = subjectOf p ∧
    f.scope.profile = e.context.pin.population.profile ∧
    f.scope.language = e.context.pin.interpretation)

def leftValid (e : Env) (books : List MediationBook) (l : Left) : Bool :=
  decide (l.source.lane = .evidence ∧ l.outward.lane = .mediation ∧
    l.source.cut.journal ≠ l.outward.cut.journal ∧
    l.source.cut.validAt = l.outward.cut.validAt) &&
    scopeFor e l.purpose l.source && scopeFor e l.purpose l.outward &&
    validPin e books l.source && validPin e books l.outward

def rightValid (e : Env) (books : List MediationBook) (r : Right) : Bool :=
  decide (r.inward.lane = .mediation ∧ r.target.lane = .authority ∧
    r.inward.cut.journal ≠ r.target.cut.journal ∧
    r.inward.cut.validAt = r.target.cut.validAt ∧
    r.direct.authorityFrame.view = r.target.cut ∧ r.direct.grantRequest.view = r.target.cut) &&
    scopeFor e r.direct.purpose r.inward && scopeFor e r.direct.purpose r.target &&
    validPin e books r.inward && validPin e books r.target

def sameMiddle (x y : Pin) : Bool :=
  decide (x.lane = y.lane ∧ x.cut = y.cut ∧ x.scope = y.scope) &&
    sameRows x.members y.members

def joins (e : Env) (books : List MediationBook) (l : Left) (r : Right) : Bool :=
  leftValid e books l && rightValid e books r && sameMiddle l.outward r.inward &&
    decide (l.purpose = r.direct.purpose ∧ l.source.cut = r.direct.evidencePrior ∧
      l.source.cut.journal ≠ r.target.cut.journal)

def compose (e : Env) (books : List MediationBook) (l : Left) (r : Right) :
    Option Composition :=
  if joins e books l r then some r.direct else none

theorem sameMiddleExact (x y : Pin) :
    sameMiddle x y = true ↔ x.lane = y.lane ∧ x.cut = y.cut ∧ x.scope = y.scope ∧
      ∀ v, v ∈ x.members ↔ v ∈ y.members := by
  simp [sameMiddle,sameRowsExact,and_assoc]

theorem acceptedCompositionIsExact (e : Env) (books : List MediationBook)
    (l : Left) (r : Right) (x : Composition)
    (hx : compose e books l r = some x) :
    x = r.direct ∧ leftValid e books l = true ∧ rightValid e books r = true ∧
      sameMiddle l.outward r.inward = true ∧
      l.purpose = x.purpose ∧ l.source.cut = x.evidencePrior := by
  unfold compose at hx
  split at hx
  · rename_i h
    have hh : r.direct = x := Option.some.inj hx
    subst x
    simp [joins] at h
    exact ⟨rfl,h.1.1.1,h.1.1.2,h.1.2,h.2.1,h.2.2.1⟩
  · cases hx

theorem incompatibleMiddleCannotCompose (e : Env) (books : List MediationBook)
    (l : Left) (r : Right) (h : sameMiddle l.outward r.inward = false) :
    compose e books l r = none := by simp [compose,joins,h]

theorem distinctMiddleCutCannotCompose (e : Env) (books : List MediationBook)
    (l : Left) (r : Right) (h : l.outward.cut ≠ r.inward.cut) :
    compose e books l r = none := by
  apply incompatibleMiddleCannotCompose
  simp [sameMiddle,h]

theorem purposeCannotBeSubstituted (e : Env) (books : List MediationBook)
    (l : Left) (r : Right) (h : l.purpose ≠ r.direct.purpose) :
    compose e books l r = none := by simp [compose,joins,h]

def assembled (e : Env) (books : List MediationBook) (proofs : List (Left × Right)) : Env :=
  { e with compositions := proofs.filterMap (fun (l,r) => compose e books l r) }

theorem checkedPathCannotBypass (e : Env) (books : List MediationBook)
    (proofs : List (Left × Right)) (r : Determination) (p : Purpose)
    (h : authorised (assembled e books proofs) r p = true) :
    ∃ l right, (l,right) ∈ proofs ∧ sameMiddle l.outward right.inward = true ∧
      right.direct.purpose = p ∧ right.direct.evidencePrior = r.before := by
  obtain ⟨x,hx,hp,he⟩ := everyAuthorisationHasExactLink _ _ _ h
  have hm := List.mem_filterMap.mp hx
  obtain ⟨⟨l,right⟩,hmem,hcompose⟩ := hm
  obtain ⟨hr,_,_,hs,_,_⟩ := acceptedCompositionIsExact e books l right x hcompose
  exact ⟨l,right,hmem,hs,hr ▸ hp,hr ▸ he⟩

theorem noOldDirectFallback (e : Env) (books : List MediationBook) (r : Determination) :
    assessRecord (assembled e books []) r = none ∧ verifyRecord (assembled e books []) r = none := by
  exact ⟨missingRecordAuthorityNeverAssesses _ _ rfl,
    missingRecordAuthorityNeverVerifies _ _ rfl⟩

-- Abstract reason mere pairwise authenticity cannot prove a compatible path.
theorem pairwiseTruthInsufficient :
    ∃ (R S : Bool → Prop), R false ∧ S true ∧ ¬ ∃ m, R m ∧ S m := by
  refine ⟨(· = false),(· = true),rfl,rfl,?_⟩
  rintro ⟨m,hl,hr⟩
  have he := hl.symm.trans hr
  cases he

#print axioms rosterMissingNeverChecks
#print axioms sameMiddleExact
#print axioms acceptedCompositionIsExact
#print axioms incompatibleMiddleCannotCompose
#print axioms distinctMiddleCutCannotCompose
#print axioms purposeCannotBeSubstituted
#print axioms checkedPathCannotBypass
#print axioms noOldDirectFallback
#print axioms pairwiseTruthInsufficient
end UIF.ProtectedCutComposition

