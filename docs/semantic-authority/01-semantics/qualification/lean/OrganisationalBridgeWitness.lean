import OrganisationalRelationBridge

/- Concrete nonempty C06 witness in the selected relation-field carrier.
   The subject and role populations are independently specified below.
   This does not assert admission of an actual RC4.2 domain package. -/
namespace UIF.OrganisationalBridgeWitness
open UIF.OrganisationalRelations (Occurrence ident occMeta encode)
open UIF.OrganisationalRelationBridge
open UIF.E67RelationPopulation (RoleDecl Binding RelationRow ResolvedParticipant qualified belongs roleOK roleRows participantConforms)

def occurrence : Occurrence :=
  ⟨occMeta 100,.supplies ⟨ident 1⟩ ⟨ident 2⟩ ⟨ident 3⟩⟩

def subjects : List ResolvedParticipant :=
  [⟨exact 1 (ident 1),[typeKey .principal]⟩,
   ⟨exact 2 (ident 2),[typeKey .feature]⟩,
   ⟨exact 1 (ident 3),[typeKey .principal]⟩]

def roles : List RoleDecl :=
  [declareRole 2 0 .principal,declareRole 2 1 .feature,declareRole 2 2 .principal]

def rel : RelationRow := relationOf (encode occurrence)
def bs : List Binding :=
  [⟨exact 8 (ident 300),exact 7 (ident 100),roleKey 2 0,exact 1 (ident 1),none⟩,
   ⟨exact 8 (ident 301),exact 7 (ident 100),roleKey 2 1,exact 2 (ident 2),none⟩,
   ⟨exact 8 (ident 302),exact 7 (ident 100),roleKey 2 2,exact 1 (ident 3),none⟩]

theorem rolesMatch : declaredRoles (encode occurrence).predicate = roles := rfl
theorem bindingsMatch : bindingsOf (encode occurrence) = bs := rfl

theorem witnessQualified : qualified rel subjects roles roles bs bs := by
  simp [qualified,rel,subjects,roles,bs,belongs,roleOK,roleRows,participantConforms,
    occurrence,encode,relationOf,declareRole,roleKey,relationKey,typeKey,contractKey,
    declaration,exact,domainCode,ident,occMeta,UIF.OrganisationalRelations.pack]

theorem witnessRoundTrip :
    recover occurrence.metadata (encode occurrence).predicate bs = some occurrence := by
  apply qualifiedRoundTrip occurrence subjects roles bs
  rw [rolesMatch,bindingsMatch]
  exact witnessQualified

theorem witnessOmissionRejected :
    ¬ qualified rel subjects roles roles bs bs.tail := by
  apply UIF.E67RelationPopulation.omittedBindingBlocks _ _ _ _ _ _ (bs.head (by decide))
  · simp [bs]
  · simp [bs,exact,ident]

#print axioms rolesMatch
#print axioms bindingsMatch
#print axioms witnessQualified
#print axioms witnessRoundTrip
#print axioms witnessOmissionRejected
end UIF.OrganisationalBridgeWitness
