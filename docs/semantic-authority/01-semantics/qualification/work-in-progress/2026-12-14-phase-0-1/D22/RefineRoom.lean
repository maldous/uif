import Readback
namespace UIF.RefineRoom
open Shared Room
set_option autoImplicit false

-- A reconstruction uses the exact declared graph. Reject dangling
-- endpoints even when the caller has not visited that branch.
def guard (f : Frame) (m : Common.Model) : Bool :=
  decide ((∀ edge ∈ m.room.edges, edge.1 ∈ m.room.boot.inputs) ∧
    m.room.boot.entry = f.artifact)

abbrev Image := Nat × List Nat
def localRows (r : Room.Model) (k : Key) :=
  r.register.filter fun v => decide (v.1 = k)
def fetch (r : Room.Model) (fallback : Key → Option Image) (k : Key) :=
  match localRows r k with
  | [(_,v)] => some v
  | _ => fallback k

theorem exactRow {f : Frame} {r : Room.Model} (inv : Inventory f r)
    {k : Key} (declared : k ∈ r.boot.inputs) :
    ∃ value, localRows r k = [(k,value)] ∧ (k,value) ∈ r.register := by
  obtain ⟨_,_,_,_,_,_,_,_,nd,_,_,_,perm⟩ := inv
  obtain ⟨⟨a,v⟩,mem,eq⟩ := List.mem_map.mp (perm.mem_iff.mp declared)
  change a = k at eq
  subst a
  exact ⟨v,Ontology.singleton (perm.nodup_iff.mp nd) mem,mem⟩

def workerLoad (r : Room.Model) (t w : Nat) :=
  (if r.left.worker = w then units r.left t else 0) +
  (if r.right.worker = w then units r.right t else 0)

theorem capacity {f : Frame} {r : Room.Model} (a : Archive f r) (t w : Nat) :
    workerLoad r t w ≤ 1 := by
  have diff := a.1
  unfold workerLoad units
  split <;> split <;> repeat' first | split | omega

def duty (f : Frame) (m : Common.Model) (n : Nat) : Prop :=
  let r := m.room
  match n with
  | 1 => r.boot.base = f.target ∧ r.boot.profile = f.profile ∧
      r.boot.id = f.manifest ∧ r.boot.entry = f.artifact ∧
      (∀ k ∈ r.required, k ∈ r.boot.inputs ∧ ∃ v, localRows r k = [(k,v)]) ∧
      ∀ k ∈ r.boot.inputs, ∃ v, localRows r k = [(k,v)]
  | 2 => (∀ e ∈ r.edges, e.1 ∈ r.boot.inputs ∧ e.2 ∈ r.boot.inputs) ∧
      (∀ k, Need r k → ∃ v, ∀ ambient, fetch r ambient k = some v) ∧
      ∀ k, k ∉ r.boot.inputs → ¬Need r k
  | 3 => (∀ c, c.contents ≠ r.primary.contents → ¬ accepts r c) ∧
      (∀ c, accepts r c → c.id = f.artifact ∧ c.contents = m.del.retainedArtifact.map UInt8.toNat) ∧
      r.primary.locator ≠ r.mirror.locator ∧ stamp r.mirror = stamp r.primary
  | 4 => r.scope ≠ r.supplier ∧
      (∀ a b op who, permits f r a b op who = true →
        a = r.supplier ∧ b = m.ops.child.scope ∧ who = m.ops.child.holder ∧
        op ∈ m.ops.child.operations ∧ r.consent.id = m.ops.child.id ∧ r.consent.issuerBase = f.prior) ∧
      (∀ w ∈ m.ops.withdrawals, w.grant = m.ops.parent.id ∨ w.grant = r.consent.id →
        f.valid < w.effective ∨ f.known < w.recorded) ∧
      ∀ op who, permits f r f.scope f.scope op who = false
  | 5 => r.consent.policy = f.policy ∧
      permits f r r.supplier f.scope f.operation f.actor = true ∧
      (∀ k, Material.production k ∉ r.materials) ∧
      (∀ secret, Material.rawCredential secret ∉ r.materials) ∧
      Material.credentialReference r.credential ∈ r.materials ∧ r.credential ≠ r.sample
  | 6 => (f.profile,Adapter.forward) ∈ r.adapters ∧ (f.profile,Adapter.reverse) ∈ r.adapters ∧
      m.ops.adapter.impl = r.boot.entry ∧ m.ops.adapter.input = r.boot.id ∧
      ∀ a b : Adapter, ∀ xs, snapshot a xs = snapshot b xs ∧
        snapshot a xs = Ops.restore m.ops.adapter.codec xs ∧ snapshot b xs = xs
  | 7 => r.report.assessed = f.target ∧ r.report.profile = f.profile ∧
      r.report.criterion = f.criterion ∧ r.report.replica = r.report.opening + r.report.received ∧
      r.report.deviations = [r.printer] ∧
      ∃ o ∈ m.gov.origins, o.applies = true ∧ ∃ e ∈ m.gov.evidence,
        Gov.verified f m.gov o e = true ∧ e.id = r.report.id ∧
        e.target = r.report.assessed ∧ e.criterion = r.report.criterion ∧
        e.recorded = r.report.recorded ∧ e.executor ≠ r.report.signer
  | 8 => load r f.valid = 2 ∧ (∀ t, load r t ≤ 2) ∧ (∀ t w, workerLoad r t w ≤ 1) ∧
      r.left.released ≤ r.teardown ∧ r.right.released ≤ r.teardown ∧
      ∀ t, r.teardown ≤ t → load r t = 0
  | 9 => (∃ bytes, m.del.repo.archived.lookup f.artifact = some bytes ∧
        bytes.map UInt8.toNat = r.primary.contents) ∧
      r.teardown < r.retainedUntil ∧
      (∀ t, r.teardown ≤ t → t < r.retainedUntil →
         load r t = 0 ∧ retrieve r f.evidence t = some r.report) ∧
      ∀ k ∈ r.boot.inputs, ∀ surviving : List (Key × Image),
        k ∉ surviving.map Prod.fst → ¬ Room.Valid f {r with register := surviving}
  | 10 => r.recovery = r.boot ∧ r.recovery.base = f.target ∧
      (∀ k, Need r k → k ∈ r.recovery.inputs) ∧
      m.ops.recovery.baseline = f.prior ∧ m.ops.recovery.outstanding = [] ∧
      ∃ g ∈ m.mutation.grants, g.id = r.consent.id ∧ g.issuer = r.consent.issuerBase ∧
        g.issuer = f.prior ∧ g.issuer ≠ r.recovery.base ∧ g.id ∉ m.mutation.revoked ∧
        g.principal = r.consent.actor ∧ g.action = r.consent.operation ∧ g.scope = r.scope
  | _ => True

