import E67RelationPopulation
import OrganisationalRelations

/- Provisional domain bridge to selected RC4.2 relation fields, using
   shared C06 mathematical carriers. Synthetic exact tokens stand for
   independently resolved declarations; actual package, envelope,
   reference contracts, context feature, inherited conformance and
   uniqueness expression remain open. No global RoleBinding.position
   is invented. The source order is reconstructed from declared roles. -/
namespace UIF.OrganisationalRelationBridge
open UIF.OrganisationalRelations (Identity Kind Node Metadata Occurrence Row encode decode)
open UIF.E67ReferenceDenotation (Exact)
open UIF.E67RelationPopulation (RoleDecl Binding RelationRow ResolvedParticipant roleRows qualified)

def recordKind : Kind → Nat
  | .principal => 1
  | _ => 2

def domainCode : Kind → Nat
  | .organisation => 0 | .principal => 1 | .product => 2 | .feature => 3
  | .resource => 4 | .process => 5 | .service => 6 | .orgFunction => 7

def exact (record : Nat) (i : Identity) : Exact :=
  ⟨⟨i.namespaceId,record,i.logicalId⟩,i.revision⟩

def identityOf (e : Exact) : Identity :=
  ⟨e.subject.namespaceId,e.subject.logicalId,e.revision⟩

def declaration (record token : Nat) : Exact := exact record ⟨900,token,1⟩
def relationKey (tag : Nat) : Exact := declaration 3 tag
def typeKey (k : Kind) : Exact := declaration 4 (domainCode k)
def roleKey (tag slot : Nat) : Exact := declaration 5 (tag*3+slot)
def contractKey (tag slot : Nat) : Exact := declaration 6 (tag*3+slot)

def kinds : Nat → List Kind
  | 0 => [.organisation,.product]
  | 1 => [.product,.feature]
  | 2 => [.principal,.feature,.principal]
  | 3 => [.process,.product]
  | 4 => [.process,.resource]
  | 5 => [.process,.service]
  | 6 => [.principal,.service]
  | 7 => [.service,.principal,.principal]
  | 8 => [.principal,.orgFunction]
  | 9 => [.orgFunction,.orgFunction]
  | _ => []

def declareRole (tag slot : Nat) (k : Kind) : RoleDecl :=
  ⟨roleKey tag slot,relationKey tag,typeKey k,1,some 1,false,true,contractKey tag slot⟩

def declaredRoles (tag : Nat) : List RoleDecl :=
  (kinds tag).zipIdx |>.map (fun p => declareRole tag p.2 p.1)

def relationOf (row : Row) : RelationRow :=
  ⟨exact 7 row.metadata.identity,relationKey row.predicate⟩

def bindingOf (row : Row) (p : Nat × Node) : Binding :=
  ⟨exact 8 ⟨row.metadata.identity.namespaceId,
    row.metadata.identity.logicalId*3+p.1,row.metadata.identity.revision⟩,
    (relationOf row).identity,roleKey row.predicate p.1,
    exact (recordKind p.2.kind) p.2.identity,none⟩

def bindingsOf (row : Row) : List Binding := row.bindings.map (bindingOf row)

-- The independently declared role slot is not a stored global position.
def recoverRole (tag slot : Nat) (k : Kind) (bs : List Binding) : Option (Nat × Node) :=
  match UIF.E67ReferenceDenotation.sole (roleRows (declareRole tag slot k) bs) with
  | some b => some (slot,⟨k,identityOf b.participant⟩)
  | none => none

def recoverRows (tag : Nat) (bs : List Binding) : Option (List (Nat × Node)) :=
  (kinds tag).zipIdx |>.mapM (fun p => recoverRole tag p.2 p.1 bs)

def recover (m : Metadata) (tag : Nat) (bs : List Binding) : Option Occurrence :=
  match recoverRows tag bs with
  | some xs => decode ⟨m,tag,xs⟩
  | none => none

theorem exactIdentity (r : Nat) (i : Identity) : identityOf (exact r i) = i := by
  cases i
  rfl

theorem bindingOwner (row : Row) (b : Binding) (h : b ∈ bindingsOf row) :
    b.owner = (relationOf row).identity := by
  obtain ⟨p,_,he⟩ := List.mem_map.mp h
  rw [← he]
  rfl

theorem noGlobalPosition (row : Row) (b : Binding) (h : b ∈ bindingsOf row) :
    b.position = none := by
  obtain ⟨p,_,he⟩ := List.mem_map.mp h
  rw [← he]
  rfl

