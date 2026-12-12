import Init
set_option maxRecDepth 8192
set_option maxHeartbeats 2000000
namespace UIF.BootstrapCoverage
inductive Kind where | op | contract | parent
  deriving DecidableEq, Repr
structure Key where
  kind : Kind
  id : String
  deriving DecidableEq, Repr
def operatorKeys : List Key := [⟨.op,"literal"⟩,⟨.op,"variable"⟩,⟨.op,"feature"⟩,⟨.op,"eq"⟩,⟨.op,"neq"⟩,⟨.op,"lt"⟩,⟨.op,"le"⟩,⟨.op,"gt"⟩,⟨.op,"ge"⟩,⟨.op,"member"⟩,⟨.op,"count"⟩,⟨.op,"add"⟩,⟨.op,"sub"⟩,⟨.op,"mul"⟩,⟨.op,"div"⟩,⟨.op,"if"⟩,⟨.op,"exists"⟩,⟨.op,"forall"⟩,⟨.op,"lookup"⟩,⟨.op,"supports"⟩,⟨.op,"status"⟩,⟨.op,"hasCapability"⟩,⟨.op,"isApplicable"⟩,⟨.op,"policyDecision"⟩,⟨.op,"boolNot"⟩,⟨.op,"boolAnd"⟩,⟨.op,"boolOr"⟩,⟨.op,"supportNot"⟩,⟨.op,"supportAnd"⟩,⟨.op,"supportOr"⟩,⟨.op,"supportExists"⟩,⟨.op,"supportForall"⟩,⟨.op,"qualifies"⟩,⟨.op,"liftKnown"⟩,⟨.op,"makeProposition"⟩]
def contractKeys : List Key := [⟨.contract,"C01"⟩,⟨.contract,"C02"⟩,⟨.contract,"C03"⟩,⟨.contract,"C04"⟩,⟨.contract,"C05"⟩,⟨.contract,"C06"⟩,⟨.contract,"C07"⟩,⟨.contract,"C08"⟩,⟨.contract,"C09"⟩,⟨.contract,"C10"⟩,⟨.contract,"C11"⟩,⟨.contract,"C12"⟩,⟨.contract,"C13"⟩,⟨.contract,"C14"⟩,⟨.contract,"C15"⟩,⟨.contract,"C16"⟩,⟨.contract,"C17"⟩,⟨.contract,"C18"⟩,⟨.contract,"C19"⟩,⟨.contract,"C20"⟩,⟨.contract,"C21"⟩,⟨.contract,"C22"⟩,⟨.contract,"C23"⟩,⟨.contract,"C24"⟩,⟨.contract,"C25"⟩,⟨.contract,"C26"⟩,⟨.contract,"C27"⟩,⟨.contract,"C28"⟩,⟨.contract,"C29"⟩,⟨.contract,"C30"⟩,⟨.contract,"C31"⟩,⟨.contract,"C32"⟩,⟨.contract,"C33"⟩,⟨.contract,"C34"⟩,⟨.contract,"C35"⟩,⟨.contract,"C36"⟩,⟨.contract,"C37"⟩,⟨.contract,"C38"⟩,⟨.contract,"C39"⟩,⟨.contract,"C40"⟩,⟨.contract,"C41"⟩,⟨.contract,"C42"⟩,⟨.contract,"C43"⟩,⟨.contract,"C44"⟩,⟨.contract,"C45"⟩,⟨.contract,"C46"⟩,⟨.contract,"C47"⟩,⟨.contract,"C48"⟩,⟨.contract,"C49"⟩,⟨.contract,"C50"⟩,⟨.contract,"C51"⟩]
def parentKeys : List Key := [⟨.parent,"SEM-001"⟩,⟨.parent,"SEM-002"⟩,⟨.parent,"SEM-003"⟩,⟨.parent,"SEM-004"⟩,⟨.parent,"SEM-005"⟩,⟨.parent,"SEM-006"⟩,⟨.parent,"SEM-007"⟩,⟨.parent,"SEM-008"⟩,⟨.parent,"SEM-009"⟩,⟨.parent,"SEM-010"⟩,⟨.parent,"MUT-001"⟩,⟨.parent,"MUT-002"⟩,⟨.parent,"MUT-003"⟩,⟨.parent,"MUT-004"⟩,⟨.parent,"MUT-005"⟩,⟨.parent,"MUT-006"⟩,⟨.parent,"MUT-007"⟩,⟨.parent,"MUT-008"⟩,⟨.parent,"WR-001"⟩,⟨.parent,"WR-002"⟩,⟨.parent,"WR-003"⟩,⟨.parent,"WR-004"⟩,⟨.parent,"WR-005"⟩,⟨.parent,"WR-006"⟩,⟨.parent,"WR-007"⟩,⟨.parent,"WR-008"⟩,⟨.parent,"WR-009"⟩,⟨.parent,"WR-010"⟩,⟨.parent,"DEL-001"⟩,⟨.parent,"DEL-002"⟩,⟨.parent,"DEL-003"⟩,⟨.parent,"DEL-004"⟩,⟨.parent,"DEL-005"⟩,⟨.parent,"DEL-006"⟩,⟨.parent,"DEL-007"⟩,⟨.parent,"DEL-008"⟩,⟨.parent,"GOV-001"⟩,⟨.parent,"GOV-002"⟩,⟨.parent,"GOV-003"⟩,⟨.parent,"GOV-004"⟩,⟨.parent,"GOV-005"⟩,⟨.parent,"GOV-006"⟩,⟨.parent,"GOV-007"⟩,⟨.parent,"GOV-008"⟩,⟨.parent,"OPS-001"⟩,⟨.parent,"OPS-002"⟩,⟨.parent,"OPS-003"⟩,⟨.parent,"OPS-004"⟩,⟨.parent,"OPS-005"⟩,⟨.parent,"OPS-006"⟩,⟨.parent,"OPS-007"⟩,⟨.parent,"OPS-008"⟩]
def fullScope := operatorKeys ++ contractKeys ++ parentKeys

theorem exactSize : fullScope.length = 138 := by decide
theorem exactCensus : fullScope.Nodup := by decide
theorem counts : operatorKeys.length = 35 ∧ contractKeys.length = 51 ∧ parentKeys.length = 52 := by decide

/-- Checked mathematical rows only. The independently chosen meaning of checked
    is a premise. Candidate-supplied evidence does not choose fullScope. -/
def covered (checked : Key → Bool) : Bool := fullScope.all checked

theorem coverageIff (checked : Key → Bool) :
    covered checked = true ↔ ∀ k ∈ fullScope, checked k = true := by
  simp [covered, List.all_eq_true]

theorem cannotOmit (checked : Key → Bool) (k : Key) (hk : k ∈ fullScope)
    (missing : checked k = false) : covered checked = false := by
  cases h : covered checked
  · rfl
  · have ht := (coverageIff checked).mp h k hk
    simp [missing] at ht

/-- Valid prospective slice, not a complete Phase 0 certificate. -/
example : covered (fun k => decide (k = ⟨.parent,"SEM-005"⟩)) = false := by decide

#print axioms exactSize
#print axioms exactCensus
#print axioms counts
#print axioms coverageIff
#print axioms cannotOmit
end UIF.BootstrapCoverage
