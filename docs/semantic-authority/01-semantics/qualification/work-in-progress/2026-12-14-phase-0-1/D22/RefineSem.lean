import Readback
import Handoff
namespace UIF.RefineSem
open Shared Sem
set_option autoImplicit false

-- The review list is the effective list for the selected decision.
-- Never choose just a positive statement when the same reviewer gives
-- an incompatible disposition at the same cut for that prior meaning.
def relevant (f : Frame) (m : Common.Model) (r : Migration) :=
  decide (r.cut = f ∧ r.reviewer = f.assessor ∧ r.fromMeaning = m.sem.old.meaning)
def guard (f : Frame) (m : Common.Model) : Bool :=
  decide (m.sem.old.meaning = m.sem.next.meaning) ||
    (m.sem.reviews.filter (relevant f m)).all fun r =>
      r.lossless && decide (r.toMeaning = m.sem.next.meaning)

theorem meaning (f : Frame) (m : Common.Model) (v : Common.Valid f m)
    (a b : Entry) (u : a ∈ m.sem.past) (w : b ∈ m.sem.past)
    (eq : address a = address b) : a = b := by
  have diff := (Common.deriveSEM001 f m v).2.2.1
  rw [v.sem.archive] at u w
  simp only [List.mem_cons,List.not_mem_nil,or_false] at u w
  rcases u with rfl|rfl <;> rcases w with rfl|rfl
  · rfl
  · exact False.elim (diff eq)
  · exact False.elim (diff eq.symm)
  · rfl

theorem activeTest (f : Frame) (x : Test) (onDuty : x.powered = true) :
    accepts f x = true ↔ ∃ p, x.pressures = [p] ∧ 40 ≤ p ∧ p ≤ 80 ∧
      x.reference = (.calibration,f.evidence) := by
  simp only [accepts,onDuty,ite_true,decide_eq_true_eq]
  constructor
  · rintro ⟨lo,hi,valid,ref⟩
    obtain ⟨p,eq⟩ := List.length_eq_one_iff.mp (Nat.le_antisymm hi lo)
    have h := valid p (by simp [eq])
    exact ⟨p,eq,h.1,h.2,ref⟩
  · rintro ⟨p,eq,lo,hi,ref⟩
    simp [eq,lo,hi,ref]

def typedRows (f : Frame) (m : Common.Model) :=
  ∀ g ty roles xs, Binding.honour f m g ty roles xs →
    ∀ cs, Binding.Equivalent cs (Binding.project xs) →
      (xs.map Binding.Row.occurrence).map (Binding.recover cs) = xs.map some ∧
      ∀ r ∈ xs, r.tuple = f.operation ∧ ∃ s ∈ roles, s.ownerType = ty ∧
        r.role = s.id ∧ ∃ a, Binding.selected f g r.person = [a] ∧ Binding.eligible g a ∧
         Binding.Reaches g a.typeId s.participantType ∧ Binding.Reaches g a.typeId s.referenceType

-- Include the evaluation cut in the canonical identity. The inner
-- compiler is extensional on unordered declarations, not on ordered terms.
def canonical (f : Frame) (rules : List Key) := (f,Sem.compile f rules)
theorem canonicalIff (f g : Frame) (xs ys : List Key) :
    canonical f xs = canonical g ys ↔ f = g ∧ ∀ k, k ∈ xs ↔ k ∈ ys := by
  simp only [canonical,Prod.mk.injEq]
  apply and_congr_right
  rintro rfl
  exact compilation .. 

section Cycles
open Inference
variable {n : Nat}
-- A set of signed conclusions has no external support when none are
-- initially established and every derivation of a member requires a
-- positive read of another member. An explicit negative bit is also a read.
def unsupported (w : Snapshot n) (m : Common.Model) (u : Signed n → Prop) :=
  (∀ a, u a → Inference.initial w m a = false) ∧
    ∀ r ∈ w.program.rules, u r.head → ∃ b, u b ∧ Test.has b ∈ r.body

theorem unfounded (w : Snapshot n) (m : Common.Model) (u : Signed n → Prop)
    (no : unsupported w m u) (k : Nat) :
    ∀ a, u a → stages w.program (Inference.initial w m) k a = false := by
  induction k with
  | zero => exact no.1
  | succ k ih =>
    let start := stages w.program (Inference.initial w m) k
    let p := layer w.program k
    suffices ∀ i a, u a → iterate p start i a = false from this (2*n)
    intro i
    induction i with
    | zero => exact ih
    | succ i all =>
      intro a ua
      apply Bool.eq_false_iff.mpr
      intro h
      rcases (produced p (iterate p start i) a).mp h with old|⟨r,mem,eq,body⟩
      · exact Bool.false_ne_true ((all a ua).symm.trans old)
      · obtain ⟨b,ub,inside⟩ := no.2 r (List.mem_filter.mp mem).1 (eq.symm ▸ ua)
        exact Bool.false_ne_true ((all b ub).symm.trans (body _ inside))

