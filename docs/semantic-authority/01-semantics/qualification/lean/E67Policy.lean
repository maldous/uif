import Std

/- C38/C47: policy composition, after independently qualified population
   selection and typed expression evaluation. No operational implementation.
   Unknown applicability that could tie or outrank takes precedence over
   the established highest-priority group, as stated in C38. -/
namespace UIF.E67Policy

inductive Truth where
  | yes | no | unresolved
  deriving DecidableEq, Repr
inductive Effect where
  | permit | deny
  deriving DecidableEq, Repr
inductive Decision where
  | permit | deny | notApplicable | indeterminate
  deriving DecidableEq, Repr
inductive Combiner where
  | denyOverrides | allPermit | explicitPriority
  deriving DecidableEq, Repr
structure Clause where
  applicability : Truth
  effect : Effect
  priority : Int
  deriving DecidableEq, Repr

def clauseDecision (c : Clause) : Decision :=
  match c.applicability with
  | .no => .notApplicable
  | .unresolved => .indeterminate
  | .yes => match c.effect with
    | .permit => .permit
    | .deny => .deny

def combine (ds : List Decision) : Decision :=
  if ds.contains .deny then .deny
  else if ds.contains .indeterminate then .indeterminate
  else if ds.contains .permit then .permit
  else .notApplicable

def established (cs : List Clause) : List Clause :=
  cs.filter (fun c => c.applicability == .yes)

def top (cs : List Clause) (c : Clause) : Bool :=
  c.applicability == .yes &&
    (established cs).all (fun x => x.priority <= c.priority)

def threatening (cs : List Clause) (c : Clause) : Bool :=
  c.applicability == .unresolved &&
    (established cs).all (fun x => x.priority <= c.priority)

def priorityDecision (cs : List Clause) : Decision :=
  if cs.any (threatening cs) then .indeterminate
  else combine ((cs.filter (top cs)).map clauseDecision)

def evaluate (mode : Combiner) (cs : List Clause) : Decision :=
  match mode with
  | .denyOverrides => combine (cs.map clauseDecision)
  | .allPermit => combine (cs.map clauseDecision)
  | .explicitPriority => priorityDecision cs

-- Incomplete independent population never yields permission.
def core (complete : Bool) (ds : List Decision) : Decision :=
  if complete then combine ds else .indeterminate

theorem emptyNeverPermits : combine [] = .notApplicable := rfl

theorem denyDominates (ds : List Decision) (h : ds.contains .deny = true) :
    combine ds = .deny := by simp [combine,h]

theorem unresolvedBlocks (ds : List Decision)
    (hn : ds.contains .deny = false) (hu : ds.contains .indeterminate = true) :
    combine ds = .indeterminate := by simp [combine,hn,hu]

theorem permitCharacterisation (ds : List Decision) :
    combine ds = .permit ↔ ds.contains .deny = false ∧
      ds.contains .indeterminate = false ∧ ds.contains .permit = true := by
  cases hd : ds.contains .deny <;> cases hu : ds.contains .indeterminate <;>
    cases hp : ds.contains .permit <;> simp [combine,hd,hu,hp]

theorem corePermitCharacterisation (b : Bool) (ds : List Decision) :
    core b ds = .permit ↔ b = true ∧ ds.contains .deny = false ∧
      ds.contains .indeterminate = false ∧ ds.contains .permit = true := by
  cases b <;> simp [core,permitCharacterisation]

theorem allPermitAgrees (cs : List Clause) :
    evaluate .allPermit cs = evaluate .denyOverrides cs := rfl

theorem threatBlocks (cs : List Clause) (h : cs.any (threatening cs) = true) :
    priorityDecision cs = .indeterminate := by simp [priorityDecision,h]

theorem priorityPermitCharacterisation (cs : List Clause) :
    priorityDecision cs = .permit ↔
      cs.any (threatening cs) = false ∧
      ((cs.filter (top cs)).map clauseDecision).contains .deny = false ∧
      ((cs.filter (top cs)).map clauseDecision).contains .indeterminate = false ∧
      ((cs.filter (top cs)).map clauseDecision).contains .permit = true := by
  cases ht : cs.any (threatening cs) <;>
    simp [priorityDecision,ht,permitCharacterisation]

theorem unknownOnly : priorityDecision [⟨.unresolved,.permit,0⟩] = .indeterminate := by decide
theorem lowerUnknownIgnored :
    priorityDecision [⟨.yes,.permit,2⟩,⟨.unresolved,.deny,1⟩] = .permit := by decide
theorem tiedUnknownBlocks :
    priorityDecision [⟨.yes,.permit,2⟩,⟨.unresolved,.deny,2⟩] = .indeterminate := by decide
theorem tiedDenyDominates :
    priorityDecision [⟨.yes,.permit,2⟩,⟨.yes,.deny,2⟩] = .deny := by decide
theorem higherPermitWins :
    priorityDecision [⟨.yes,.permit,2⟩,⟨.yes,.deny,1⟩] = .permit := by decide
theorem crossPolicyDeny :
    core true [.permit,.deny] = .deny := by decide

#print axioms emptyNeverPermits
#print axioms denyDominates
#print axioms unresolvedBlocks
#print axioms permitCharacterisation
#print axioms corePermitCharacterisation
#print axioms allPermitAgrees
#print axioms threatBlocks
#print axioms priorityPermitCharacterisation
#print axioms unknownOnly
#print axioms lowerUnknownIgnored
#print axioms tiedUnknownBlocks
#print axioms tiedDenyDominates
#print axioms higherPermitWins
#print axioms crossPolicyDeny
end UIF.E67Policy
