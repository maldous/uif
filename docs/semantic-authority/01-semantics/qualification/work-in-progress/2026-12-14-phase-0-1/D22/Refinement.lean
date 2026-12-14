import Crosswalk
namespace UIF.Refinement
open Shared Spine Crosswalk

def requirements (a : Trial) :=
  Parents.records (cut a) a.prior a.held a.register a.packet ∧
  tests (cut a) a.file.model = true

theorem exact (a : Trial) : check a = true ↔ requirements a := by
  rw [check,Bool.and_eq_true_iff,accept,Parents.exact];rfl

-- The parent conclusions, all governing fragments and the effective
-- requirement/control pair refer to the same selected case and dossier.
def result (a : Trial) :=
  let x := subject a
  let m := assembled a
  Bundle.Valid x m ∧
  (∀ k, Catalogue.duty x m k) ∧
  (∀ p, Catalogue.parentCase x m p ∧ meaning a p) ∧
  (∃ d, Correspondence.effective x m (Assurance.requirement d) = true ∧
    Correspondence.effective x m (Assurance.control d) = true) ∧
  (∀ d, Correspondence.effective x m d = true ↔ Correspondence.passed x m d ∧
     Correspondence.positiveCensus x.pin.cut m.temporal) ∧
  ∃ e ∈ x.model.gov.evidence, Gov.verified x.pin.cut x.model.gov x.packet.selected.origin e = true ∧
    e.id = m.temporal.evidence.source ∧
    ∃ l ∈ x.packet.packet, Objections.fromGov x.pin.cut e l ∈ x.packet.held.observations ∧
      ∃ p, (p,l.assessment.revision,e.id) ∈ m.carriers.graph ∧
        Carriers.reaches m.carriers.tree p (l.assessment.revision,e.id)

theorem derive (a : Trial) (b : Background a) (r : requirements a) : result a := by
  have ok := (exact a).mpr r
  have yes := (Bool.and_eq_true_iff.mp ok).1
  have v := reconstitute a b yes
  obtain ⟨ks,ps,_⟩ := whole a b yes
  have u : Correspondence.Inputs (subject a) (assembled a) :=
    ⟨v.records,v.ontology,v.evolution,v.assurance,v.temporal,v.evaluation,
      v.carriers,v.measures,v.base,v.grant,v.delta⟩
  exact ⟨v,ks,fun p => ⟨ps p,Crosswalk.derive a b ok p⟩,
    (Correspondence.positiveIff _ _ u).mp v,Correspondence.approvalIff _ _ u,
    Correspondence.nestedEvidence _ _ v⟩

theorem combined :
    (∃ a, Background a ∧ requirements a ∧ result a) ∧
    ¬ ∃ a, Background a ∧ requirements a ∧ ¬ result a := by
  have r := (exact sample).mp Crosswalk.live
  refine ⟨⟨sample,source,r,derive _ source r⟩,?_⟩
  rintro ⟨a,b,h,no⟩
  exact no (derive a b h)

def authorised (p : Permission.Pin) (xs : List Permission.Row) :=
  let q := Readback.query
  Permission.evidence q p xs ∧ Consent.bound q.cut p.policy p.instrument.policy ∧
    Quorum.priorClean p.policy.decisions

theorem projection (a : Trial) (p : Permission.Pin) (xs : List Permission.Row) :
    Readback.showApproval p xs (check a) = some true ↔
      authorised p xs ∧ requirements a := by
  rw [Readback.exact,exact];rfl

theorem published (a : Trial) (b : Background a) (p : Permission.Pin)
    (xs : List Permission.Row) (same : cut a = Readback.query.cut)
    (ok : Readback.showApproval p xs (check a) = some true) :
    authorised p xs ∧ a.prior.authority.cut = Readback.query.cut ∧ result a := by
  obtain ⟨auth,r⟩ := (projection ..).mp ok
  exact ⟨auth,r.1.2.2.1.1.trans same,derive a b r⟩

def replace (m : Common.Model) :=
  let h := {AllCriteria.first with model := m}
  {sample with file := h, held := {sample.held with files := [h,AllCriteria.next]}}

def opposed := replace {Objections.clean with sem :=
  {Objections.clean.sem with reviews := RefineSem.opposed.sem.reviews}}
def missing := replace {Objections.clean with del := RefineMut.unadmitted.del}

theorem separation :
    accept opposed = true ∧ check opposed = false ∧
    accept missing = true ∧ check missing = false ∧
    Readback.showApproval (Permission.samplePin Readback.query)
      (Permission.supplied Readback.query) (check sample) = some true := by
  simp only [Readback.field]
  decide +kernel
end UIF.Refinement
#print axioms UIF.Refinement.exact
#print axioms UIF.Refinement.derive
#print axioms UIF.Refinement.combined
#print axioms UIF.Refinement.projection
#print axioms UIF.Refinement.published
#print axioms UIF.Refinement.separation
namespace UIF.Refinement
open Shared Spine Crosswalk
theorem heldOpposition : Background opposed :=
  ⟨List.mem_cons_self,List.mem_cons_self,rfl,
    {Objections.cleanValid with sem := by constructor <;> decide +kernel},
    Bundle.live.ontology,(by constructor <;> decide +kernel),Bundle.live.evaluation,Bundle.live.carriers,
    Bundle.live.measures,Bundle.live.base,Bundle.live.grant,Bundle.live.delta⟩
theorem alreadyExcluded : ¬ Background missing := by
  intro b
  have no : Del.promote (cut missing) missing.file.model.del ≠ (cut missing).target := by decide +kernel
  exact no b.evolution.promotion

-- The earlier profile still required an independent migration tied to
-- these exact editions. The stricter consensus rule is not that duty.
theorem qualified (a : Trial) (b : Background a) :
    let m := a.model.evolution.migration
    m.fromKey = (cut a).prior ∧ m.toKey = (cut a).target ∧
    m.oldMeaning = a.file.model.sem.old.meaning ∧ m.newMeaning = a.file.model.sem.next.meaning ∧
    m.decision = .lossless ∧ m.reviewer = (cut a).assessor ∧ m.requalified = true :=
  of_decide_eq_true (Bool.and_eq_true_iff.mp b.evolution.migration).1

theorem independent :
    Bundle.Valid (subject opposed) (assembled opposed) ∧
    ¬ RefineSem.duty (cut opposed) opposed.file.model 6 ∧
    ¬ Background missing := by
  refine ⟨reconstitute _ heldOpposition separation.1,?_,alreadyExcluded⟩
  intro yes
  have agreement := (yes.2.2 (by decide +kernel)).2
  have bad := agreement ⟨frame,11,13,frame.assessor,true⟩ (by decide +kernel)
  exact (by decide +kernel : 13 ≠ opposed.file.model.sem.next.meaning) bad.2.2.1
end UIF.Refinement
#print axioms UIF.Refinement.heldOpposition
#print axioms UIF.Refinement.alreadyExcluded
#print axioms UIF.Refinement.qualified
#print axioms UIF.Refinement.independent
