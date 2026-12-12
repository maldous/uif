import Phase0CheckedFiniteQuantifier

namespace UIF.Phase0CheckedFiniteQuantifierRun
open Lean (Json fromJson? toJson)
open UIF.Phase0CheckedFiniteQuantifier
open UIF.Phase0CheckedChoiceSMT
open UIF.Phase0CheckedChoiceSources (Choice)
open UIF.Phase0CheckedAffineSources (IntegerDomain KInt)
open UIF.E67TypedScalar (Value)
open UIF.E67ReferenceDenotation (Exact)
open UIF.E67RangeRepresentation (RangeKind)
open UIF.RC42FiniteVocabulary (nodeKind forallCode existsCode)

def idAt (k i : Nat) : Exact := ⟨⟨80,k,i⟩,1⟩
def pin : RosterPin :=
  ⟨idAt 4 51,idAt 5 31,idAt 6 21,idAt 7 8,"synthetic-fixed-quantifier-view"⟩
def d : IntegerDomain := ⟨-10,10,by decide⟩
def r (k : RangeKind) (expected submitted : List Int) : Roster :=
  ⟨pin,pin,k,d,expected,.known submitted,.known ()⟩

def x : KInt 2 := .slot 0
def y : KInt 2 := .slot 1
def u : KInt 1 := .slot 0
def bodyLT : Choice 0 2 := .numeric (.lt x y) d
def symAll : Declared 0 1 := ⟨nodeKind,forallCode,r .ordered [1,3] [1,3],some bodyLT⟩
def omitted : Declared 0 1 := {symAll with roster := r .ordered [1,3] [1]}
def counterfeit : Declared 0 1 := {symAll with roster := r .ordered [1] [1]}
def reorderedList : Declared 0 1 := {symAll with roster := r .ordered [1,3] [3,1]}
def changedSameLength : Declared 0 1 := {symAll with roster := r .ordered [1,3] [1,2]}
def extraMember : Declared 0 1 := {symAll with roster := r .bag [1,3] [1,3,4]}
def bagCountsDiffer : Declared 0 1 := {symAll with roster := r .bag [1,1,3] [1,3,3]}
def duplicateSet : Declared 0 1 := {symAll with roster := r .set [1,3] [1,1,3]}
def bagPositive : Declared 0 1 := ⟨nodeKind,existsCode,r .bag [2,2,1] [1,2,2],some bodyLT⟩
def setPositive : Declared 1 1 :=
  ⟨nodeKind,existsCode,r .set [1,3] [3,1],some (.conj (.slot 0) (.numeric (.lt x y) d))⟩
def existsNegative : Declared 0 1 := ⟨nodeKind,existsCode,r .ordered [2,3] [2,3],some bodyLT⟩
def emptyForall : Declared 0 0 := ⟨nodeKind,forallCode,r .set [] [],some (.lit .unknown)⟩
def emptyExists : Declared 1 0 := ⟨nodeKind,existsCode,r .bag [] [],some (.lit .invalid)⟩
def malformedEmpty : Declared 0 0 := {emptyForall with body := none}
def foreignCode : Declared 0 0 := {emptyForall with operator := "supportForall"}
def wrongNode : Declared 0 0 := {emptyForall with nodeKind := "apply"}
def unqualifiedEvenIfEmpty : Declared 0 0 :=
  {emptyForall with roster := {emptyForall.roster with completion := .unknown}}
def unqualifiedWithheld : Declared 0 1 :=
  {symAll with roster := {symAll.roster with completion := .withheld}}
def invalidRosterDominatesWithheld : Declared 0 1 :=
  {symAll with roster := {symAll.roster with completion := .withheld, readback := {pin with viewDigest := "substituted"}}}
def withheldPayload : Declared 0 1 :=
  {symAll with roster := {symAll.roster with submitted := .withheld}}
def absentPayload : Declared 0 1 :=
  {symAll with roster := {symAll.roster with submitted := .absent}}
def wrongBinderDomain : Declared 0 1 :=
  {symAll with roster := {symAll.roster with readback := {pin with binderDomain := idAt 7 9}}}
def outOfDeclaredDomain : Declared 0 1 := {symAll with roster := r .set [1,11] [1,11]}

def lessTwo : Choice 0 1 := .numeric (.lt u (.lit 2)) d
def allCounterexample : Declared 0 0 := ⟨nodeKind,forallCode,r .ordered [1,3] [1,3],some lessTwo⟩
def existsWitness : Declared 0 0 := {allCounterexample with operator := existsCode}
def existsNoWitness : Declared 0 0 := {existsWitness with roster := r .ordered [2,3] [2,3]}
def existsUnknown : Declared 0 0 :=
  ⟨nodeKind,existsCode,r .ordered [1,2] [1,2],
    some (.ite (.numeric (.eq u (.lit 1)) d) (.lit (.known true)) (.lit .unknown))⟩
