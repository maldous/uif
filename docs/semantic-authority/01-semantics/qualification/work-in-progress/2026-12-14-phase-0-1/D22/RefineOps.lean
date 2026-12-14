import Readback
namespace UIF.RefineOps
open Shared Ops

-- Find every archived value under the independent measurement key.
-- Neither origin nor observed amount is filtered away before this test.
def atCut (f : Frame) (r : Reading) :=
  decide (r.target = f.target ∧ r.property = f.criterion ∧ r.context = f.context ∧
    r.scope = f.scope ∧ r.surveyor = f.assessor ∧ r.evidence = f.evidence ∧
    r.sampled = f.valid ∧ r.sampled ≤ r.recorded ∧ r.recorded ≤ f.known)

-- The vault supplies the expected qualification roster. No pass/fail
-- column participates in the comparison of keys.
def index (r : Key × Key × Key × Key × Bool) :=
  (r.1,r.2.1,r.2.2.1,r.2.2.2.1)

def guard (f : Frame) (m : Common.Model) : Bool :=
  let a := m.ops
  decide (a.observedArchive.filter (atCut f) = [a.observation] ∧
    a.vault.criteria.Nodup ∧
    (a.recovery.results.map index).Perm
      (a.vault.criteria.map fun k => (a.vault.accepted,a.vault.manifest,k,m.room.report.id)))

theorem origin (f : Frame) (a : Ops.Model) (p : Nat)
    (h : reading f a = some p) :
    a.observation ∈ a.observedArchive ∧ atCut f a.observation = true ∧
    a.observation.origin = .measured ∧ a.observation.temperature = some p := by
  unfold reading at h
  split at h
  · rename_i yes
    obtain ⟨mem,t,k,c,s,u,e,v,lo,hi,meas⟩ := of_decide_eq_true yes
    exact ⟨mem,decide_eq_true ⟨t,k,c,s,u,e,v,lo,hi⟩,meas,h⟩
  · contradiction

theorem missing (goal : Nat) (obs : Option Nat) (cap : Option Bool) :
    (diagnose goal obs cap = .missingProtocol ↔
      (∃ n, obs = some n ∧ n ≠ goal) ∧ cap = some false) ∧
    (diagnose goal obs cap = .information ↔ obs = none ∨
      ((∃ n, obs = some n ∧ n ≠ goal) ∧ cap = none)) ∧
    (diagnose goal obs cap = .aligned ↔ obs = some goal) := by
  cases obs <;> cases cap <;> simp [diagnose] <;> grind

-- Exactly when does a requested write change any cell?
def permitted (f : Frame) (a : Ops.Model) (before : Nat → Key → Nat) (s : Nat) (k : Key) :=
  a.request.operation = f.operation ∧ a.request.equipment = f.target ∧
  a.request.fromEdition = f.prior ∧ a.request.scope = f.scope ∧
  a.request.criterion = f.criterion ∧ a.request.first ≤ f.valid ∧ f.valid < a.request.last ∧
  authority f a = true ∧ capability f a = some true ∧
  reading f a = some (before s k) ∧ before s k ≠ a.request.required ∧
  s = f.scope ∧ k = f.target

theorem change (f : Frame) (a : Ops.Model) (before : Nat → Key → Nat) (s : Nat) (k : Key) :
    edit f a before s k ≠ before s k ↔ permitted f a before s k := by
  unfold edit
  simp only [ne_eq,permitted,bound,Bool.and_eq_true_iff,decide_eq_true_eq,gap,driftIff]
  split <;> grind

def unusable (f : Frame) (w : Waiver) :=
  w.subject ≠ f.target ∨ w.scope ≠ f.scope ∨ w.criterion ≠ f.criterion ∨
  w.authority ≠ f.authority ∨ w.officer ≠ f.assessor ∨ w.reason = none ∨
  f.valid < w.first ∨ w.stop ≤ f.valid

theorem exceptionIff (f : Frame) (w : Waiver) :
    waiver f w = false ↔ unusable f w := by
  simp only [waiver,decide_eq_false_iff_not,unusable]
  grind

