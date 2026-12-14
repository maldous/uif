import Spine
import RefineSem
import RefineMut
import RefineRoom
import RefineDel
import RefineGov
import RefineOps

namespace UIF.Crosswalk
open Spine Shared

def tests (f : Frame) (m : Common.Model) :=
  RefineSem.guard f m && RefineMut.guard f m && RefineRoom.guard f m &&
    RefineDel.guard f m && RefineGov.guard f m && RefineOps.guard f m

def check (a : Trial) := accept a && tests (cut a) a.file.model

theorem checked : Catalogue.parents = [.SEM001, .SEM002, .SEM003, .SEM004, .SEM005, .SEM006, .SEM007, .SEM008, .SEM009, .SEM010, .MUT001, .MUT002, .MUT003, .MUT004, .MUT005, .MUT006, .MUT007, .MUT008, .WR001, .WR002, .WR003, .WR004, .WR005, .WR006, .WR007, .WR008, .WR009, .WR010, .DEL001, .DEL002, .DEL003, .DEL004, .DEL005, .DEL006, .DEL007, .DEL008, .GOV001, .GOV002, .GOV003, .GOV004, .GOV005, .GOV006, .GOV007, .GOV008, .OPS001, .OPS002, .OPS003, .OPS004, .OPS005, .OPS006, .OPS007, .OPS008, .P0DISC001] := rfl

def meaning (a : Trial) : Common.Parent → Prop
  | .SEM001 => RefineSem.duty (cut a) a.file.model 1
  | .SEM002 => RefineSem.duty (cut a) a.file.model 2
  | .SEM003 => RefineSem.duty (cut a) a.file.model 3
  | .SEM004 => RefineSem.duty (cut a) a.file.model 4
  | .SEM005 => RefineSem.duty (cut a) a.file.model 5
  | .SEM006 => RefineSem.duty (cut a) a.file.model 6
  | .SEM007 => RefineSem.duty (cut a) a.file.model 7
  | .SEM008 => RefineSem.duty (cut a) a.file.model 8
  | .SEM009 => ProofHistory.duty (cut a) a.held a.register a.packet
  | .SEM010 => ProofHistory.duty (cut a) a.held a.register a.packet
  | .MUT001 => RefineMut.duty (cut a) a.file.model 1
  | .MUT002 => RefineMut.duty (cut a) a.file.model 2
  | .MUT003 => ProofAuthority.duty (cut a) a.held a.register a.packet
  | .MUT004 => RefineMut.duty (cut a) a.file.model 4
  | .MUT005 => RefineMut.duty (cut a) a.file.model 5
  | .MUT006 => RefineMut.duty (cut a) a.file.model 6
  | .MUT007 => RefineMut.duty (cut a) a.file.model 7
  | .MUT008 => RefineMut.duty (cut a) a.file.model 8
  | .WR001 => RefineRoom.duty (cut a) a.file.model 1
  | .WR002 => RefineRoom.duty (cut a) a.file.model 2
  | .WR003 => RefineRoom.duty (cut a) a.file.model 3
  | .WR004 => RefineRoom.duty (cut a) a.file.model 4
  | .WR005 => RefineRoom.duty (cut a) a.file.model 5
  | .WR006 => RefineRoom.duty (cut a) a.file.model 6
  | .WR007 => RefineRoom.duty (cut a) a.file.model 7
  | .WR008 => RefineRoom.duty (cut a) a.file.model 8
  | .WR009 => RefineRoom.duty (cut a) a.file.model 9
  | .WR010 => RefineRoom.duty (cut a) a.file.model 10
  | .DEL001 => RefineDel.duty (cut a) a.file.model 1
  | .DEL002 => RefineDel.duty (cut a) a.file.model 2
  | .DEL003 => RefineDel.duty (cut a) a.file.model 3
  | .DEL004 => RefineDel.duty (cut a) a.file.model 4
  | .DEL005 => RefineDel.duty (cut a) a.file.model 5
  | .DEL006 => RefineDel.duty (cut a) a.file.model 6
  | .DEL007 => RefineDel.duty (cut a) a.file.model 7
  | .DEL008 => RefineDel.duty (cut a) a.file.model 8
  | .GOV001 => RefineGov.duty (cut a) a.file.model 1
  | .GOV002 => RefineGov.duty (cut a) a.file.model 2
  | .GOV003 => ProofEvidence.duty (cut a) a.held a.register a.packet
  | .GOV004 => ProofWarrant.duty (cut a) a.held a.register a.packet
  | .GOV005 => RefineGov.duty (cut a) a.file.model 5
  | .GOV006 => RefineGov.duty (cut a) a.file.model 6
  | .GOV007 => RefineGov.duty (cut a) a.file.model 7
  | .GOV008 => RefineGov.duty (cut a) a.file.model 8
  | .OPS001 => RefineOps.duty (cut a) a.file.model 1
  | .OPS002 => RefineOps.duty (cut a) a.file.model 2
  | .OPS003 => RefineOps.duty (cut a) a.file.model 3
  | .OPS004 => RefineOps.duty (cut a) a.file.model 4
  | .OPS005 => RefineOps.duty (cut a) a.file.model 5
  | .OPS006 => RefineOps.duty (cut a) a.file.model 6
  | .OPS007 => ProofGrants.joined (cut a) a.held a.register a.packet
  | .OPS008 => RefineOps.duty (cut a) a.file.model 8
  | .P0DISC001 => ProofRelease.duty (cut a) a.held a.register a.packet

