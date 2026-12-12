import E67TypedScalar

/- Correspondence between the typed scalar status carrier and the
   existing C31 general rank denotation. No SMT parser or external
   serialization correctness is implied. -/
namespace UIF.E67ScalarStatusCorrespondence
open UIF.E67TypedScalar
open UIF.ValueInference (Status strictStatus)

def status {α : Type} : Value α → Status
  | .known _ => .known
  | .invalid => .invalid
  | .withheld => .withheld
  | .unknown => .unknown
  | .absent => .absent
  | .notApplicable => .notApplicable

theorem strictOneStatus {α β : Type} (f : α → β) (a : Value α) :
    status (strictOne f a) = strictStatus [status a] := by
  cases a <;> rfl

theorem strictTwoStatus {α β γ : Type} (f : α → β → γ)
    (a : Value α) (b : Value β) :
    status (strictTwo f a b) = strictStatus [status a,status b] := by
  cases a <;> cases b <;> rfl

theorem conditionalStatus {α : Type} (c : Value Bool)
    (a b : Unit → Value α) :
    status (select c a b) =
      match c with
      | .known true => status (a ())
      | .known false => status (b ())
      | _ => strictStatus [status c] := by
  cases c with
  | known v => cases v <;> rfl
  | invalid => rfl
  | withheld => rfl
  | unknown => rfl
  | absent => rfl
  | notApplicable => rfl

theorem binaryKnownRequiresBoth {α β γ : Type} (f : α → β → γ)
    (a : Value α) (b : Value β) :
    status (strictTwo f a b) = .known ↔
      status a = .known ∧ status b = .known := by
  cases a <;> cases b <;> simp [strictTwo,status]

#print axioms strictOneStatus
#print axioms strictTwoStatus
#print axioms conditionalStatus
#print axioms binaryKnownRequiresBoth
end UIF.E67ScalarStatusCorrespondence