def compromised (f : Frame) (v : Vault) (r : Recovery) :=
  r.selected ≠ v.anchor ∨ r.baseline ≠ v.accepted ∨ r.manifest ≠ v.manifest ∨
  r.snapshot ≠ v.contents ∨ r.outstanding ≠ [] ∨
  ∃ c ∈ v.criteria, (v.accepted,v.manifest,c,f.evidence,true) ∉ r.results ∨
    (v.accepted,v.manifest,c,f.evidence,false) ∈ r.results

theorem rejected (f : Frame) (v : Vault) (r : Recovery) (bad : compromised f v r) :
    recoveryCheck f v r = false := by
  apply Bool.eq_false_iff.mpr
  intro ok
  simp only [recoveryCheck,Bool.and_eq_true_iff,decide_eq_true_eq,List.all_eq_true] at ok
  unfold compromised at bad
  grind

def mapped (f : Frame) (a : Adapter) :=
  a.impl = f.artifact ∧ a.profile = f.profile ∧ a.input = f.manifest ∧
  a.output = f.prior ∧ a.context = f.context

theorem testIff (f : Frame) (a : Adapter) :
    tested f a = true ↔ mapped f a ∧ ∀ xs, restore a.codec xs = xs := by
  constructor
  · intro ok
    obtain ⟨i,p,src,dst,c,_⟩ := of_decide_eq_true ok
    exact ⟨⟨i,p,src,dst,c⟩,faithful _ _ ok⟩
  · rintro ⟨⟨i,p,src,dst,c⟩,all⟩
    exact decide_eq_true ⟨i,p,src,dst,c,all _⟩

def exceeds (h : Allocation.Held) :=
  (∃ t, Allocation.capacity h < Allocation.load h t h.expected.leases) ∨
  h.expected.exercise.stop ≤ h.cut.validAt ∨ h.closes ≤ h.cut.validAt ∨
  h.basis ∉ h.qualified ∨ h.basis.currency = "" ∨
  Allocation.measured h.cut h.basis h.expected.ledger = false ∨
  Allocation.complete h.expected.ledger = false ∨
  h.limit < Allocation.exposure h.expected.ledger

theorem rejectLease (h : Allocation.Held) (o : Allocation.Offer) (bad : exceeds h) :
    Allocation.passes h o = false := by
  apply Bool.eq_false_iff.mpr
  intro win
  obtain ⟨_,order,member,_,⟨_,_,_,liveTime⟩,fits,n,pass⟩ := (Allocation.passesIff ..).mp win
  obtain ⟨basis,_,closed,budget,_⟩ := (Allocation.headroomIff ..).mp pass
  obtain ⟨terms,measured⟩ := (Bool.and_eq_true ..).mp basis
  obtain ⟨qualified,named⟩ := of_decide_eq_true terms
  obtain ⟨_,_,_,_,_,_,_,_,endTime,_⟩ :=
    (Allocation.admittedLeases h order).2.2.2 h.expected.exercise member
  unfold exceeds at bad
  grind

theorem budget (f : Frame) (a : Ops.Model) (v : Ops.Valid f a) :
    Allocation.passes a.finance a.finance.expected = true ↔
      Allocation.exposure a.finance.expected.ledger ≤ a.finance.limit := by
  rw [Allocation.passesIff]
  obtain ⟨m,holder,liveTime⟩ := of_decide_eq_true v.exercise
  constructor
  · rintro ⟨_,_,_,_,_,_,n,headroom⟩
    exact ((Allocation.headroomIff ..).mp headroom).2.2.2.1
  · intro fits
    exact ⟨rfl,v.schedule,m,holder,liveTime,(account f a v).1,_,
      (Allocation.headroomIff ..).mpr ⟨v.accounts,v.records,v.coverage,fits,rfl⟩⟩

