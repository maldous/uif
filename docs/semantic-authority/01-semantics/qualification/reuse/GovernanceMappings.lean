import Std

/- Selected SACM 2.3 §§11.13–11.15 structure and RC4.2 C25 test,
   source 21fd6de9467c75175910588e26101cc3ee13f55c.
   Typed references, one target, counter flag and no reasoning.
   This profile abstracts from packages, all further metadata and argument
   status. Declaring such a link does not prove the truth of a claim. -/
namespace UIF.GovernanceMappings

variable {I A C : Type}

abbrev Edge (A C : Type) := (C × Bool) × (A → Prop)
abbrev Graph (I A C : Type) := I → Option (Edge A C)
abbrev Tables (I A C : Type) := (I → Option (C × Bool)) × (I → A → Prop)

def graphOK (g : Graph I A C) : Prop :=
  ∀ i e, g i = some e → ∃ a, e.2 a

def tablesOK (r : Tables I A C) : Prop :=
  ∀ i, (∃ k, r.1 i = some k) ↔ ∃ a, r.2 i a

def encode (g : Graph I A C) : Tables I A C :=
  (fun i => (g i).map Prod.fst, fun i a => ∃ e, g i = some e ∧ e.2 a)

def decode (r : Tables I A C) : Graph I A C :=
  fun i => (r.1 i).map (fun k => (k, r.2 i))

theorem forwardValid (g : Graph I A C) (h : graphOK g) : tablesOK (encode g) := by
  intro i
  constructor
  · rintro ⟨k,hk⟩
    cases hv : g i with
    | none => simp [encode,hv] at hk
    | some e =>
      obtain ⟨a,ha⟩ := h i e hv
      exact ⟨a,e,hv,ha⟩
  · rintro ⟨a,e,hg,_⟩
    exact ⟨e.1,by simp [encode,hg]⟩

theorem reverseValid (r : Tables I A C) (h : tablesOK r) : graphOK (decode r) := by
  intro i e he
  cases hv : r.1 i with
  | none => simp [decode,hv] at he
  | some k =>
    simp [decode,hv] at he
    subst e
    exact (h i).mp ⟨k,hv⟩

theorem graphInverse (g : Graph I A C) : decode (encode g) = g := by
  funext i
  cases hv : g i with
  | none => simp [decode,encode,hv]
  | some e =>
    have sources : (encode g).2 i = e.2 := by
      funext a
      apply propext
      constructor
      · rintro ⟨f,hf,ha⟩
        have eq : e = f := Option.some.inj (hv.symm.trans hf)
        subst f
        exact ha
      · exact fun ha => ⟨e,hv,ha⟩
    simp only [decode,sources]
    simp [encode,hv]

theorem tablesInverse (r : Tables I A C) (h : tablesOK r) : encode (decode r) = r := by
  apply Prod.ext
  · funext i
    cases hv : r.1 i <;> simp [encode,decode,hv]
  · funext i a
    cases hv : r.1 i with
    | none =>
      have noSource : ¬ r.2 i a := by
        intro ha
        obtain ⟨k,hk⟩ := (h i).mpr ⟨a,ha⟩
        simp [hv] at hk
      simp [encode,decode,hv,noSource]
    | some k =>
      have hd : decode r i = some (k,r.2 i) := by simp [decode,hv]
      apply propext
      constructor
      · rintro ⟨e,he,ha⟩
        have eq : (k,r.2 i) = e := Option.some.inj (hd.symm.trans he)
        subst e
        exact ha
      · exact fun ha => ⟨(k,r.2 i),hd,ha⟩

def exampleGraph (flag : Bool) : Graph Unit Unit Unit :=
  fun _ => some (((),flag),fun _ => True)

def unsigned (g : Graph I A C) (a : A) (c : C) : Prop :=
  ∃ i e, g i = some e ∧ e.1.1 = c ∧ e.2 a

theorem polarityLoss :
    graphOK (exampleGraph true) ∧ graphOK (exampleGraph false) ∧
    unsigned (exampleGraph true) = unsigned (exampleGraph false) ∧
    exampleGraph true ≠ exampleGraph false := by
  have valid : ∀ b, graphOK (exampleGraph b) := by
    intro b i e he
    simp [exampleGraph] at he
    subst e
    exact ⟨(), trivial⟩
  refine ⟨valid _,valid _,?_,?_⟩
  · funext a c
    simp [unsigned,exampleGraph]
  · intro h
    have impossible := congrFun h ()
    simp [exampleGraph] at impossible

/- C25 semantic validity only. The common domain M contains admissible
   interpretations of the same theory. No computability hypothesis. -/
theorem warrantTest {M : Type} (H D K : M → Prop) :
    ((∃ m, H m ∧ D m) ∧ (∀ m, H m → D m → K m)) ↔
    ((∃ m, H m ∧ D m) ∧ ¬ ∃ m, H m ∧ D m ∧ ¬ K m) := by
  constructor
  · rintro ⟨sat,entails⟩
    refine ⟨sat,?_⟩
    rintro ⟨m,h,d,nk⟩
    exact nk (entails m h d)
  · rintro ⟨sat,nc⟩
    refine ⟨sat,?_⟩
    intro m h d
    exact Classical.byContradiction (fun nk => nc ⟨m,h,d,nk⟩)

#print axioms forwardValid
#print axioms reverseValid
#print axioms graphInverse
#print axioms tablesInverse
#print axioms polarityLoss
#print axioms warrantTest

end UIF.GovernanceMappings
