import E67ScalarClosure

/- Scoped mathematical model of exact named parameter binding in C31.
   Domain and language identifiers stand for independently resolved exact
   revisions. This module does not qualify catalogue decoding or all domain
   predicates. A binding can carry a nonknown value without supplying a
   default or coercing it to false. -/
namespace UIF.E67NamedParameters
open UIF.E67TypedScalar

inductive ScalarSort where
  | boolean | integer
  deriving DecidableEq

structure Domain where
  revision : Nat
  sort : ScalarSort
  deriving DecidableEq

structure Declaration where
  name : Nat
  domain : Domain
  deriving DecidableEq

inductive Payload where
  | boolean : Value Bool → Payload
  | integer : Value Int → Payload

structure Binding where
  name : Nat
  domain : Domain
  payload : Payload

def payloadSort : Payload → ScalarSort
  | .boolean _ => .boolean
  | .integer _ => .integer

def bindingMatches (d : Declaration) (b : Binding) : Prop :=
  b.name = d.name ∧ b.domain = d.domain ∧ payloadSort b.payload = d.domain.sort

def complete (decls : List Declaration) (bindings : List Binding) : Prop :=
  (decls.map Declaration.name).Nodup ∧
  (bindings.map Binding.name).Nodup ∧
  (∀ d, d ∈ decls → ∃ b, b ∈ bindings ∧ bindingMatches d b) ∧
  (∀ b, b ∈ bindings → ∃ d, d ∈ decls ∧ bindingMatches d b)

theorem exactDomain (d : Declaration) (b : Binding) (h : bindingMatches d b) :
    b.domain.revision = d.domain.revision :=
  congrArg Domain.revision h.2.1

theorem noSortCoercion (d : Declaration) (b : Binding)
    (h : bindingMatches d b) : payloadSort b.payload = d.domain.sort :=
  h.2.2

theorem missingBlocks (decls : List Declaration) (bindings : List Binding)
    (d : Declaration) (hd : d ∈ decls)
    (hm : ∀ b, b ∈ bindings → ¬ bindingMatches d b) :
    ¬ complete decls bindings := by
  intro h
  obtain ⟨b,hb,he⟩ := h.2.2.1 d hd
  exact hm b hb he

theorem extraBlocks (decls : List Declaration) (bindings : List Binding)
    (b : Binding) (hb : b ∈ bindings)
    (hm : ∀ d, d ∈ decls → ¬ bindingMatches d b) :
    ¬ complete decls bindings := by
  intro h
  obtain ⟨d,hd,he⟩ := h.2.2.2 b hb
  exact hm d hd he

theorem duplicateDeclarationsBlock (decls : List Declaration) (bindings : List Binding)
    (h : ¬ (decls.map Declaration.name).Nodup) :
    ¬ complete decls bindings :=
  fun hc => h hc.1

theorem duplicateBindingsBlock (decls : List Declaration) (bindings : List Binding)
    (h : ¬ (bindings.map Binding.name).Nodup) :
    ¬ complete decls bindings :=
  fun hc => h hc.2.1

theorem wrongRevisionBlocksMatch (d : Declaration) (b : Binding)
    (h : b.domain.revision ≠ d.domain.revision) : ¬ bindingMatches d b :=
  fun hm => h (exactDomain d b hm)

theorem orderIndependent (decls decls' : List Declaration) (bindings bindings' : List Binding)
    (hd : decls.Perm decls') (hb : bindings.Perm bindings') :
    complete decls bindings ↔ complete decls' bindings' := by
  constructor
  · intro h
    refine ⟨(hd.map Declaration.name).nodup_iff.mp h.1,
      (hb.map Binding.name).nodup_iff.mp h.2.1,?_,?_⟩
    · intro d hm
      obtain ⟨b,hbm,he⟩ := h.2.2.1 d (hd.mem_iff.mpr hm)
      exact ⟨b,hb.mem_iff.mp hbm,he⟩
    · intro b hm
      obtain ⟨d,hdm,he⟩ := h.2.2.2 b (hb.mem_iff.mpr hm)
      exact ⟨d,hd.mem_iff.mp hdm,he⟩
  · intro h
    refine ⟨(hd.map Declaration.name).nodup_iff.mpr h.1,
      (hb.map Binding.name).nodup_iff.mpr h.2.1,?_,?_⟩
    · intro d hm
      obtain ⟨b,hbm,he⟩ := h.2.2.1 d (hd.mem_iff.mp hm)
      exact ⟨b,hb.mem_iff.mpr hbm,he⟩
    · intro b hm
      obtain ⟨d,hdm,he⟩ := h.2.2.2 b (hb.mem_iff.mp hm)
      exact ⟨d,hd.mem_iff.mpr hdm,he⟩

def exampleDecl : Declaration := ⟨1,⟨10,.boolean⟩⟩
def exampleBinding : Binding := ⟨1,⟨10,.boolean⟩,.boolean .unknown⟩

theorem nonknownBindingWitness : complete [exampleDecl] [exampleBinding] := by
  refine ⟨by simp [exampleDecl],by simp [exampleBinding],?_,?_⟩
  · intro d hd
    have he := List.mem_singleton.mp hd
    subst d
    exact ⟨exampleBinding,by simp,by simp [bindingMatches,exampleDecl,exampleBinding,payloadSort]⟩
  · intro b hb
    have he := List.mem_singleton.mp hb
    subst b
    exact ⟨exampleDecl,by simp,by simp [bindingMatches,exampleDecl,exampleBinding,payloadSort]⟩

#print axioms exactDomain
#print axioms noSortCoercion
#print axioms missingBlocks
#print axioms extraBlocks
#print axioms duplicateDeclarationsBlock
#print axioms duplicateBindingsBlock
#print axioms wrongRevisionBlocksMatch
#print axioms orderIndependent
#print axioms nonknownBindingWitness
end UIF.E67NamedParameters
