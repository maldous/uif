import Phase0CheckedSourceLowering

namespace UIF.Phase0CheckedBoolSMTRun
open Lean (Json fromJson? toJson)
open UIF.Phase0CheckedBoolSMT
open UIF.Phase0CheckedSourceLowering
open UIF.E67TemporalLineage (View Stamp)
open UIF.LogicalWarrant (Polarity)


def c06Lit (participants : List UIF.E67RelationPopulation.ResolvedParticipant)
    (submitted : List UIF.E67RelationPopulation.Binding) : B :=
  ground (UIF.E67GroundedEncodingAudit.fBounded 0 UIF.OrganisationalBridgeWitness.rel participants UIF.OrganisationalBridgeWitness.roles UIF.OrganisationalBridgeWitness.roles UIF.OrganisationalBridgeWitness.bs submitted)

def c06Good : B := c06Lit UIF.OrganisationalBridgeWitness.subjects UIF.OrganisationalBridgeWitness.bs
def c06Omitted : B := c06Lit UIF.OrganisationalBridgeWitness.subjects UIF.OrganisationalBridgeWitness.bs.tail
def c06DuplicateParticipant : B := c06Lit (UIF.OrganisationalBridgeWitness.subjects ++ UIF.OrganisationalBridgeWitness.subjects.take 1) UIF.OrganisationalBridgeWitness.bs

def s005 : B := sem005 0 [(1,.positive),(2,.negative)]
def pinnedView : View := ⟨10,4,20,10⟩
def sameCutoff : Stamp := ⟨10,4,20⟩
def laterSeq : Stamp := ⟨10,5,20⟩
def recordedAfter : Stamp := ⟨10,3,21⟩
def otherJournal : Stamp := ⟨11,3,10⟩
def historyVisible : B :=
  sem005 0 (visibleRows pinnedView [(1,.positive,sameCutoff),(2,.negative,laterSeq)])
def historyLate (stamp : Stamp) : B :=
  sem005 0 (visibleRows pinnedView [(1,.positive,stamp)])

structure Case where
  name : String
  query : Query
  model : Option (List Bool)

def cases : List Case := [
    ⟨"boolean-excluded-middle-refutation", ⟨1,fromFormula (.neg (.disj (.atom 0) (.neg (.atom 0))))⟩, none⟩,
    ⟨"c06-qualified-ground-model", ⟨0,c06Good⟩, some []⟩,
    ⟨"c06-omitted-binding-refutation", ⟨0,c06Omitted⟩, none⟩,
    ⟨"c06-duplicate-resolved-participant-refutation", ⟨0,c06DuplicateParticipant⟩, none⟩,
    ⟨"sem005-known-positive-only-model", ⟨3,s005⟩, some [true,true,false]⟩,
    ⟨"sem005-incomplete-qualification-refutation", ⟨3,.conj s005 (.neg (.bit 0))⟩, none⟩,
    ⟨"sem005-conflicting-qualification-refutation", ⟨3,.conj s005 (.conj (.bit 1) (.bit 2))⟩, none⟩,
    ⟨"sem005-empty-qualification-refutation", ⟨3,.conj s005 (.conj (.neg (.bit 1)) (.neg (.bit 2)))⟩, none⟩,
    ⟨"fixed-view-keeps-same-sequence-model", ⟨3,historyVisible⟩, some [true,true,true]⟩,
    ⟨"fixed-view-rejects-equal-time-later-sequence", ⟨2,historyLate laterSeq⟩, none⟩,
    ⟨"fixed-view-rejects-recorded-after-cutoff", ⟨2,historyLate recordedAfter⟩, none⟩,
    ⟨"fixed-view-rejects-different-journal", ⟨2,historyLate otherJournal⟩, none⟩]

def candidate (c : Case) : Option Envelope := do
  let e ← match c.model with
    | some vals => some (Evidence.sat vals)
    | none => (synthRefutation c.query 0 (fun _ => none) c.query.n).map Evidence.unsat
  some ⟨c.query,e⟩