def forallWithheld : Declared 0 0 :=
  ⟨nodeKind,forallCode,r .ordered [1,2] [1,2],
    some (.ite (.numeric (.eq u (.lit 1)) d) (.lit (.known false)) (.lit .withheld))⟩
def forallInvalid : Declared 0 0 :=
  ⟨nodeKind,forallCode,r .ordered [1,2] [1,2],
    some (.ite (.numeric (.eq u (.lit 1)) d) (.lit .withheld) (.lit .invalid))⟩

theorem knownBinderUsesOuterSlot : den symAll (fun _ => false) (fun _ => 4) = .known true := by decide
theorem falseBinderUsesOuterSlot : den symAll (fun _ => false) (fun _ => 2) = .known false := by decide
theorem fullRosterEvenWhenSubmittedSubsetWouldWork :
    den omitted (fun _ => false) (fun _ => 2) = .unknown ∧
    den counterfeit (fun _ => false) (fun _ => 2) = .known true := by decide
theorem forallVacuityOnlyForExactKnownRange :
    den emptyForall (fun _ => false) (fun _ => 0) = .known true ∧
    den unqualifiedEvenIfEmpty (fun _ => false) (fun _ => 0) = .unknown := by decide
theorem existsVacuityDoesNotReadInvalidBody :
    den emptyExists (fun _ => false) (fun _ => 0) = .known false := by decide
theorem staticallyMalformedEmptyIsInvalid :
    den malformedEmpty (fun _ => false) (fun _ => 0) = .invalid := by decide
theorem existsTrueDoesNotHideUnknown :
    den existsUnknown (fun _ => false) (fun _ => 0) = .unknown := by decide
theorem forallFalseDoesNotHideWithheld :
    den forallWithheld (fun _ => false) (fun _ => 0) = .withheld := by decide
theorem invalidMemberDominatesWithheld :
    den forallInvalid (fun _ => false) (fun _ => 0) = .invalid := by decide
theorem exactBagOrderDoesNotBreakRoster :
    den bagPositive (fun _ => false) (fun _ => 2) = .known true := by decide
theorem setGuardAndAffineWitnessBothMatter :
    den setPositive (fun _ => true) (fun _ => 2) = .known true ∧
    den setPositive (fun _ => false) (fun _ => 2) = .known false := by decide
theorem sameSupportDifferentHistogramStillFails : ready bagCountsDiffer.roster = .unknown := by decide
theorem exactOrderRequiresOrder : ready reorderedList.roster = .unknown := by decide

structure Scenario (nb ni : Nat) where
  name : String
  source : Declared nb ni
  want : Bool
  witness : Option (List Bool × List Int) -- none is a claimed refutation

inductive Case where
  | wrap {nb ni} : Scenario nb ni → Case
def Case.name : Case → String | .wrap c => c.name

def demo (name : String) (q : Declared nb ni) (b : Bool)
    (witness : Option (List Bool × List Int)) : Case := .wrap ⟨name,q,b,witness⟩

def corpus : List Case := [
  demo "forall-ordered-roster-symbolic-true" symAll true (some ([],[4])),
  demo "forall-ordered-roster-symbolic-false" symAll false (some ([],[2])),
  demo "exists-bag-reordered-retains-occurrences" bagPositive true (some ([],[2])),
  demo "exists-set-boolean-guard-and-affine-witness" setPositive true (some ([true],[2])),
  demo "exists-complete-roster-established-false" existsNegative false (some ([],[2])),
  demo "forall-exact-empty-established-true" emptyForall true (some ([],[])),
  demo "exists-exact-empty-established-false" emptyExists false (some ([true],[])),
  demo "exists-exact-empty-no-true-model" emptyExists true none,
  demo "forall-missed-bound-refutes-known-true" allCounterexample true none,
  demo "exists-nonempty-witness-established-true" existsWitness true (some ([],[])),
  demo "exists-complete-no-witness-refutes-known-true" existsNoWitness true none,
  demo "exists-known-true-plus-unknown-no-known-true" existsUnknown true none,
  demo "exists-known-true-plus-unknown-no-known-false" existsUnknown false none,
  demo "forall-known-false-plus-withheld-no-known-false" forallWithheld false none,
  demo "forall-withheld-plus-invalid-no-known-true" forallInvalid true none,
  demo "counterfactual-shorter-independent-roster" counterfeit true (some ([],[2]))
]

inductive Blocked where
  | wrap {nb ni} : String → Declared nb ni → Value Bool → Blocked
