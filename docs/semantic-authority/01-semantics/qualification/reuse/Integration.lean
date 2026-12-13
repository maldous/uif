import Four
import GovernanceMappings
import Business
/- One claim, one exact scoped observation at a time. Require the SAME
   external qualification predicate on keyed evidence and a fixed population.
   This is an eligibility query over previously warranted links. -/
namespace UIF.Integration
open UIF.GovernanceMappings UIF.E67Policy
variable {I A C : Type}

def bears (g : Graph I A C) (w : I → A → Prop) (c : C) (b : Bool) : Prop :=
  ∃ i a, w i a ∧ ∃ e, g i = some e ∧ e.1 = (c,b) ∧ e.2 a

def joined (t : Tables I A C) (w : I → A → Prop) (c : C) (b : Bool) : Prop :=
  ∃ i a, w i a ∧ t.1 i = some (c,b) ∧ t.2 i a

theorem signedJoin (g : Graph I A C) (w : I → A → Prop) (c : C) (b : Bool) :
    bears g w c b ↔ joined (encode g) w c b := by
  constructor
  · rintro ⟨i,a,v,e,h,lab,src⟩
    exact ⟨i,a,v,by simp [encode,h,lab],e,h,src⟩
  · rintro ⟨i,a,v,h,e,he,src⟩
    exact ⟨i,a,v,e,he,by simpa [encode,he] using h,src⟩

theorem reverseJoin (t : Tables I A C) (ok : tablesOK t)
    (w : I → A → Prop) (c : C) (b : Bool) :
    joined t w c b ↔ bears (decode t) w c b := by
  rw [signedJoin,tablesInverse _ ok]

open Classical in
noncomputable def bits (x : Bool → Prop) : UIF.ValueInference.Support :=
  ⟨decide (x false),decide (x true)⟩

theorem strictTest (x : Bool → Prop) :
    (x false ∧ ¬ x true) ↔
    (UIF.Four.designated (UIF.Four.dec (bits x)) &&
    !UIF.Four.designated (UIF.Four.neg (UIF.Four.dec (bits x)))) = true := by
  rw [← UIF.Four.admission, UIF.Four.rightInv]
  simp [UIF.ValueInference.qualifies,bits]

def source (g : Graph I A C) (w : I → A → Prop) (c : C)
    (complete grant : Prop) (cs : List Clause) : Prop :=
  complete ∧ grant ∧ bears g w c false ∧ ¬ bears g w c true ∧
    UIF.Business.allApplicable (cs.map clauseDecision) = .permit
def target (t : Tables I A C) (w : I → A → Prop) (c : C)
    (complete grant : Prop) (cs : List Clause) : Prop :=
  complete ∧ grant ∧
    (UIF.Four.designated (UIF.Four.dec (bits (joined t w c))) &&
    !UIF.Four.designated (UIF.Four.neg (UIF.Four.dec (bits (joined t w c))))) = true ∧
    evaluate .allPermit cs = .permit

theorem eligible (g : Graph I A C) (w : I → A → Prop) (c : C)
    (complete grant : Prop) (cs : List Clause) :
    source g w c complete grant cs ↔ target (encode g) w c complete grant cs := by
  unfold source target
  rw [← strictTest,signedJoin,signedJoin,UIF.Business.allPermitRefines,and_assoc]

theorem reflects (t : Tables I A C) (ok : tablesOK t)
    (w : I → A → Prop) (c : C) (complete grant : Prop) (cs : List Clause) :
    target t w c complete grant cs ↔ source (decode t) w c complete grant cs := by
  rw [eligible,tablesInverse _ ok]

theorem inhabitedApproval :
    graphOK (exampleGraph false) ∧
    source (exampleGraph false) (fun _ _ => True) () True True [⟨.yes,.permit,0⟩] := by
  constructor
  · intro i e h
    simp [exampleGraph] at h
    subst e
    exact ⟨(),trivial⟩
  refine ⟨trivial,trivial,?_,?_,by decide⟩
  · exact ⟨(),(),trivial,_,rfl,rfl,trivial⟩
  · rintro ⟨i,a,_,e,h,he,_⟩
    simp [exampleGraph] at h
    subst e
    contradiction

theorem conflictingBlocks (g : Graph I A C) (w : I → A → Prop) (c : C)
    (complete grant : Prop) (cs : List Clause) (h : bears g w c true) :
    ¬ target (encode g) w c complete grant cs :=
  fun ht => ((eligible g w c complete grant cs).mpr ht).2.2.2.1 h

theorem marginalTrap :
    (∃ k : Bool, k = true) ∧ (∃ k : Bool, k = false) ∧
    ¬ ∃ k : Bool, k = true ∧ k = false := by decide

theorem modelExpansion {L R K : Type} (l : L → K) (r : R → K)
    (P : L → Prop) (Q : R → Prop) :
    (∀ x, P x → ∃ y, Q y ∧ l x = r y) ↔
    (∀ obs : L → Prop, (∀ x y, P x → Q y → l x = r y → obs x) → ∀ x, P x → obs x) := by
  constructor
  · intro ext obs hold x hx
    obtain ⟨y,hy,eq⟩ := ext x hx
    exact hold x y hx hy eq
  · intro cons
    exact cons (fun x => ∃ y, Q y ∧ l x = r y) (fun _ y _ hy eq => ⟨y,hy,eq⟩)
#print axioms signedJoin
#print axioms reverseJoin
#print axioms strictTest
#print axioms eligible
#print axioms reflects
#print axioms inhabitedApproval
#print axioms conflictingBlocks
#print axioms marginalTrap
#print axioms modelExpansion
/-- Alternative requiring every artifact of an edge to qualify. -/
def whole (g : Graph I A C) (w : I → A → Prop) (i : I) (_ : A) : Prop :=
  ∀ e, g i = some e → ∀ a, e.2 a → w i a
def wholeTable (t : Tables I A C) (w : I → A → Prop) (i : I) (_ : A) : Prop :=
  ∀ a, t.2 i a → w i a

theorem allArtifacts (g : Graph I A C) (w : I → A → Prop) :
    whole g w = wholeTable (encode g) w := by
  funext i a
  apply propext
  constructor
  · rintro h b ⟨e,he,hb⟩
    exact h e he b hb
  · intro h e he b hb
    exact h b ⟨e,he,hb⟩

theorem strictEligible (g : Graph I A C) (w : I → A → Prop) (c : C)
    (complete grant : Prop) (cs : List Clause) :
    source g (whole g w) c complete grant cs ↔
    target (encode g) (wholeTable (encode g) w) c complete grant cs := by
  rw [eligible,allArtifacts]

def mixed : Graph Unit Bool Unit := fun _ => some (((),false), fun _ => True)
def selected (_ : Unit) (a : Bool) : Prop := a = true
theorem evidenceSeparation :
    graphOK mixed ∧ bears mixed selected () false ∧
    ¬ bears mixed (whole mixed selected) () false := by
  constructor
  · intro i e h
    simp [mixed] at h
    subst e
    exact ⟨true,trivial⟩
  refine ⟨⟨(),true,rfl,_,rfl,rfl,trivial⟩,?_⟩
  rintro ⟨i,a,h,_⟩
  have bad : selected i false := h (((),false),fun _ => True) rfl false trivial
  contradiction

#print axioms allArtifacts
#print axioms strictEligible
#print axioms evidenceSeparation
end UIF.Integration
