import Refinement
namespace UIF.ViewBasis
open Shared Spine ApprovedViews
set_option autoImplicit false

-- A reference is identified by the exact key and effective start time.
-- No additional payload is made visible. For the prior and root this
-- time is the effective start of the independently held authority pin.
def view (source : Key × Nat) : ReviewEntry :=
  ⟨Interfaces.ref source.1,source.2,[],""⟩
def read (e : ReviewEntry) := (Interfaces.address e.reference,e.effectiveAt.toNat)
def chain (a : Trial) (h : Dossier.Held) : List (Key × Nat) :=
  let t := a.prior.authority
  let ops := h.model.ops
  [(h.model.gov.grant.prior,t.first),
   (h.model.mutation.submitted.root,t.first),
   (t.grant.id,t.grant.first),
   (ops.parent.id,ops.parent.start),
   (ops.child.id,ops.child.start)]

def authority (a : Trial) : List ApprovedViews.ReviewEntry :=
  a.held.files.flatMap (fun h => (chain a h).map view)
def evidence (a : Trial) : List ApprovedViews.ReviewEntry :=
  a.held.files.flatMap ProofRelease.entries

theorem readView (x : Key × Nat) : read (view x) = x := by
  simp [read,view,Interfaces.ref,Interfaces.address]

theorem ordered (a : Trial) :
    (authority a).map read = a.held.files.flatMap (chain a) ∧
    (evidence a).map read = a.held.files.flatMap (fun h =>
      (h.records.observations.filter (ProofRelease.linked h)).map (fun r => (r.source,r.start))) := by
  constructor
  · simp [authority,List.map_flatMap,List.map_map,Function.comp_def,readView]
  · simp [evidence,ProofRelease.entries,ProofRelease.entry,List.map_flatMap,List.map_map,
      Function.comp_def,read,Interfaces.ref,Interfaces.address]

theorem activeFiles (a : Trial) (ok : accept a = true) :
    (a.held.files.map Dossier.Held.index).Nodup ∧
    (a.held.files.map Dossier.Held.index).Perm
      ((Dossier.active a.packet.entries.manifest).map Population.Duty.index) := by
  have yes := ((Parents.exact ..).mp ok).1
  exact ⟨(AllCriteria.fromRecords _ _ _ yes).1,((AllCriteria.exact ..).mp yes).1.2.2.2.1.1⟩

theorem evidenceExact (a : Trial) (ok : accept a = true) (k : Key) :
    k ∈ (evidence a).map (fun e => Interfaces.address e.reference) ↔
      ∃ h ∈ a.held.files, ProofRelease.listed h k := by
  rw [evidence,List.map_flatMap,List.mem_flatMap]
  have yes := Parents.localCheck _ _ _ _ _ ok
  have per (h : Dossier.Held) (member : h ∈ a.held.files) :
      k ∈ (ProofRelease.entries h).map (fun e => Interfaces.address e.reference) ↔
        ProofRelease.listed h k := by
    obtain ⟨_,_,_,_,_,o,_,raw⟩ := ProofHistory.matched _ _ _ _ yes h member
    exact (ProofRelease.evidenceIff h k).trans (ProofRelease.complete h o raw.2.1 k)
  exact ⟨fun ⟨h,m,e⟩ => ⟨h,m,(per h m).mp e⟩,fun ⟨h,m,e⟩ => ⟨h,m,(per h m).mpr e⟩⟩

theorem timeExact (a : Trial) (e : ReviewEntry) :
    e ∈ evidence a ↔ ∃ h ∈ a.held.files, ∃ r ∈ h.records.observations,
      (∃ l ∈ h.selection.links, r.source ∈ l.refs ∧
        Objections.eligible h.pin.cut h.selection h.records l r.source r) ∧
      e = view (r.source,r.start) := by
  simp [evidence,ProofRelease.entries,ProofRelease.linked,ProofRelease.entry,view,
    List.any_eq_true,and_assoc]

def fixed (a : Trial) : List (Key × Nat) :=
  let t := a.prior.authority
  [((cut a).prior,t.first),(t.root,t.first),((cut a).authority,t.grant.first),
   (a.prior.parent.id,a.prior.parent.start),(a.prior.child.id,a.prior.child.start)]

theorem fileChain (a : Trial) (ok : accept a = true) (h : Dossier.Held) (mem : h ∈ a.held.files) :
    chain a h = fixed a ∧ ProofGrants.rights (cut a) h.model.ops ∧
    h.model.ops.parent = a.prior.parent ∧ h.model.ops.child = a.prior.child ∧
    a.prior.authority.grant ∈ h.model.mutation.grants ∧
    h.model.gov.grant.prior ≠ (cut a).target := by
  have yes := Parents.localCheck _ _ _ _ _ ok
  obtain ⟨c,_,s,_,_,o,_,raw⟩ := ProofHistory.matched _ _ _ _ yes h mem
  obtain ⟨bound,pins,common⟩ := (Parents.derive _ _ _ _ _ ok).priorGrant
  obtain ⟨_,prior,ne,auth,_,_,_,_,_,_,_,_,_,key,_⟩ := bound
  obtain ⟨parent,child,_⟩ := common h mem
  obtain ⟨root,_,_,_,single,_⟩ := pins h mem
  have gov := (ProofAuthority.dossier (fun eq => ne (prior.trans eq)) raw).2.1
  have gp := congrArg Gov.Grant.prior gov
  change h.model.gov.grant.prior = (cut a).prior at gp
  have rights := ((ProofGrants.derive _ _ _ _ yes).2.2.2.1 h mem).1
  have linked : a.prior.authority.grant ∈ h.model.mutation.grants.filter
      (fun g => decide (g.id = a.prior.authority.authority)) := by rw [single];simp
  exact ⟨by simp [chain,fixed,root,gp,parent,child,key,auth],rights,parent,child,
      (List.mem_filter.mp linked).1,fun eq => ne (prior.trans (gp.symm.trans eq))⟩

theorem authorityExact (a : Trial) (ok : accept a = true) :
    (authority a).map read = a.held.files.flatMap (fun _ => fixed a) ∧
    ProofAuthority.bound (cut a) a.prior.authority ∧
    ProofGrants.narrows a.prior.parent a.prior.child ∧
    ProofGrants.usable (cut a) a.file.model.ops a.prior.parent ∨
    a.file ∉ a.held.files := by
  by_cases mem : a.file ∈ a.held.files
  · obtain ⟨_,rights,parent,child,_⟩ := fileChain a ok a.file mem
    refine Or.inl ⟨?_,(Parents.derive _ _ _ _ _ ok).priorGrant.1,?_,?_⟩
    · rw [(ordered a).1]
      exact List.flatMap_congr fun h m => (fileChain a ok h m).1
    · rw [← parent,← child]; exact rights.2.1
    · rw [← parent];exact rights.2.2.2.2.2.2.2.2.2.1
  · exact Or.inr mem
end UIF.ViewBasis
