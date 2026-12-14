import Readback

namespace UIF.RefineDel
open Shared Del
set_option autoImplicit false

/- This common instance carries an instantiated mandatory criterion and a
   declared conforming machine. Their presence does not imply a passing
   measurement, a promotion, or an entitlement to publish. -/
def guard (f : Shared.Frame) (m : Common.Model) : Bool :=
  decide (m.del.audit.tests = [required f m.del.order m.del.criterion] ∧
    m.del.machine.capability = m.del.requiredCapability ∧
    m.del.machine.transform = m.del.transformation ∧
    m.del.machine.observation = m.del.observation)

theorem live : guard Shared.frame Common.demo = true := by decide +kernel

theorem tasks (os : List Order) (h : os.Nodup) :
    (os.flatMap expand).Nodup := by
  induction os with
  | nil => simp
  | cons o os ih =>
    obtain ⟨out,ok⟩ := List.nodup_cons.mp h
    rw [List.flatMap_cons,List.nodup_append]
    refine ⟨by simp [expand,work],ih ok,?_⟩
    intro a ha b hb eq
    obtain ⟨p,hp,hh⟩ := List.mem_flatMap.mp hb
    have diff : o ≠ p := fun e => out (e.symm ▸ hp)
    subst b
    simp [expand] at ha hh
    rcases ha with rfl|rfl <;> simp [workUnique,diff] at hh

theorem collision (d : Directory) (k l : Locator) (i : Nat)
    (hk : resolve d k = some i) (hl : resolve d l = some i)
    (sys : k.system = l.system) (sc : k.scope = l.scope) : k = l := by
  cases k; cases l
  simp only at sys sc
  subst_vars
  exact congrArg (fun x => Locator.mk _ _ x) (noCollision _ _ _ _ _ _ hk hl)

def rejected (f : Frame) (d : Model) : Prop :=
  credit f d.order d.criterion d.audit = false ∧
  promote f d = f.prior ∧ publish f d = false

theorem reject (f : Frame) (s : sound f) (d : Model)
    (bad : credit f d.order d.criterion d.audit = false) : rejected f d := by
  have ne : f.prior ≠ f.target := fun eq => Nat.ne_of_lt s.2.2.1 (congrArg Key.rev eq)
  exact ⟨bad,by simp [promote,bad],by simp [publish,promote,bad,ne]⟩

def duty (f : Shared.Frame) (m : Common.Model) (n : Nat) : Prop :=
  let d := m.del
  match n with
  | 1 => Del.duty 1 f d ∧
      ∀ os : List Order, os.Nodup → ∀ rows : List WorkKey, rows.Perm (os.flatMap expand) →
        rows.Nodup ∧ ∀ w ∈ rows, ∃ o ∈ os, ∃ t, w = work o t
  | 2 => d.audit.tests = [⟨f.criterion,work d.order .training,d.criterion,some true,true⟩] ∧
      ∀ a : Audit, a.tests ≠ [required f d.order d.criterion] →
        rejected f {d with audit := a}
  | 3 => Del.duty 3 f d ∧ ∀ k l i, resolve d.directory k = some i →
      resolve d.directory l = some i → k.system = l.system → k.scope = l.scope → k = l
  | 4 => Del.duty 4 f d ∧
      ∀ x r i, retry d.directory d.journal (operation f) x = (.replay r i,d.journal) ↔
        x = d.journal.sent ∧ r = d.journal.receipt ∧ i = d.journal.externalId
  | 5 => Del.duty 5 f d ∧
      (∀ a, credit f d.order d.criterion a = true ↔
        a.tests = [required f d.order d.criterion] ∧ a.observed.evidence = f.evidence ∧
        a.observed.candidate = f.target ∧ a.observed.criterion = f.criterion ∧
        d.criterion.context = f.context ∧ a.observed.context = f.context ∧
        a.observed.procedure = d.criterion.procedure ∧ a.observed.start ≤ f.valid ∧
        f.valid < a.observed.stop ∧ a.observed.recorded ≤ f.known ∧
        a.observed.measuredMinutes ≤ d.criterion.limitMinutes ∧
        a.observed ∈ a.integrityChecked ∧ a.effective ≠ [] ∧
        ∀ r ∈ a.effective, r = ⟨a.observed,f.assessor,f.authority,true⟩) ∧
      ∀ a : Audit, (a.observed.stop ≤ f.valid ∨ ∃ r ∈ a.effective, r.supports = false) →
        ∀ b, rejected f {d with audit := {a with closed := b}}
  | 6 => Del.duty 6 f d ∧
      d.retainedArtifact.map UInt8.toNat = m.room.primary.contents ∧
      ∀ r : Repo, r.archived.lookup d.release.source = some d.retainedSource →
        r.archived.lookup d.release.artifact = some d.retainedArtifact →
        retrieve d.release r = some (d.retainedSource,d.retainedArtifact)
  | 7 => Del.duty 7 f d ∧
      ∀ prior grants ads a,
        let x := {d with priorAdmissions := prior, grants := grants, admissions := ads, audit := a}
        (f.prior ∉ prior ∨ permit f .admit ∉ grants ∨ admission f ∉ ads) →
        promote f x = f.prior ∧ publish f x = false
  | 8 => d.machine = contract f d ∧
      (∀ machine grants,
        publish f {d with machine := machine, grants := grants} = true ↔
          machine = contract f d ∧ permit f .publish ∈ grants ∧
          f.prior ∈ d.priorAdmissions ∧ permit f .admit ∈ grants ∧
          credit f d.order d.criterion d.audit = true ∧ admission f ∈ d.admissions) ∧
      (∃ g ∈ m.mutation.grants, Mut.permits f m.mutation g = true) ∧
      ∀ head, Mut.check f {m.mutation with grants := []} head = false
  | _ => True