theorem derive (f : Frame) (m : Common.Model) (v : Common.Valid f m)
    (ok : guard f m = true) (n : Nat) : duty f m n := by
  obtain ⟨allEdges,_⟩ := of_decide_eq_true ok
  obtain ⟨inv,integrity,auth,supply,tests,archive⟩ := v.room
  obtain ⟨id,target,profile,_,entry,_,_,_,_,_,tools,step,_⟩ := inv
  obtain ⟨sc,separate,authId,issuer,actor,_,_,op,_,_,pol,policy,_⟩ := auth
  have choice := Room.permission v.room.1 v.room.2.2.1
  match n with
  | 1 =>
    have rows : ∀ k ∈ m.room.boot.inputs, ∃ value, localRows m.room k = [(k,value)] := by
      intro k inside
      obtain ⟨value,hit,_⟩ := exactRow v.room.1 inside
      exact ⟨value,hit⟩
    exact ⟨target,profile,id,entry,fun k mem => ⟨tools k mem,rows k (tools k mem)⟩,rows⟩
  | 2 =>
    refine ⟨fun e mem => ⟨allEdges e mem,step e mem (allEdges e mem)⟩,?_,
      fun _ missing => Room.noHidden v.room _ missing⟩
    intro k need
    obtain ⟨value,hit,_⟩ := exactRow v.room.1 (closure v.room.1 need)
    exact ⟨value,fun ambient => by simp [fetch,hit]⟩
  | 3 =>
    obtain ⟨_,same,pinned⟩ := Common.deriveWR003 _ _ v
    exact ⟨fun a ne yes => ne (pinned a yes),fun a yes =>
      ⟨yes.1.trans entry,(pinned a yes).trans v.bytes.symm⟩,integrity.2.2.1,same⟩
  | 4 =>
    have ops := v.ops.grant
    simp only [Ops.authority,Bool.and_eq_true_iff,decide_eq_true_eq] at ops
    obtain ⟨⟨⟨⟨⟨_,_,_,_,_,kid,_,_,holder,scope,_,_,_,member,_⟩,_⟩,_⟩,_⟩,_⟩ := ops
    obtain ⟨_,_,_,_,_,_,withdrawn⟩ := Common.deriveOPS007 _ _ v
    refine ⟨separate,?_,?_,?_⟩
    · intro a b key who yes
      obtain ⟨rfl,rfl,rfl,rfl⟩ := (choice ..).mp yes
      exact ⟨rfl,scope.symm,holder.symm,member,authId.trans kid.symm,issuer⟩
    · intro w hw either
      rw [authId,← kid] at either
      exact withdrawn w hw either
    · intro key who
      exact Bool.eq_false_iff.mpr fun yes => separate (sc.trans ((choice ..).mp yes).1)
  | 5 =>
    obtain ⟨allowed,index⟩ := Common.deriveWR005 _ _ v
    refine ⟨pol.trans policy,allowed,?_,?_,supply.1.mem_iff.mpr (by simp),supply.2.1.symm⟩
    · intro k hk; cases index _ hk <;> contradiction
    · intro k hk; cases index _ hk <;> contradiction
  | 6 =>
    have adapters := supply.2.2
    rw [(Common.deriveWR001 _ _ v).2.1] at adapters
    obtain ⟨impl,input,_,restore⟩ := Common.deriveOPS006 _ _ v
    refine ⟨adapters.mem_iff.mpr (by simp),adapters.mem_iff.mpr (by simp),
      impl.trans entry.symm,input.trans id.symm,?_⟩
    intro a b xs
    rw [restore]
    cases a <;> cases b <;> simp [snapshot,transform]
  | 7 =>
    obtain ⟨t,p,c,_,stock,_⟩ := Common.deriveWR007 _ _ v
    obtain ⟨_,_,_,_,spec,⟨o,ho,ap⟩,_⟩ := v.gov
    obtain ⟨e,mem,ver,independent,_,_,_⟩ := Common.deriveGOV003 f m v o ho ap
    obtain ⟨key,assessed,_,_,crit,_⟩ := of_decide_eq_true ver
    obtain ⟨rep,_,_,_,_,sign,_,_,_,_,_,_,exceptions⟩ := tests
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,aligned⟩ := v.aligned
    exact ⟨t,p,c,stock,exceptions,o,ho,ap,e,mem,ver,key.trans rep.symm,
      assessed.trans t.symm,crit.trans ((spec o ho).trans c.symm),
      (aligned e mem key).1,by rw [sign]; exact independent⟩
  | 8 =>
    obtain ⟨two,lim,gone⟩ := releases archive
    exact ⟨two,lim,capacity archive,archive.2.1.2.2.2.2.2,archive.2.2.1.2.2.2.2.2,gone⟩
  | 9 =>
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,archived,_⟩ := v.del
    obtain ⟨_,_,_,_,_,after,_⟩ := archive
    refine ⟨⟨m.del.retainedArtifact,archived,v.bytes⟩,after,fun t h k =>
      ⟨(releases v.room.2.2.2.2.2).2.2 t h,retained v.room.2.2.2.2.2 tests t h k⟩,?_⟩
    intro k hk rs missing admitted
    obtain ⟨_,_,_,_,_,_,_,_,_,_,_,_,perm⟩ := admitted.1
    exact missing (perm.mem_iff.mp hk)
  | 10 =>
    obtain ⟨base,_,_,covers⟩ := Common.deriveWR010 _ _ v
    obtain ⟨prev,_⟩ := Common.deriveOPS005 _ _ v
    obtain ⟨g,mem,key,src,ne,principal,scope,action,_,current,_⟩ := Common.deriveMUT003 _ _ v
    have recovery := v.ops.recovery
    simp only [Ops.recoveryCheck,Bool.and_eq_true_iff,decide_eq_true_eq] at recovery
    obtain ⟨⟨_,_,_,_,_,_,_,_,_,settled⟩,_⟩ := recovery
    exact ⟨archive.2.2.2.2.2.2.2,base,covers,prev,settled,g,mem,key.trans authId.symm,
      src.trans issuer.symm,src,fun h => ne (h.trans base),current,
      principal.trans actor.symm,action.trans op.symm,scope.trans sc.symm⟩
  | 0 => trivial
  | _+11 => trivial

