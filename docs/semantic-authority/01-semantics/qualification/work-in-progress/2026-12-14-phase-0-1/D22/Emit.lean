import Refinement
open UIF UIF.Shared UIF.Spine UIF.Crosswalk UIF.AllCriteria
-- 12 perturbations of the witness. Static premises are proved separately.
def variant (i : Nat) :=
  let b := i.testBit
  let base := Objections.clean
  let sem := if b 0 then Refinement.opposed.file.model.sem else base.sem
  let delivery := if b 1 then RefineMut.unadmitted.del else base.del
  let room := if b 2 then RefineRoom.orphan.room else base.room
  let del := if b 3 then {delivery with audit := {delivery.audit with tests := []}} else delivery
  let gov := if b 4 then {base.gov with replica := {base.gov.replica with livePartition := 70}} else base.gov
  let ops := if b 5 then {base.ops with observedArchive := base.ops.observation :: base.ops.observedArchive} else base.ops
  let a := Refinement.replace {base with sem,room,del,gov,ops}
  let files := if b 6 then [AllCriteria.left] else submitted.files
  let sent := Projection.reorder submitted (if b 9 then files.reverse else files)
  let r := if b 7 then Parents.revoked Ops.employee.id 12 15 else Parents.prior
  let t := if b 8 then {r with authority := {r.authority with stop := frame.valid}} else r
  let trial := {a with prior := t, packet := {a.packet with entries := sent}}
  let q := Readback.query
  let p := Permission.samplePin q
  let pin := if b 11 then {p with registrar := p.office} else p
  let rows := Permission.supplied q
  let ok := check trial
  let result := Readback.showApproval pin (if b 10 then rows.tail else rows) ok
  (accept trial,tests (cut trial) trial.file.model,ok,result.isSome,result.getD false)
def main : IO Unit := do
  for n in [:4096] do
    let (a,b,c,d,e) := variant n
    IO.println s!"{n}\t{a}\t{b}\t{c}\t{d}\t{e}"
