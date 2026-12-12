import Std

/- Provisional 2010 organisational reference interpretation. A typed
   human-facing relation vocabulary translates into canonical role
   occurrences with exact abstract identities, context and valid-time.
   The target is a proposed domain relation representation, NOT the
   decoded RC4.2 catalogue. No universal seven-layer invariant, authority
   judgment, or operational execution is imposed. -/
namespace UIF.OrganisationalRelations

structure Identity where
  namespaceId : Nat
  logicalId : Nat
  revision : Nat
  deriving DecidableEq

inductive Kind where
  | organisation | principal | product | feature | resource | process | service | orgFunction
  deriving DecidableEq

structure Ref (k : Kind) where
  identity : Identity
  deriving DecidableEq

structure Node where
  kind : Kind
  identity : Identity
  deriving DecidableEq

def pack {k : Kind} (r : Ref k) : Node := ⟨k,r.identity⟩

inductive Fact where
  | produces : Ref .organisation → Ref .product → Fact
  | hasFeature : Ref .product → Ref .feature → Fact
  | supplies : Ref .principal → Ref .feature → Ref .principal → Fact
  | realises : Ref .process → Ref .product → Fact
  | uses : Ref .process → Ref .resource → Fact
  | delivers : Ref .process → Ref .service → Fact
  | consumes : Ref .principal → Ref .service → Fact
  | serviceFor : Ref .service → Ref .principal → Ref .principal → Fact
  | assigned : Ref .principal → Ref .orgFunction → Fact
  | depends : Ref .orgFunction → Ref .orgFunction → Fact
  deriving DecidableEq

structure Metadata where
  identity : Identity
  context : Identity
  validFrom : Int
  validUntil : Int
  deriving DecidableEq

structure Occurrence where
  metadata : Metadata
  fact : Fact
  deriving DecidableEq

structure Row where
  metadata : Metadata
  predicate : Nat
  bindings : List (Nat × Node)
  deriving DecidableEq

-- Domain relation type tags and role tags are explicit, not inferred
-- from display labels, and the role order is a chosen canonical encoding.
def encode (x : Occurrence) : Row :=
  match x.fact with
  | .produces a b => ⟨x.metadata,0,[(0,pack a),(1,pack b)]⟩
  | .hasFeature a b => ⟨x.metadata,1,[(0,pack a),(1,pack b)]⟩
  | .supplies a b c => ⟨x.metadata,2,[(0,pack a),(1,pack b),(2,pack c)]⟩
  | .realises a b => ⟨x.metadata,3,[(0,pack a),(1,pack b)]⟩
  | .uses a b => ⟨x.metadata,4,[(0,pack a),(1,pack b)]⟩
  | .delivers a b => ⟨x.metadata,5,[(0,pack a),(1,pack b)]⟩
  | .consumes a b => ⟨x.metadata,6,[(0,pack a),(1,pack b)]⟩
  | .serviceFor a b c => ⟨x.metadata,7,[(0,pack a),(1,pack b),(2,pack c)]⟩
  | .assigned a b => ⟨x.metadata,8,[(0,pack a),(1,pack b)]⟩
  | .depends a b => ⟨x.metadata,9,[(0,pack a),(1,pack b)]⟩

def decode (r : Row) : Option Occurrence :=
  match r.predicate,r.bindings with
  | 0,[(0,⟨.organisation,a⟩),(1,⟨.product,b⟩)] =>
    some ⟨r.metadata,.produces ⟨a⟩ ⟨b⟩⟩
  | 1,[(0,⟨.product,a⟩),(1,⟨.feature,b⟩)] =>
    some ⟨r.metadata,.hasFeature ⟨a⟩ ⟨b⟩⟩
  | 2,[(0,⟨.principal,a⟩),(1,⟨.feature,b⟩),(2,⟨.principal,c⟩)] =>
    some ⟨r.metadata,.supplies ⟨a⟩ ⟨b⟩ ⟨c⟩⟩
  | 3,[(0,⟨.process,a⟩),(1,⟨.product,b⟩)] =>
    some ⟨r.metadata,.realises ⟨a⟩ ⟨b⟩⟩
  | 4,[(0,⟨.process,a⟩),(1,⟨.resource,b⟩)] =>
    some ⟨r.metadata,.uses ⟨a⟩ ⟨b⟩⟩
  | 5,[(0,⟨.process,a⟩),(1,⟨.service,b⟩)] =>
    some ⟨r.metadata,.delivers ⟨a⟩ ⟨b⟩⟩
  | 6,[(0,⟨.principal,a⟩),(1,⟨.service,b⟩)] =>
    some ⟨r.metadata,.consumes ⟨a⟩ ⟨b⟩⟩
  | 7,[(0,⟨.service,a⟩),(1,⟨.principal,b⟩),(2,⟨.principal,c⟩)] =>
    some ⟨r.metadata,.serviceFor ⟨a⟩ ⟨b⟩ ⟨c⟩⟩
  | 8,[(0,⟨.principal,a⟩),(1,⟨.orgFunction,b⟩)] =>
    some ⟨r.metadata,.assigned ⟨a⟩ ⟨b⟩⟩
  | 9,[(0,⟨.orgFunction,a⟩),(1,⟨.orgFunction,b⟩)] =>
    some ⟨r.metadata,.depends ⟨a⟩ ⟨b⟩⟩
  | _,_ => none

theorem roundTrip (x : Occurrence) : decode (encode x) = some x := by
  rcases x with ⟨m,f⟩
  cases f <;> rfl