theorem derive (f : Shared.Frame) (m : Common.Model) (v : Common.Valid f m)
    (ok : guard f m = true) (n : Nat) : duty f m n := by
  obtain ⟨tests,cap,tr,obs⟩ := of_decide_eq_true ok
  unfold duty
  dsimp only
  split
  · refine ⟨Common.deriveDEL001 f m v,?_⟩
    intro os h rows perm
    refine ⟨perm.nodup_iff.mpr (tasks os h),?_⟩
    intro w hw
    obtain ⟨o,mem,inorder⟩ := List.mem_flatMap.mp (perm.mem_iff.mp hw)
    refine ⟨o,mem,?_⟩
    simp [expand] at inorder
    rcases inorder with eq|eq
    · exact ⟨.training,eq⟩
    · exact ⟨.notice,eq⟩
  · refine ⟨tests,?_⟩
    intro a bad
    apply reject f v.ok
    simp [credit,bad]
  · exact ⟨Common.deriveDEL003 f m v,collision _⟩
  · have h := Common.deriveDEL004 f m v
    refine ⟨h,?_⟩
    intro x r i
    constructor
    · intro replay
      obtain ⟨_,a,_,b,c⟩ := (exactReplay _ _ _ _ _ _).mp replay
      exact ⟨a,b.symm,c.symm⟩
    · rintro ⟨rfl,rfl,rfl⟩
      exact h.1
  · refine ⟨Common.deriveDEL005 f m v,?_,?_⟩
    · intro a
      simp [credit,fits,List.all_eq_true,and_assoc]
    · intro a fail b
      apply reject f v.ok
      change credit f m.del.order m.del.criterion a = false
      rcases fail with late|⟨r,mem,neg⟩
      · exact expired _ _ _ _ late
      · exact conflictBlocks _ _ _ _ _ mem neg
  · refine ⟨Common.deriveDEL006 f m v,v.bytes,?_⟩
    intro r s a
    simp [retrieve,s,a]
  · refine ⟨Common.deriveDEL007 f m v,?_⟩
    intro prior grants ads a missing
    have ne : f.prior ≠ f.target := fun eq => Nat.ne_of_lt v.ok.2.2.1 (congrArg Key.rev eq)
    rcases missing with h|h|h <;> simp [publish,promote,h,ne]
  · refine ⟨?_,?_,(Mut.governing f m.mutation v.mutation).2.2.2.1,by simp [Mut.check]⟩
    · obtain ⟨_,_,_,op,_,_,_,_,_,pin,_,_,_,_,_,_,_,mo,ma⟩ := v.del
      unfold contract
      rw [← cap,← tr,← obs,← op,← mo]
      have art : m.del.machine.artifact = f.artifact := by rw [ma,pin]
      rw [← art]
    · intro machine grants
      rw [publishGate,stages _ _ v.ok]
      rfl
  · trivial

theorem controls :
    guard frame {Common.demo with del := {Del.demo with audit := {Del.demo.audit with tests := []}}} = false ∧
    guard frame {Common.demo with del := {Del.demo with machine := {Del.demo.machine with transform := source}}} = false ∧
    rejected frame {Del.demo with audit := {Del.demo.audit with effective := [review,conflicting]}} ∧
    publish frame Del.demo = true ∧
    publish frame {Del.demo with admissions := [{admission frame with manifest := source}]} = false ∧
    publish frame {Del.demo with grants := [permit frame .admit]} = false := by
  unfold rejected
  decide +kernel

end UIF.RefineDel
#print axioms UIF.RefineDel.live
#print axioms UIF.RefineDel.tasks
#print axioms UIF.RefineDel.collision
#print axioms UIF.RefineDel.reject
#print axioms UIF.RefineDel.derive
#print axioms UIF.RefineDel.controls
