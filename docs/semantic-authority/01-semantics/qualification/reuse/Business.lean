import E67Policy

/- C38, Policy.combining. Only clause-level decision results are observed.
   Pinned source 21fd6de9467c75175910588e26101cc3ee13f55c.
   Applicable means every result except notApplicable. -/
namespace UIF.Business
open UIF.E67Policy

def required (ds : List Decision) : List Decision :=
  ds.filter (fun d => d != .notApplicable)

def unanimous (ds : List Decision) : Bool :=
  !ds.isEmpty && ds.all (fun d => d == .permit)

def allApplicable (ds : List Decision) : Decision :=
  if ds.contains .deny then .deny
  else if ds.contains .indeterminate then .indeterminate
  else if unanimous (required ds) then .permit
  else .notApplicable

theorem universalTest (ds : List Decision)
    (hd : ds.contains .deny = false) (hi : ds.contains .indeterminate = false) :
    unanimous (required ds) = ds.contains .permit := by
  induction ds with
  | nil => rfl
  | cons d ds ih =>
    cases d <;> simp at hd hi ⊢
    · have clean : (required ds).all (fun d => d == .permit) = true := by
        simp only [List.all_eq_true, required, List.mem_filter]
        intro x hx
        cases x <;> simp_all
      simp [unanimous, required] at clean ⊢
      exact clean
    · simpa [required] using ih (by simpa using hd) (by simpa using hi)

theorem allApplicableAgrees (ds : List Decision) :
    allApplicable ds = combine ds := by
  cases hd : ds.contains .deny
  · cases hi : ds.contains .indeterminate
    · unfold allApplicable combine; rw [hd, hi, universalTest ds hd hi]
    · unfold allApplicable combine; rw [hd, hi]; rfl
  · unfold allApplicable combine; rw [hd]; rfl

theorem allPermitRefines (cs : List Clause) :
    allApplicable (cs.map clauseDecision) = evaluate .allPermit cs :=
  allApplicableAgrees _

def allCompulsory (ds : List Decision) : Decision :=
  if ds.contains .deny then .deny
  else if ds.contains .indeterminate then .indeterminate
  else if unanimous ds then .permit
  else .notApplicable

theorem compulsorySeparates :
    allCompulsory [.permit, .notApplicable] = .notApplicable ∧
    allApplicable [.permit, .notApplicable] = .permit := by decide

#print axioms universalTest
#print axioms allApplicableAgrees
#print axioms allPermitRefines
#print axioms compulsorySeparates
end UIF.Business