theorem derive (a : Trial) (b : Background a) (ok : check a = true)
    (p : Common.Parent) : meaning a p := by
  obtain ⟨decision,guards⟩ := Bool.and_eq_true_iff.mp ok
  have prior := Parents.derive _ _ _ _ _ decision
  simp only [tests,Bool.and_eq_true_iff] at guards
  obtain ⟨⟨⟨⟨⟨semOK,mutOK⟩,roomOK⟩,delOK⟩,govOK⟩,opsOK⟩ := guards
  cases p with
  | SEM001 => exact RefineSem.derive _ _ b.common semOK 1
  | SEM002 => exact RefineSem.derive _ _ b.common semOK 2
  | SEM003 => exact RefineSem.derive _ _ b.common semOK 3
  | SEM004 => exact RefineSem.derive _ _ b.common semOK 4
  | SEM005 => exact RefineSem.derive _ _ b.common semOK 5
  | SEM006 => exact RefineSem.derive _ _ b.common semOK 6
  | SEM007 => exact RefineSem.derive _ _ b.common semOK 7
  | SEM008 => exact RefineSem.derive _ _ b.common semOK 8
  | SEM009 => exact prior.sem009and010
  | SEM010 => exact prior.sem009and010
  | MUT001 => exact RefineMut.derive _ _ b.common mutOK 1
  | MUT002 => exact RefineMut.derive _ _ b.common mutOK 2
  | MUT003 => exact prior.mut003
  | MUT004 => exact RefineMut.derive _ _ b.common mutOK 4
  | MUT005 => exact RefineMut.derive _ _ b.common mutOK 5
  | MUT006 => exact RefineMut.derive _ _ b.common mutOK 6
  | MUT007 => exact RefineMut.derive _ _ b.common mutOK 7
  | MUT008 => exact RefineMut.derive _ _ b.common mutOK 8
  | WR001 => exact RefineRoom.derive _ _ b.common roomOK 1
  | WR002 => exact RefineRoom.derive _ _ b.common roomOK 2
  | WR003 => exact RefineRoom.derive _ _ b.common roomOK 3
  | WR004 => exact RefineRoom.derive _ _ b.common roomOK 4
  | WR005 => exact RefineRoom.derive _ _ b.common roomOK 5
  | WR006 => exact RefineRoom.derive _ _ b.common roomOK 6
  | WR007 => exact RefineRoom.derive _ _ b.common roomOK 7
  | WR008 => exact RefineRoom.derive _ _ b.common roomOK 8
  | WR009 => exact RefineRoom.derive _ _ b.common roomOK 9
  | WR010 => exact RefineRoom.derive _ _ b.common roomOK 10
  | DEL001 => exact RefineDel.derive _ _ b.common delOK 1
  | DEL002 => exact RefineDel.derive _ _ b.common delOK 2
  | DEL003 => exact RefineDel.derive _ _ b.common delOK 3
  | DEL004 => exact RefineDel.derive _ _ b.common delOK 4
  | DEL005 => exact RefineDel.derive _ _ b.common delOK 5
  | DEL006 => exact RefineDel.derive _ _ b.common delOK 6
  | DEL007 => exact RefineDel.derive _ _ b.common delOK 7
  | DEL008 => exact RefineDel.derive _ _ b.common delOK 8
  | GOV001 => exact RefineGov.derive _ _ b.common govOK 1
  | GOV002 => exact RefineGov.derive _ _ b.common govOK 2
  | GOV003 => exact prior.gov003
  | GOV004 => exact prior.gov004
  | GOV005 => exact RefineGov.derive _ _ b.common govOK 5
  | GOV006 => exact RefineGov.derive _ _ b.common govOK 6
  | GOV007 => exact RefineGov.derive _ _ b.common govOK 7
  | GOV008 => exact RefineGov.derive _ _ b.common govOK 8
  | OPS001 => exact RefineOps.derive _ _ b.common opsOK 1
  | OPS002 => exact RefineOps.derive _ _ b.common opsOK 2
  | OPS003 => exact RefineOps.derive _ _ b.common opsOK 3
  | OPS004 => exact RefineOps.derive _ _ b.common opsOK 4
  | OPS005 => exact RefineOps.derive _ _ b.common opsOK 5
  | OPS006 => exact RefineOps.derive _ _ b.common opsOK 6
  | OPS007 => exact prior.ops007
  | OPS008 => exact RefineOps.derive _ _ b.common opsOK 8
  | P0DISC001 => exact prior.disc001

theorem live : check sample = true :=
  Bool.and_eq_true_iff.mpr ⟨Spine.live,by decide +kernel⟩
end UIF.Crosswalk
#print axioms UIF.Crosswalk.checked
#print axioms UIF.Crosswalk.derive
#print axioms UIF.Crosswalk.live