def both (env : Envelope) (raw : ByteArray) : Bool :=
  verify env raw && verifyParsed raw env.evidence

def attachOK (c : Case) : Bool :=
  match candidate c with
  | none => false
  | some e => both e c.query.bytes


def malformedMutationQuery : Query := ⟨1,.conj (.bit 0) (.neg (.bit 0))⟩
def malformedOriginal : Envelope := ⟨malformedMutationQuery,.unsat (.split 0 .closed .closed)⟩
theorem switchedOperatorRejected :
    both malformedOriginal (Query.bytes ⟨1,.disj (.bit 0) (.neg (.bit 0))⟩) = false := by decide
theorem proofCannotEndOnUnknown :
    both ⟨malformedMutationQuery,.unsat .closed⟩ malformedMutationQuery.bytes = false := by decide
theorem counterexampleCannotLie :
    both ⟨⟨1,.bit 0⟩,.sat [false]⟩ (Query.bytes ⟨1,.bit 0⟩) = false := by decide
theorem repeatedSplitRejected :
    both ⟨malformedMutationQuery,.unsat (.split 0 (.split 0 .closed .closed) .closed)⟩
      malformedMutationQuery.bytes = false := by decide
theorem outOfScopeVarRejected :
    both ⟨⟨1,.bit 1⟩,.sat [true]⟩ (Query.bytes ⟨1,.bit 1⟩) = false := by decide
theorem omittedValuationRejected :
    both ⟨⟨1,.lit true⟩,.sat []⟩ (Query.bytes ⟨1,.lit true⟩) = false := by decide
theorem unrecognizedSMTCommandRejected :
    !(verifyParsed ("(set-logic QF_UF)\n(assert true)\n(check-sat)\n(reset)\n").toUTF8 (.sat [])) = true := by decide

def generate (out : System.FilePath) : IO Unit := do
  IO.FS.createDirAll out
  for c in cases do
    let some cert := candidate c | throw (IO.userError ("No proof found: " ++ c.name))
    if !both cert c.query.bytes then
      throw (IO.userError ("Generated file would not verify: " ++ c.name))
    IO.FS.writeBinFile (out / (c.name ++ ".smt2")) c.query.bytes
    IO.FS.writeFile (out / (c.name ++ ".cert.json")) ((toJson cert).compress ++ "\n")
    let verdict := match cert.evidence with | .sat _ => "sat" | .unsat _ => "unsat"
    IO.println (c.name ++ " " ++ verdict)

def verifyFiles (script cert : System.FilePath) : IO Unit := do
  let raw ← IO.FS.readBinFile script
  let txt ← IO.FS.readFile cert
  let .ok doc := Json.parse txt | throw (IO.userError "Certificate JSON invalid")
  let .ok (e : Envelope) := fromJson? doc | throw (IO.userError "Certificate does not match checked schema")
  if both e raw then
    IO.println (match e.evidence with | .sat _ => "checked SAT model" | .unsat _ => "checked UNSAT certificate")
  else throw (IO.userError "Unverified query or certificate")

def verifyMany : List String → IO Unit
  | [] => pure ()
  | script :: cert :: rest => do
    verifyFiles script cert
    verifyMany rest
  | _ => throw (IO.userError "Each SMT script requires one certificate path")

#print axioms switchedOperatorRejected
#print axioms proofCannotEndOnUnknown
#print axioms omittedValuationRejected
#print axioms unrecognizedSMTCommandRejected

end UIF.Phase0CheckedBoolSMTRun

def main (args : List String) : IO Unit :=
  match args with
  | ["generate",out] => UIF.Phase0CheckedBoolSMTRun.generate out
  | "verify" :: paths => UIF.Phase0CheckedBoolSMTRun.verifyMany paths
  | _ => throw (IO.userError "Usage: generate <directory> | verify <query.smt2> <certificate.json>")
