import Std

/- C06 / SEM-003. Binary assignment represented with a tuple key.
   Set semantics over arbitrary carriers. No order, nulls or temporal projection.
   Reviewed source 21fd6de9467c75175910588e26101cc3ee13f55c. -/
namespace UIF.Correlation
variable {K A B : Type}

def employee (r : K → A → B → Prop) (k : K) (a : A) := ∃ b, r k a b
def department (r : K → A → B → Prop) (k : K) (b : B) := ∃ a, r k a b
def joinKey (p : K → A → Prop) (q : K → B → Prop) (k : K) (a : A) (b : B) :=
  p k a ∧ q k b

/-- One FD suffices for the decomposition R(K,A,B) into KA and KB. -/
def determinesEmployee (r : K → A → B → Prop) :=
  ∀ k a a' b b', r k a b → r k a' b' → a = a'

theorem keyedRoundTrip (r : K → A → B → Prop) (fd : determinesEmployee r) :
    joinKey (employee r) (department r) = r := by
  funext k a b
  apply propext
  constructor
  · rintro ⟨⟨b', hab'⟩, ⟨a', ha'b⟩⟩
    have eq := fd k a a' b' b hab' ha'b
    exact eq.symm ▸ ha'b
  · intro h
    exact ⟨⟨b, h⟩, ⟨a, h⟩⟩

/-- The reverse round trip needs equal key coverage, even for functional columns. -/
theorem columnRoundTrip (p : K → A → Prop) (q : K → B → Prop) :
    (employee (joinKey p q) = p ∧ department (joinKey p q) = q) ↔
    (∀ k, (∃ a, p k a) ↔ (∃ b, q k b)) := by
  constructor
  · rintro ⟨hp, hq⟩ k
    constructor
    · rintro ⟨a, ha⟩
      rw [← hp] at ha
      obtain ⟨b, _, hb⟩ := ha
      exact ⟨b, hb⟩
    · rintro ⟨b, hb⟩
      rw [← hq] at hb
      obtain ⟨a, ha, _⟩ := hb
      exact ⟨a, ha⟩
  · intro cover
    constructor
    · funext k a
      apply propext
      constructor
      · rintro ⟨_, ha, _⟩
        exact ha
      · intro ha
        obtain ⟨b, hb⟩ := (cover k).mp ⟨a, ha⟩
        exact ⟨b, ha, hb⟩
    · funext k b
      apply propext
      constructor
      · rintro ⟨_, _, hb⟩
        exact hb
      · intro hb
        obtain ⟨a, ha⟩ := (cover k).mpr ⟨b, hb⟩
        exact ⟨a, ha, hb⟩

def margins (r : A → B → Prop) := ((fun a => ∃ b, r a b), (fun b => ∃ a, r a b))
def original (a b : Bool) := a = b
def swapped (a b : Bool) := a = !b

theorem sameMargins : margins original = margins swapped := by
  apply Prod.ext
  · funext a
    exact propext ⟨fun _ => ⟨!a, by simp [swapped]⟩, fun _ => ⟨a, rfl⟩⟩
  · funext b
    exact propext ⟨fun _ => ⟨!b, rfl⟩, fun _ => ⟨b, rfl⟩⟩

theorem noUnkeyedInverse :
    ¬ ∃ g : ((Bool → Prop) × (Bool → Prop)) → Bool → Bool → Prop,
      ∀ r, g (margins r) = r := by
  rintro ⟨g, hg⟩
  have h : original = swapped := (hg original).symm.trans
    ((congrArg g sameMargins).trans (hg swapped))
  have e : original false false := rfl
  rw [h] at e
  exact Bool.false_ne_true e

theorem keyReuseSpurious :
    let r := fun (_ : Unit) (a b : Bool) => a = b
    joinKey (employee r) (department r) () false true ∧ ¬r () false true := by
  exact ⟨⟨⟨false, rfl⟩, ⟨true, rfl⟩⟩, Bool.false_ne_true⟩

#print axioms keyedRoundTrip
#print axioms columnRoundTrip
#print axioms sameMargins
#print axioms noUnkeyedInverse
#print axioms keyReuseSpurious
end UIF.Correlation