theorem live : guard frame Common.demo = true := by decide
def withEdges (edges : List (Key × Key)) : Common.Model :=
  {Common.demo with room := {Room.demo with edges := edges}}

-- A reference table can have an orphan source that is outside the earlier
-- entrypoint closure. Full-table checking disallows this extra row.
def orphan := withEdges ((hidden,tool) :: Room.demo.edges)
theorem controls :
    Common.Valid frame orphan ∧ guard frame orphan = false ∧
    ¬ Room.Valid frame (withEdges [(frame.artifact,tool),(tool,hidden)]).room ∧
    ¬ Room.Valid frame {Room.demo with register := Room.demo.register.dropLast} ∧
    (∀ op who, permits frame Room.demo frame.scope frame.scope op who = false) ∧
    ¬ Room.Valid frame {Room.demo with consent := {Room.demo.consent with issuerBase := frame.target}} := by
  have localOK : Room.Valid frame orphan.room := by
    unfold Room.Valid Inventory Integrity Authority Supply Tests Archive LeaseOK
    simp only [orphan,withEdges,Room.demo,List.forall_mem_cons,List.not_mem_nil,false_implies,implies_true]
    repeat' first | apply And.intro | decide
  refine ⟨{Common.live with room := localOK},by decide,missingTransitive,?_,
    (derive frame Common.demo Common.live live 4).2.2.2,selfIssued⟩
  exact (derive frame Common.demo Common.live live 9).2.2.2 interpreter (by decide) _ (by decide)

end UIF.RefineRoom
#print axioms UIF.RefineRoom.exactRow
#print axioms UIF.RefineRoom.capacity
#print axioms UIF.RefineRoom.derive
#print axioms UIF.RefineRoom.live
#print axioms UIF.RefineRoom.controls