theorem noCycle (w : Snapshot n) (m : Common.Model) (u : Signed n → Prop)
    (no : unsupported w m u) (budget : Nat) (i : Fin n) (inside : u (i,true)) :
    credit (solve w m budget i) = false := by
  unfold solve
  split
  · rw [view,unfounded w m u no _ _ inside]
    rfl
  · rfl
end Cycles

def duty (f : Frame) (m : Common.Model) (n : Nat) : Prop := match n with
  | 1 => subject m.sem.old = subject m.sem.next ∧ address m.sem.old ≠ address m.sem.next ∧
         (∀ a ∈ m.sem.past, ∀ b ∈ m.sem.past, address a = address b → a.meaning = b.meaning) ∧
         ∀ a : Entry, ∀ loc, address {a with locator := loc} = address a
  | 2 => (∃ p, m.sem.test.pressures = [p] ∧ 40 ≤ p ∧ p ≤ 80 ∧
            m.sem.test.reference = (.calibration,f.evidence)) ∧
         (∀ x : Test, x.powered = true → (accepts f x = true ↔
            ∃ p, x.pressures = [p] ∧ 40 ≤ p ∧ p ≤ 80 ∧ x.reference = (.calibration,f.evidence))) ∧
         ∀ x : Test, x.powered = false → (accepts f x = true ↔ x.pressures = [])
  | 3 => typedRows f m ∧
         (∀ xs ys : List Deal, (xs.map tuple).Perm (ys.map tuple) ↔ xs.Perm ys) ∧
         ∀ (T : Type) (encode : Handoff.Pop → T),
           (∀ p q, Handoff.samePairs p q → encode p = encode q) →
           ¬ ∃ decode : T → Handoff.Pop, ∀ p, (decode (encode p)).Perm p
  | 4 => (∀ (g : Frame) (a : Nat) (b : Bool) (k : Key) (o t v : Nat),
           fact f (.statement a b) ≠ fact g (.definition k) ∧
           fact f (.statement a b) ≠ fact g (.reading o t v)) ∧
         m.ops.observation ∈ m.ops.observedArchive ∧ m.ops.observation.target = f.target ∧
         m.ops.observation.context = f.context ∧ m.ops.observation.scope = f.scope ∧
         m.ops.observation.surveyor = f.assessor ∧ m.ops.observation.surveyor ≠ f.actor ∧
         m.ops.observation.sampled = f.valid ∧ m.ops.observation.origin = .measured
  | 5 => Handoff.allStates.Nodup ∧ (∀ r, r ∈ Handoff.allStates) ∧
         (∀ r, credit r = true ↔ r = .support true false) ∧
         observe [] ≠ observe [false] ∧ credit (observe []) = false ∧
         (∀ xs, true ∈ xs → false ∈ xs → credit (observe xs) = false) ∧
         (credit (observe m.sem.observations) = true ↔
           true ∈ m.sem.observations ∧ false ∉ m.sem.observations)
  | 6 => m.sem.imported = f.prior ∧ m.sem.extension.subject ≠ f.prior.subject ∧
         (m.sem.old.meaning ≠ m.sem.next.meaning →
           let selected := m.sem.reviews.filter (relevant f m)
           selected ≠ [] ∧ ∀ r ∈ selected, r.cut = f ∧ r.fromMeaning = m.sem.old.meaning ∧
             r.toMeaning = m.sem.next.meaning ∧ r.reviewer = f.assessor ∧
             r.reviewer ≠ f.actor ∧ r.lossless = true)
  | 7 => (∀ xs, m.sem.rules.Perm xs → canonical m.sem.cut m.sem.rules = canonical f xs) ∧
         ∀ g ys, canonical m.sem.cut m.sem.rules = canonical g ys ↔
           f = g ∧ ∀ k, k ∈ m.sem.rules ↔ k ∈ ys
  | 8 => Sem.duty 8 f m.sem ∧
         (∀ x : Inventory, (∃ b ∈ x.bins, ∀ s ∈ x.stock, s.1 ≠ b) → (infer x).1 = false) ∧
         ∀ n (w : Inference.Snapshot n) b i,
           (w.dependenciesClosed = false ∨ w.domainClosed = false ∨ w.evidenceClosed = false →
             Inference.solve w m b i = .unknown) ∧
           ∀ u, unsupported w m u → u (i,true) → credit (Inference.solve w m b i) = false
  | _ => True