theorem injectiveEncoding (a b : Occurrence) (h : encode a = encode b) :
    a = b := by
  have he := congrArg decode h
  rw [roundTrip,roundTrip] at he
  exact Option.some.inj he

theorem exactMetadata (x : Occurrence) : (encode x).metadata = x.metadata := by
  rcases x with ⟨m,f⟩
  cases f <;> rfl

theorem graphRoundTrip (xs : List Occurrence) :
    (xs.map encode).map decode = xs.map some := by
  induction xs with
  | nil => rfl
  | cons x xs ih => simp [roundTrip,ih]

theorem wrongParticipantKind (m : Metadata) (a b : Identity) :
    decode ⟨m,0,[(0,⟨.principal,a⟩),(1,⟨.product,b⟩)]⟩ = none := rfl

theorem wrongRoleOrder (m : Metadata) (a b : Identity) :
    decode ⟨m,0,[(1,⟨.product,b⟩),(0,⟨.organisation,a⟩)]⟩ = none := rfl

theorem missingParticipant (m : Metadata) (a : Identity) :
    decode ⟨m,0,[(0,⟨.organisation,a⟩)]⟩ = none := rfl

-- A view projects already interpreted occurrences. This is only claim
-- inclusion, not the complete observer-scoped disclosure theory.
def project (keep : Occurrence → Bool) (xs : List Occurrence) :=
  xs.filter keep

theorem viewSound (keep : Occurrence → Bool) (xs : List Occurrence) (x : Occurrence) :
    x ∈ project keep xs → x ∈ xs :=
  fun h => (List.mem_filter.mp h).1

theorem viewExactForRetained (keep : Occurrence → Bool) (xs : List Occurrence) (x : Occurrence) :
    x ∈ project keep xs ↔ x ∈ xs ∧ keep x = true := by
  simp [project]

theorem viewRoundTrip (keep : Occurrence → Bool) (xs : List Occurrence) :
    ((project keep xs).map encode).map decode = (project keep xs).map some :=
  graphRoundTrip _

def ident (n : Nat) : Identity := ⟨1,n,1⟩
def occMeta (n : Nat) : Metadata := ⟨ident n,ident 100,0,10⟩

-- The same actor supplies a feature in one context and consumes a
-- service in another occurrence. No claim of unconditional compatibility.
def dualRole : List Occurrence :=
  [⟨occMeta 20,.supplies ⟨ident 1⟩ ⟨ident 2⟩ ⟨ident 3⟩⟩,
   ⟨{occMeta 21 with context := ident 101},.consumes ⟨ident 1⟩ ⟨ident 4⟩⟩]

theorem dualRoleWitness :
    (dualRole.map encode).map decode = dualRole.map some ∧ dualRole.length = 2 :=
  ⟨graphRoundTrip dualRole,rfl⟩

-- General typed vocabulary can encode a graph not having seven functions.
def twoFunctionPopulation : List (Ref .orgFunction) := [⟨ident 1⟩,⟨ident 2⟩]

def twoFunctionCycle : List Occurrence :=
  [⟨occMeta 30,.depends ⟨ident 1⟩ ⟨ident 2⟩⟩,
   ⟨occMeta 31,.depends ⟨ident 2⟩ ⟨ident 1⟩⟩]
theorem optionalLayerWitness :
    (twoFunctionCycle.map encode).map decode = twoFunctionCycle.map some ∧
      twoFunctionPopulation.length = 2 ∧ twoFunctionPopulation.length ≠ 7 :=
  ⟨graphRoundTrip twoFunctionCycle,rfl,by decide⟩

-- Explicit shared identities across the historical chain. The witness
-- asserts representability of relation shape, not real-world authority,
-- outcome satisfaction, evidence fitness or normative catalogue validity.
def historicalChain : List Occurrence :=
  [⟨occMeta 40,.produces ⟨ident 1⟩ ⟨ident 2⟩⟩,
   ⟨occMeta 41,.hasFeature ⟨ident 2⟩ ⟨ident 3⟩⟩,
   ⟨occMeta 42,.supplies ⟨ident 4⟩ ⟨ident 3⟩ ⟨ident 5⟩⟩,
   ⟨occMeta 43,.realises ⟨ident 6⟩ ⟨ident 2⟩⟩,
   ⟨occMeta 44,.uses ⟨ident 6⟩ ⟨ident 7⟩⟩,
   ⟨occMeta 45,.delivers ⟨ident 6⟩ ⟨ident 8⟩⟩,
   ⟨occMeta 46,.consumes ⟨ident 9⟩ ⟨ident 8⟩⟩,
   ⟨occMeta 47,.serviceFor ⟨ident 8⟩ ⟨ident 5⟩ ⟨ident 9⟩⟩]

theorem historicalChainWitness :
    (historicalChain.map encode).map decode = historicalChain.map some ∧
      historicalChain.length = 8 :=
  ⟨graphRoundTrip historicalChain,rfl⟩

#print axioms roundTrip
#print axioms injectiveEncoding
#print axioms exactMetadata
#print axioms graphRoundTrip
#print axioms wrongParticipantKind
#print axioms wrongRoleOrder
#print axioms missingParticipant
#print axioms viewSound
#print axioms viewExactForRetained
#print axioms viewRoundTrip
#print axioms dualRoleWitness
#print axioms optionalLayerWitness
#print axioms historicalChainWitness
end UIF.OrganisationalRelations