def Blocked.name : Blocked → String | .wrap name _ _ => name
def blocked : List Blocked := [
  .wrap "blocked-omitted" omitted .unknown,
  .wrap "blocked-same-size-substitution" changedSameLength .unknown,
  .wrap "blocked-extra-member" extraMember .unknown,
  .wrap "blocked-ordered-reversal" reorderedList .unknown,
  .wrap "blocked-bag-multiplicity" bagCountsDiffer .unknown,
  .wrap "blocked-set-duplicate" duplicateSet .invalid,
  .wrap "blocked-invalid-domain-value" outOfDeclaredDomain .invalid,
  .wrap "blocked-exact-binder-domain-substitution" wrongBinderDomain .invalid,
  .wrap "blocked-exact-view-substitution" invalidRosterDominatesWithheld .invalid,
  .wrap "blocked-missing-independent-completion" unqualifiedEvenIfEmpty .unknown,
  .wrap "blocked-withheld-completion" unqualifiedWithheld .withheld,
  .wrap "blocked-withheld-range-value" withheldPayload .withheld,
  .wrap "blocked-absent-range-value" absentPayload .unknown,
  .wrap "blocked-body-unqualified-even-on-empty" malformedEmpty .invalid,
  .wrap "blocked-support-quantifier-is-different-operator" foreignCode .invalid,
  .wrap "blocked-apply-node-is-not-quantify" wrongNode .invalid
]

def groundProof (q : Query) (b : Branch) : Option BranchProof := do
  let t := joint q b
  let i ← (List.range t.rows.length).find? (fun i =>
    match t.rows[i]? with
    | some x => x.coeffs.all (fun a => a == 0) && decide (x.bound < 0)
    | none => false)
  some (.affine ⟨[],(List.range t.rows.length).map (fun j => if i=j then 1 else 0)⟩)

def candidate {nb ni} (s : Scenario nb ni) (q : Query) : Option Evidence :=
  match s.witness with
  | some (bools,ints) => do
    let i ← (List.range q.branches.length).find? (fun i => (Model.mk bools ints i).check q)
    some (.sat ⟨bools,ints,i⟩)
  | none => do
    let cover ← q.branches.mapM (groundProof q)
    some (.unsat cover)

def oneCase (out : System.FilePath) : Case → IO Unit
  | .wrap s => do
    let some t := lower s.source s.want | throw (IO.userError ("Roster blocked: " ++ s.name))
    let some c := candidate s t | throw (IO.userError ("No checked candidate found: " ++ s.name))
    let e : Envelope := ⟨t,c⟩
    if !(verifyAgainst s.source s.want e t.bytes) then
      throw (IO.userError ("Evidence did not verify against its fixed roster: " ++ s.name))
    IO.FS.writeBinFile (out / (s.name ++ ".smt2")) t.bytes
    IO.FS.writeFile (out / (s.name ++ ".cert.json")) ((toJson e).compress ++ "\n")
    let verdict := match c with | .sat _ => "sat" | .unsat _ => "unsat"
    IO.println (s.name ++ " " ++ verdict)

def checkBlocked : Blocked → IO Unit
  | .wrap name q status => do
    let actual := den q (fun _ => false) (fun _ => 0)
    if actual != status || (lower q true).isSome || (lower q false).isSome then
      throw (IO.userError ("Incorrect exclusion: " ++ name))
    IO.println ("blocked " ++ name)

def generate (out : System.FilePath) : IO Unit := do
  IO.FS.createDirAll out
  for b in blocked do checkBlocked b
  for c in corpus do oneCase out c

def boundToScenario (wanted : String) (e : Envelope) (raw : ByteArray) : Bool :=
  match corpus.find? (fun c => c.name = wanted) with
  | none =>
    match blocked.find? (fun c => c.name = wanted) with
    | none => false
    | some (.wrap _ q _) => verifyAgainst q true e raw
  | some (.wrap s) => verifyAgainst s.source s.want e raw

def verifyOne (name : String) (script cert : System.FilePath) : IO Unit := do
  let raw ← IO.FS.readBinFile script
  let contents ← IO.FS.readFile cert
  let .ok doc := Json.parse contents | throw (IO.userError "Certificate JSON invalid")
  let .ok (e : Envelope) := fromJson? doc | throw (IO.userError "Certificate does not match checked schema")
  if boundToScenario name e raw then
    IO.println (match e.evidence with | .sat _ => "checked SAT model" | .unsat _ => "checked UNSAT certificate")
  else throw (IO.userError "Unverified finite quantifier, roster, query or certificate")

def verifyMany : List String → IO Unit
  | [] => pure ()
  | name :: script :: cert :: xs => do
    verifyOne name script cert
    verifyMany xs
  | _ => throw (IO.userError "Expected scenario name, one SMT-LIB path and one certificate path")

#print axioms fullRosterEvenWhenSubmittedSubsetWouldWork
#print axioms existsTrueDoesNotHideUnknown
#print axioms forallFalseDoesNotHideWithheld
#print axioms invalidMemberDominatesWithheld
#print axioms setGuardAndAffineWitnessBothMatter
#print axioms staticallyMalformedEmptyIsInvalid

end UIF.Phase0CheckedFiniteQuantifierRun

def main : List String → IO Unit
  | ["generate",out] => UIF.Phase0CheckedFiniteQuantifierRun.generate out
  | "verify" :: files => UIF.Phase0CheckedFiniteQuantifierRun.verifyMany files
  | _ => throw (IO.userError "Usage: generate <directory> | verify <scenario> <query.smt2> <certificate.json>")