theorem declaredRoleOwner (tag : Nat) (r : RoleDecl) (h : r ∈ declaredRoles tag) :
    r.owner = relationKey tag := by
  obtain ⟨p,_,he⟩ := List.mem_map.mp h
  rw [← he]
  rfl

theorem declaredSingleton (tag : Nat) (r : RoleDecl) (h : r ∈ declaredRoles tag) :
    r.minimum = 1 ∧ r.maximum = some 1 ∧ r.ordered = false := by
  obtain ⟨p,_,he⟩ := List.mem_map.mp h
  rw [← he]
  exact ⟨rfl,rfl,rfl⟩

theorem rowShape (x : Occurrence) :
    (encode x).bindings.map (fun p => p.2.kind) = kinds (encode x).predicate := by
  rcases x with ⟨m,f⟩
  cases f <;> rfl

theorem reconstructRows (x : Occurrence) :
    recoverRows (encode x).predicate (bindingsOf (encode x)) =
      some (encode x).bindings := by
  rcases x with ⟨m,f⟩
  cases f <;> rfl

theorem reconstructOccurrence (x : Occurrence) :
    recover x.metadata (encode x).predicate (bindingsOf (encode x)) = some x := by
  unfold recover
  rw [reconstructRows]
  have hm := UIF.OrganisationalRelations.exactMetadata x
  rw [← hm]
  exact UIF.OrganisationalRelations.roundTrip x

theorem solePermutation {α : Type} (xs ys : List α) (h : xs.Perm ys) :
    UIF.E67ReferenceDenotation.sole xs = UIF.E67ReferenceDenotation.sole ys := by
  cases hx : UIF.E67ReferenceDenotation.sole xs with
  | some a =>
    have he := (UIF.E67ReferenceDenotation.soleIff _ _).mp hx
    have hy : ys = [a] := by
      rw [he] at h
      exact (List.perm_singleton.mp h.symm)
    exact ((UIF.E67ReferenceDenotation.soleIff _ _).mpr hy).symm
  | none =>
    cases hy : UIF.E67ReferenceDenotation.sole ys with
    | none => rfl
    | some a =>
      have he := (UIF.E67ReferenceDenotation.soleIff _ _).mp hy
      rw [he] at h
      have hxs : xs = [a] := List.perm_singleton.mp h
      have hsome := (UIF.E67ReferenceDenotation.soleIff _ _).mpr hxs
      rw [hx] at hsome
      contradiction

theorem recoverRolePermutation (tag slot : Nat) (k : Kind) (xs ys : List Binding)
    (h : xs.Perm ys) : recoverRole tag slot k xs = recoverRole tag slot k ys := by
  unfold recoverRole
  rw [solePermutation _ _ (UIF.E67RelationPopulation.roleRowsPermutation _ _ _ h)]

theorem mapRecoverPermutation (tag : Nat) (ks : List (Kind × Nat))
    (xs ys : List Binding) (h : xs.Perm ys) :
    ks.mapM (fun p => recoverRole tag p.2 p.1 xs) =
      ks.mapM (fun p => recoverRole tag p.2 p.1 ys) := by
  have hf : (fun p : Kind × Nat => recoverRole tag p.2 p.1 xs) =
      (fun p : Kind × Nat => recoverRole tag p.2 p.1 ys) := by
    funext p
    exact recoverRolePermutation tag p.2 p.1 xs ys h
  rw [hf]

theorem recoverPermutation (m : Metadata) (tag : Nat) (xs ys : List Binding)
    (h : xs.Perm ys) : recover m tag xs = recover m tag ys := by
  unfold recover recoverRows
  rw [mapRecoverPermutation tag _ xs ys h]

theorem qualifiedRoundTrip (x : Occurrence) (ps : List ResolvedParticipant)
    (rs : List RoleDecl) (bs : List Binding)
    (h : qualified (relationOf (encode x)) ps (declaredRoles (encode x).predicate)
      rs (bindingsOf (encode x)) bs) :
    recover x.metadata (encode x).predicate bs = some x := by
  rw [recoverPermutation _ _ _ _ h.2.1]
  exact reconstructOccurrence x

#print axioms exactIdentity
#print axioms bindingOwner
#print axioms noGlobalPosition
#print axioms declaredRoleOwner
#print axioms declaredSingleton
#print axioms rowShape
#print axioms reconstructRows
#print axioms reconstructOccurrence
#print axioms solePermutation
#print axioms recoverRolePermutation
#print axioms mapRecoverPermutation
#print axioms recoverPermutation
#print axioms qualifiedRoundTrip
end UIF.OrganisationalRelationBridge