theorem derive (f : Frame) (m : Common.Model) (v : Common.Valid f m)
    (ok : guard f m = true) (n : Nat) : duty f m n := by
  by_cases bound : n = 1 ∨ n = 2 ∨ n = 3 ∨ n = 4 ∨ n = 5 ∨ n = 6 ∨ n = 7 ∨ n = 8
  · rcases bound with rfl|rfl|rfl|rfl|rfl|rfl|rfl|rfl <;> simp only [duty]
    · obtain ⟨_,same,distinct,_⟩ := Common.deriveSEM001 f m v
      exact ⟨same,distinct,fun a ha b hb eq =>
        congrArg Entry.meaning (meaning f m v a b ha hb eq),fun _ _ => rfl⟩
    · exact ⟨(Common.deriveSEM002 f m v).2,activeTest f,
        fun x off => by simp [accepts,off]⟩
    · exact ⟨fun g ty roles xs => Binding.joint f m g ty roles xs v,
        Handoff.exactTuples, fun _ => Handoff.insufficient⟩
    · obtain ⟨source,target,_,ctx,scope,survey,_,time,_,_,kind⟩ :=
        of_decide_eq_true v.ops.sample
      exact ⟨by intros; simp [fact],source,target,ctx,scope,survey,
        survey ▸ v.ok.2.2.2.1.symm,time,kind⟩
    · obtain ⟨nd,all,qual⟩ := Handoff.exhaustive
      exact ⟨nd,all,qual,by decide,rfl,fun xs _ neg => by simp [credit,observe,neg],
        (Common.deriveSEM005 f m v).2.2⟩
    · obtain ⟨_,old,diff,_⟩ := Common.deriveSEM006 f m v
      refine ⟨old,diff,?_⟩
      intro changed
      have permit := v.sem.compatibility.resolve_left changed
      rw [v.sem.binding] at permit
      have all := (Bool.or_eq_true_iff.mp ok).resolve_left
        (fun same => changed (of_decide_eq_true same))
      refine ⟨List.ne_nil_of_mem (List.mem_filter.mpr ⟨permit,by simp [relevant]⟩),?_⟩
      intro r hr
      obtain ⟨cut,who,source⟩ := of_decide_eq_true (List.mem_filter.mp hr).2
      obtain ⟨lossless,target⟩ := (Bool.and_eq_true ..).mp (List.all_eq_true.mp all r hr)
      exact ⟨cut,source,of_decide_eq_true target,who,who ▸ v.ok.2.2.2.1.symm,lossless⟩
    · rw [v.sem.binding]
      exact ⟨fun xs per => (canonicalIff ..).mpr ⟨rfl,fun _ => per.mem_iff⟩,
        fun _ _ => canonicalIff ..⟩
    · refine ⟨Common.deriveSEM008 f m v,?_,?_⟩
      · rintro x ⟨b,need,missing⟩
        apply Bool.eq_false_iff.mpr
        intro yes
        obtain ⟨q,mem,_⟩ := noMissingBin x yes b need
        exact missing _ mem rfl
      · intro k w budget i
        refine ⟨?_,fun u no => noCycle w m u no budget i⟩
        intro missing
        apply (Inference.failsClosed w m budget i ?_).1
        grind
  · unfold duty
    split <;> first | trivial | omega

theorem live : guard frame Common.demo = true := by decide

-- Original admissibility accepts one favourable record in the presence of
-- an opposite record at the identical cut. The guard tests all such rows.
def opposed := {Common.demo with sem := {Common.demo.sem with reviews :=
  ⟨frame,11,13,frame.assessor,true⟩ :: Common.demo.sem.reviews}}
theorem controls :
    Common.Valid frame opposed ∧ guard frame opposed = false ∧
    accepts frame {Sem.demo.test with pressures := []} = false ∧
    accepts frame {Sem.demo.test with pressures := [81]} = false ∧
    canonical frame Sem.demo.rules ≠ canonical {frame with policy := frame.authority} Sem.demo.rules ∧
    Inference.solve Inference.Example.snap Common.demo 16 2 = .support false false ∧
    Inference.solve {Inference.Example.snap with domainClosed := false}
      Common.demo 16 3 = .unknown := by
  refine ⟨{Common.live with sem := by constructor <;> decide},by decide,by decide,by decide,?_,
    by decide +kernel,by decide +kernel⟩
  intro eq
  exact (by decide : frame ≠ {frame with policy := frame.authority}) ((canonicalIff ..).mp eq).1

end UIF.RefineSem
#print axioms UIF.RefineSem.meaning
#print axioms UIF.RefineSem.activeTest
#print axioms UIF.RefineSem.canonicalIff
#print axioms UIF.RefineSem.unfounded
#print axioms UIF.RefineSem.noCycle
#print axioms UIF.RefineSem.derive
#print axioms UIF.RefineSem.live
#print axioms UIF.RefineSem.controls