def financial (f : Frame) (a : Ops.Model) :=
  let h := a.finance
  let l := h.expected.ledger
  Account h a.releases ∧
  (∀ x ∈ h.expected.leases, x.domain.resource = f.target.subject ∧
    x.domain.partition = f.scope ∧ x.domain.unitEdition = f.profile.rev ∧
    h.opens ≤ x.start ∧ x.start < x.stop ∧ x.stop ≤ h.closes ∧ 0 < x.quantity) ∧
  (∀ i ∈ Allocation.inventory l, i.basis = h.basis ∧ i.stamp.cut = h.cut ∧
    i.stamp.sequence ≤ h.cut.watermark ∧ i.stamp.recorded ≤ h.cut.knownAt ∧
    (Allocation.counted i).isSome = true) ∧
  (Allocation.passes h h.expected = true ↔ Allocation.exposure l ≤ h.limit) ∧
  ∀ held offer, exceeds held → Allocation.passes held offer = false

theorem ledger (f : Frame) (a : Ops.Model) (v : Ops.Valid f a) : financial f a := by
  obtain ⟨_,_,_,_,_,_,resource,partition,unit,_⟩ := of_decide_eq_true v.economic
  refine ⟨account _ _ v,?_,Allocation.sameCut _ _ _ ((Bool.and_eq_true ..).mp v.accounts).2,
    budget _ _ v,rejectLease⟩
  intro x mem
  obtain ⟨_,_,_,key,_,_,openTime,start,stop,pos⟩ :=
    (Allocation.admittedLeases _ v.schedule).2.2.2 _ mem
  rw [key]
  exact ⟨resource,partition,unit,openTime,start,stop,pos⟩

def duty (f : Frame) (m : Common.Model) (n : Nat) : Prop :=
  let a := m.ops
  match n with
  | 1 => Ops.duty 1 f a ∧
      (∀ r ∈ a.observedArchive, atCut f r = true → r = a.observation) ∧
      a.request.fromEdition = f.prior ∧
      ∀ b : Ops.Model, b.observation.origin ≠ .measured → reading f b = none
  | 2 => Ops.duty 2 f a ∧
      (∀ goal obs cap, (diagnose goal obs cap = .drift ↔
        (∃ n, obs = some n ∧ n ≠ goal) ∧ cap = some true) ∧
        (diagnose goal obs cap = .missingProtocol ↔
          (∃ n, obs = some n ∧ n ≠ goal) ∧ cap = some false) ∧
        (diagnose goal obs cap = .information ↔ obs = none ∨
          ((∃ n, obs = some n ∧ n ≠ goal) ∧ cap = none)) ∧
        (diagnose goal obs cap = .aligned ↔ obs = some goal)) ∧
      ∀ b : Ops.Model, reading f b = none → gap f b = .information
  | 3 => Ops.duty 3 f a ∧ ∀ b before s k,
      edit f b before s k ≠ before s k ↔ permitted f b before s k
  | 4 => Ops.duty 4 f a ∧
      (∀ w, waiver f w = false ↔ unusable f w) ∧
      ∀ w closed, report f {a with exception := w} closed = (closed,waiver f w,Gap.drift)
  | 5 => Ops.duty 5 f a ∧ a.vault.anchor = m.room.consent.id ∧
      a.vault.accepted = m.room.consent.issuerBase ∧ a.vault.manifest = m.room.boot.id ∧
      (∀ r ∈ a.recovery.results, r.1 = f.prior ∧ r.2.1 = f.manifest ∧
        r.2.2.1 ∈ a.vault.criteria ∧ r.2.2.2.1 = f.evidence ∧ r.2.2.2.2 = true) ∧
      ∀ r, compromised f a.vault r → recoveryCheck f a.vault r = false
  | 6 => Ops.duty 6 f a ∧ mapped f a.adapter ∧
      ∀ b, tested f b = true ↔ mapped f b ∧ ∀ xs, restore b.codec xs = restore a.adapter.codec xs
  | 8 => Ops.duty 8 f a ∧ financial f a
  | _ => True

