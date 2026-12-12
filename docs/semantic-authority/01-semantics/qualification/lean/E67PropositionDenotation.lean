import E67TypedScalar
import E67RangeRepresentation

/- C06/C31 scoped structural proposition construction. Payloads are
   already interpreted semantic identity values; catalogue domain
   conformance, expression decoding and applicability of declared
   qualifiers remain independent premises. Assertion occurrence identity
   and truth support are not fields of the constructed key. -/
namespace UIF.E67PropositionDenotation
open UIF.E67TypedScalar (Value)
open UIF.E67RangeRepresentation (RangeKind wellformed sameRange)

structure Arg (A : Type) where
  domain : Nat
  value : Value A

structure FeatureSpec where
  identity : Nat
  domain : Nat
  lower : Nat
  upper : Option Nat
  kind : RangeKind

structure FeatureBinding (A : Type) where
  identity : Nat
  occurrences : List (Arg A)

structure Signature where
  predicate : Nat
  domains : List Nat
  qualifiers : List FeatureSpec

structure Key (A : Type) where
  predicate : Nat
  arguments : List (Arg A)
  qualifiers : List (FeatureBinding A)

def typedKnown {A : Type} (domain : Nat) (a : Arg A) : Prop :=
  a.domain = domain ∧ ∃ x, a.value = .known x

def orderedArgs {A : Type} : List Nat → List (Arg A) → Prop
  | [],[] => True
  | d::ds,a::as => typedKnown d a ∧ orderedArgs ds as
  | _,_ => False

def featureOK {A : Type} (s : FeatureSpec) (b : FeatureBinding A) : Prop :=
  s.identity = b.identity ∧
    s.lower ≤ b.occurrences.length ∧
    (∀ n, s.upper = some n → b.occurrences.length ≤ n) ∧
    (∀ a, a ∈ b.occurrences → typedKnown s.domain a) ∧
    wellformed s.kind (b.occurrences.map Arg.value)

def valid {A : Type} (s : Signature) (args : List (Arg A))
    (bindings : List (FeatureBinding A)) : Prop :=
  orderedArgs s.domains args ∧
    (s.qualifiers.map FeatureSpec.identity).Nodup ∧
    (bindings.map FeatureBinding.identity).Nodup ∧
    (∀ q, q ∈ s.qualifiers → ∃ b, b ∈ bindings ∧ featureOK q b) ∧
    (∀ b, b ∈ bindings → ∃ q, q ∈ s.qualifiers ∧ featureOK q b)

noncomputable def construct {A : Type} (s : Signature) (args : List (Arg A))
    (bindings : List (FeatureBinding A)) : Value (Key A) := by
  classical
  exact if valid s args bindings then .known ⟨s.predicate,args,bindings⟩ else .invalid

theorem arityExact {A : Type} (ds : List Nat) (args : List (Arg A))
    (h : orderedArgs ds args) : ds.length = args.length := by
  induction ds generalizing args with
  | nil => cases args <;> simp_all [orderedArgs]
  | cons d ds ih =>
    cases args with
    | nil => simp [orderedArgs] at h
    | cons a as =>
      have ht : orderedArgs ds as := h.2
      simp [ih as ht]

theorem knownArg {A : Type} (ds : List Nat) (args : List (Arg A))
    (h : orderedArgs ds args) (a : Arg A) (ha : a ∈ args) :
    ∃ d, d ∈ ds ∧ typedKnown d a := by
  induction ds generalizing args with
  | nil =>
    cases args with
    | nil => simp at ha
    | cons b bs => simp [orderedArgs] at h
  | cons d ds ih =>
    cases args with
    | nil => simp at ha
    | cons b bs =>
      rcases List.mem_cons.mp ha with he | ht
      · subst a
        exact ⟨d,List.mem_cons.mpr (Or.inl rfl),h.1⟩
      · obtain ⟨e,he,hk⟩ := ih bs h.2 ht
        exact ⟨e,List.mem_cons.mpr (Or.inr he),hk⟩

theorem constructionExact {A : Type} (s : Signature) (args : List (Arg A))
    (bs : List (FeatureBinding A)) (k : Key A) :
    construct s args bs = .known k ↔ valid s args bs ∧ k = ⟨s.predicate,args,bs⟩ := by
  classical
  by_cases h : valid s args bs
  · simp [construct,h,eq_comm]
  · simp [construct,h]

