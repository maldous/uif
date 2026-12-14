import Refinement

namespace UIF.ViewReport
open ApprovedViews
set_option autoImplicit false

/- The record is supplied separately from both the verdict and the view.
   The full stamp distinguishes cuts even when Observer.sel forgets a field.
   Key matching binds the declared issuer, without certifying its provenance. -/
structure Report where
  stamp : Shared.Frame
  issuer : Shared.Key
  outcome : String
  proofStatus : JointBusiness.ProofStatus
  coverage : Coverage
  exceptions : List String
  nextDecision : Option String
  deriving DecidableEq

def valid (a : Spine.Trial) (r : Report) : Prop :=
  r.stamp = Spine.cut a ∧ r.issuer = (Spine.cut a).authority

def summary (a : Spine.Trial) (r : Report) : Summary :=
  ⟨Observer.sel (Spine.cut a),r.outcome,Crosswalk.check a,r.proofStatus,
   r.coverage,r.exceptions,r.nextDecision⟩

-- Checked assembly precedes any separately authorized release.
def checked (a : Spine.Trial) (r : Report) : Option Summary :=
  if r.stamp = Spine.cut a ∧ r.issuer = (Spine.cut a).authority
  then some (summary a r) else none

def fields (a : Spine.Trial) (r : Report) (s : Summary) : Prop :=
  s.selection = Observer.sel (Spine.cut a) ∧ s.outcome = r.outcome ∧
  s.approvalToProceed = Crosswalk.check a ∧ s.proofStatus = r.proofStatus ∧
  s.coverage = r.coverage ∧ s.exceptions = r.exceptions ∧
  s.nextDecision = r.nextDecision

theorem exact (a : Spine.Trial) (r : Report) (s : Summary) :
    summary a r = s ↔ fields a r s := by
  cases s
  simp [summary,fields,eq_comm]

theorem bound (a : Spine.Trial) (r : Report) (s : Summary) :
    checked a r = some s ↔ valid a r ∧ fields a r s := by
  rw [← exact]
  simp [checked,valid]

theorem absent (a : Spine.Trial) (r : Report) :
    checked a r = none ↔ ¬ valid a r := by
  simp [checked,valid]

theorem roundtrip (a : Spine.Trial) (r : Report) :
    recoverSummary (explain (summary a r)) = some (summary a r) :=
  summaryRoundTrip _

theorem readback (a : Spine.Trial) (r : Report) (s : Summary) :
    ((checked a r).map explain).bind recoverSummary = some s ↔ valid a r ∧ fields a r s := by
  rw [← bound]
  cases checked a r <;> simp [summaryRoundTrip]

theorem approval (a : Spine.Trial) (r : Report) :
    (summary a r).approvalToProceed = true ↔ Refinement.requirements a :=
  Refinement.exact a

theorem warranted (a : Spine.Trial) (r : Report) (s : Summary)
    (bg : Spine.Background a) (seen : checked a r = some s)
    (yes : s.approvalToProceed = true) :
    Refinement.result a ∧ s.proofStatus = r.proofStatus ∧ s.coverage = r.coverage ∧
      s.exceptions = r.exceptions ∧ s.nextDecision = r.nextDecision := by
  obtain ⟨_,_,_,ap,rest⟩ := (bound a r s).mp seen
  exact ⟨Refinement.derive a bg ((Refinement.exact a).mp (ap.symm.trans yes)),rest⟩

-- The approved text is opaque. No verdict determines the supplied wording.
theorem freeText (a : Spine.Trial) (r : Report) (h : valid a r) (text : String) :
    checked a {r with outcome := text} = some {(summary a r) with outcome := text} :=
  (bound ..).mpr ⟨h,rfl,rfl,rfl,rfl,rfl,rfl,rfl⟩

theorem injective (a : Spine.Trial) (r t : Report) (hr : valid a r) (ht : valid a t) :
    explain (summary a r) = explain (summary a t) ↔ r = t := by
  constructor
  · intro h
    have eq := congrArg recoverSummary h
    rw [roundtrip,roundtrip] at eq
    have f := (exact a r _).mp (Option.some.inj eq)
    cases r; cases t
    simp only [valid,fields,summary] at hr ht f
    grind
  · rintro rfl
    rfl

def sample : Report :=
  ⟨Shared.frame,Shared.frame.authority,"Proceed to review",.incomplete,
   .limited ["This candidate only"],["Independent review pending"],some "Review remaining evidence"⟩

theorem live : valid Spine.sample sample := ⟨rfl,rfl⟩

theorem controls :
    checked Spine.sample sample = some (summary Spine.sample sample) ∧
    (summary Spine.sample sample).approvalToProceed = true ∧
    (summary Spine.sample sample).proofStatus = .incomplete ∧
    checked Spine.sample {sample with stamp := {sample.stamp with known := 14}} = none ∧
    checked Spine.sample {sample with issuer := Shared.frame.prior} = none ∧
    (∀ text, checked Spine.sample {sample with outcome := text} =
       some {(summary Spine.sample sample) with outcome := text}) := by
  refine ⟨(bound ..).mpr ⟨live,(exact ..).mp rfl⟩,Crosswalk.live,rfl,
    (absent ..).mpr ?_,(absent ..).mpr ?_,freeText _ _ live⟩
  all_goals unfold valid; decide +kernel

end UIF.ViewReport
#print axioms UIF.ViewReport.exact
#print axioms UIF.ViewReport.bound
#print axioms UIF.ViewReport.absent
#print axioms UIF.ViewReport.roundtrip
#print axioms UIF.ViewReport.readback
#print axioms UIF.ViewReport.approval
#print axioms UIF.ViewReport.warranted
#print axioms UIF.ViewReport.freeText
#print axioms UIF.ViewReport.injective
#print axioms UIF.ViewReport.live
#print axioms UIF.ViewReport.controls