theorem derive (f : Frame) (m : Common.Model) (v : Common.Valid f m)
    (ok : guard f m = true) (n : Nat) : duty f m n := by
  obtain ⟨only,_,book⟩ := of_decide_eq_true ok
  have previous (i : Nat) (lo : 1 ≤ i) (hi : i ≤ 8) := Ops.warrant i f m.ops lo hi v.ok v.ops
  unfold duty
  dsimp only
  split
  · refine ⟨previous _ (by decide) (by decide),?_,(of_decide_eq_true v.ops.request).2.2.1,?_⟩
    · intro r mem key
      have held := List.mem_filter.mpr (And.intro mem key)
      rw [only,List.mem_singleton] at held
      exact held
    · intro b hypothetical
      cases obs : reading f b with
      | none => rfl
      | some p => exact (hypothetical (origin f b p obs).2.2.1).elim
  · refine ⟨previous _ (by decide) (by decide),fun g o c => ⟨driftIff ..,missing ..⟩,?_⟩
    intro b absent
    simp [gap,absent,diagnose]
  · exact ⟨previous _ (by decide) (by decide),change f⟩
  · refine ⟨previous _ (by decide) (by decide),exceptionIff f,?_⟩
    intro w closed
    change (closed,waiver f w,gap f m.ops) = _
    rw [drift f m.ops v.ops]
  · obtain ⟨_,anchor,base,manifest,_⟩ := of_decide_eq_true ((Bool.and_eq_true ..).mp v.ops.recovery).1
    obtain ⟨⟨boot,_⟩,_,⟨_,_,consent,issuer,_⟩,_,⟨evidence,_⟩,_⟩ := v.room
    refine ⟨previous _ (by decide) (by decide),anchor.trans consent.symm,base.trans issuer.symm,
      manifest.trans boot.symm,?_,rejected f _⟩
    intro r hr
    obtain ⟨k,hk,eq⟩ := List.mem_map.mp (book.mem_iff.mp (List.mem_map_of_mem (f := index) hr))
    obtain ⟨a,b,c,d,y⟩ := r
    simp only [index,Prod.mk.injEq,base,manifest,evidence] at eq
    obtain ⟨rfl,rfl,rfl,rfl⟩ := eq
    have cert := of_decide_eq_true (List.all_eq_true.mp ((Bool.and_eq_true ..).mp v.ops.recovery).2 _ hk)
    rw [base,manifest] at cert
    refine ⟨rfl,rfl,hk,rfl,?_⟩
    cases y with
    | true => rfl
    | false => exact (cert.2 hr).elim
  · refine ⟨previous _ (by decide) (by decide),((testIff ..).mp v.ops.adapter).1,?_⟩
    intro b
    simp only [testIff,faithful _ _ v.ops.adapter]
  · exact ⟨previous _ (by decide) (by decide),ledger f _ v.ops⟩
  · trivial

theorem live : guard Shared.frame Common.demo = true := by decide +kernel

theorem controls :
    guard frame {Common.demo with ops := {Ops.demo with observedArchive :=
      [survey,{survey with temperature := some 21}]}} = false ∧
    guard frame {Common.demo with ops := {Ops.demo with recovery :=
      {Ops.demo.recovery with results := Ops.demo.recovery.results ++ Ops.demo.recovery.results}}} = false ∧
    recoveryCheck frame Ops.demo.vault {Ops.demo.recovery with snapshot := []} = false ∧
    Allocation.passes Ops.demo.finance Ops.demo.finance.expected = true ∧
    Allocation.passes (shift 201) (shift 201).expected = false ∧
    Allocation.passes {Ops.demo.finance with capacity := 1} Ops.demo.finance.expected = false ∧
    Allocation.passes {Ops.demo.finance with qualified := []} Ops.demo.finance.expected = false ∧
    Allocation.passes {Ops.demo.finance with cut := {Ops.cut with validAt := left.stop}}
      Ops.demo.finance.expected = false := by decide +kernel

end UIF.RefineOps
#print axioms UIF.RefineOps.origin
#print axioms UIF.RefineOps.missing
#print axioms UIF.RefineOps.change
#print axioms UIF.RefineOps.exceptionIff
#print axioms UIF.RefineOps.rejected
#print axioms UIF.RefineOps.testIff
#print axioms UIF.RefineOps.rejectLease
#print axioms UIF.RefineOps.budget
#print axioms UIF.RefineOps.ledger
#print axioms UIF.RefineOps.derive
#print axioms UIF.RefineOps.live
#print axioms UIF.RefineOps.controls