theorem nonknownArgumentBlocks {A : Type} (s : Signature) (args : List (Arg A))
    (bs : List (FeatureBinding A)) (a : Arg A) (ha : a ∈ args)
    (hn : ∀ x, a.value ≠ .known x) (k : Key A) :
    construct s args bs ≠ .known k := by
  intro h
  have hv := ((constructionExact s args bs k).mp h).1
  obtain ⟨_,_,_,x,hx⟩ := knownArg s.domains args hv.1 a ha
  exact hn x hx

theorem missingQualifierBlocks {A : Type} (s : Signature) (args : List (Arg A))
    (bs : List (FeatureBinding A)) (q : FeatureSpec) (hq : q ∈ s.qualifiers)
    (hn : ∀ b, b ∈ bs → ¬ featureOK q b) (k : Key A) :
    construct s args bs ≠ .known k := by
  intro h
  have hv := ((constructionExact s args bs k).mp h).1
  obtain ⟨b,hb,hf⟩ := hv.2.2.2.1 q hq
  exact hn b hb hf

theorem extraQualifierBlocks {A : Type} (s : Signature) (args : List (Arg A))
    (bs : List (FeatureBinding A)) (b : FeatureBinding A) (hb : b ∈ bs)
    (hn : ∀ q, q ∈ s.qualifiers → ¬ featureOK q b) (k : Key A) :
    construct s args bs ≠ .known k := by
  intro h
  have hv := ((constructionExact s args bs k).mp h).1
  obtain ⟨q,hq,hf⟩ := hv.2.2.2.2 b hb
  exact hn q hq hf

theorem duplicateQualifierBlocks {A : Type} (s : Signature) (args : List (Arg A))
    (bs : List (FeatureBinding A)) (hn : ¬ (bs.map FeatureBinding.identity).Nodup)
    (k : Key A) : construct s args bs ≠ .known k :=
  fun h => hn ((constructionExact s args bs k).mp h).1.2.2.1

theorem qualifierPermutation {A : Type} (s : Signature) (args : List (Arg A))
    (bs cs : List (FeatureBinding A)) (hp : bs.Perm cs) :
    valid s args bs ↔ valid s args cs := by
  constructor
  · intro h
    refine ⟨h.1,h.2.1,(hp.map FeatureBinding.identity).nodup_iff.mp h.2.2.1,?_,?_⟩
    · intro q hq
      obtain ⟨b,hb,hf⟩ := h.2.2.2.1 q hq
      exact ⟨b,hp.mem_iff.mp hb,hf⟩
    · intro b hb
      exact h.2.2.2.2 b (hp.mem_iff.mpr hb)
  · intro h
    refine ⟨h.1,h.2.1,(hp.map FeatureBinding.identity).nodup_iff.mpr h.2.2.1,?_,?_⟩
    · intro q hq
      obtain ⟨b,hb,hf⟩ := h.2.2.2.1 q hq
      exact ⟨b,hp.mem_iff.mpr hb,hf⟩
    · intro b hb
      exact h.2.2.2.2 b (hp.mem_iff.mp hb)

-- Semantic equivalence of qualifier occurrence populations under the
-- declared collection interpretation, not raw key list equality.
def equivalentFeature {A : Type} (s : FeatureSpec)
    (b c : FeatureBinding A) : Prop :=
  featureOK s b ∧ featureOK s c ∧
    sameRange s.kind (b.occurrences.map Arg.value) (c.occurrences.map Arg.value)

theorem equivalentFeaturePerm {A : Type} (s : FeatureSpec) (b c : FeatureBinding A)
    (h : equivalentFeature s b c) :
    (b.occurrences.map Arg.value).Perm (c.occurrences.map Arg.value) :=
  UIF.E67RangeRepresentation.sameQualifiedRangePerm s.kind _ _
    h.1.2.2.2.2 h.2.1.2.2.2.2 h.2.2

theorem nullaryWitness (A : Type) (p : Nat) :
    valid (A := A) ⟨p,[],[]⟩ [] [] := by
  simp [valid,orderedArgs]

#print axioms arityExact
#print axioms knownArg
#print axioms constructionExact
#print axioms nonknownArgumentBlocks
#print axioms missingQualifierBlocks
#print axioms extraQualifierBlocks
#print axioms duplicateQualifierBlocks
#print axioms qualifierPermutation
#print axioms equivalentFeaturePerm
#print axioms nullaryWitness
end UIF.E67PropositionDenotation
