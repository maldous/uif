import E67ReferenceDenotation

/- C05/C06/C21/C28 scoped relation-population interpretation.
   Identity tokens are abstract exact revision references from the existing
   reference theory. Independent relation/role declarations, binding
   populations and resolved participant type membership are premises.
   No claim of complete catalogue decoding or independent source authenticity.
   Positions below are within a role, never global tuple slots. -/
namespace UIF.E67RelationPopulation
open UIF.E67ReferenceDenotation (Exact)

structure RoleDecl where
  identity : Exact
  owner : Exact
  participantType : Exact
  minimum : Nat
  maximum : Option Nat
  ordered : Bool
  distinct : Bool
  referenceContract : Exact
  deriving DecidableEq

structure Binding where
  identity : Exact
  owner : Exact
  role : Exact
  participant : Exact
  position : Option Nat
  deriving DecidableEq

structure RelationRow where
  identity : Exact
  relationType : Exact
  deriving DecidableEq

structure ResolvedParticipant where
  identity : Exact
  types : List Exact
  deriving DecidableEq

def roleRows (r : RoleDecl) (bs : List Binding) : List Binding :=
  bs.filter (fun b => decide (b.role = r.identity))

def participantConforms (ps : List ResolvedParticipant) (b : Binding) (r : RoleDecl) : Prop :=
  ∃ p, p ∈ ps ∧ p.identity = b.participant ∧ r.participantType ∈ p.types

def belongs (rel : RelationRow) (ps : List ResolvedParticipant)
    (roles : List RoleDecl) (b : Binding) : Prop :=
  b.owner = rel.identity ∧ ∃ r, r ∈ roles ∧ r.identity = b.role ∧
    r.owner = rel.relationType ∧ participantConforms ps b r

def roleOK (r : RoleDecl) (bs : List Binding) : Prop :=
  let xs := roleRows r bs
  r.minimum ≤ xs.length ∧
  (∀ n, r.maximum = some n → xs.length ≤ n) ∧
  (if r.ordered then (∀ b, b ∈ xs → b.position ≠ none) ∧
      (xs.map Binding.position).Nodup
   else ∀ b, b ∈ xs → b.position = none) ∧
  (r.distinct = true → (xs.map (fun b => b.participant.subject)).Nodup)

-- Independent exact populations retain occurrence multiplicity.
-- Semantic duplicate relation predicates, reference contract resolution,
-- concrete relation-kind type conformance and full inherited type
-- interpretation are separate normative obligations.
def qualified (rel : RelationRow) (ps : List ResolvedParticipant)
    (expectedRoles roles : List RoleDecl) (expectedBindings bs : List Binding) : Prop :=
  roles.Perm expectedRoles ∧ bs.Perm expectedBindings ∧
  (roles.map RoleDecl.identity).Nodup ∧ (bs.map Binding.identity).Nodup ∧
  (ps.map ResolvedParticipant.identity).Nodup ∧
  2 ≤ roles.length ∧ 2 ≤ bs.length ∧
  (∀ r, r ∈ roles → r.owner = rel.relationType) ∧
  (∀ b, b ∈ bs → belongs rel ps roles b) ∧
  (∀ r, r ∈ roles → roleOK r bs)

theorem roleRowsExact (r : RoleDecl) (bs : List Binding) (b : Binding) :
    b ∈ roleRows r bs ↔ b ∈ bs ∧ b.role = r.identity := by
  simp [roleRows]

theorem omittedBindingBlocks (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) (b : Binding)
    (he : b ∈ eb) (hn : b ∉ bs) : ¬ qualified rel ps er rs eb bs :=
  fun h => hn (h.2.1.mem_iff.mpr he)

theorem omittedRoleBlocks (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) (r : RoleDecl)
    (he : r ∈ er) (hn : r ∉ rs) : ¬ qualified rel ps er rs eb bs :=
  fun h => hn (h.1.mem_iff.mpr he)

theorem qualifiedBinding (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding)
    (h : qualified rel ps er rs eb bs) (b : Binding) (hb : b ∈ bs) :
    b.owner = rel.identity ∧ ∃ r p, r ∈ rs ∧ r.identity = b.role ∧
      r.owner = rel.relationType ∧ p ∈ ps ∧ p.identity = b.participant ∧
      r.participantType ∈ p.types := by
  obtain ⟨ho,r,hr,hi,ht,p,hp,hpi,hpt⟩ := h.2.2.2.2.2.2.2.2.1 b hb
  exact ⟨ho,r,p,hr,hi,ht,hp,hpi,hpt⟩

theorem wrongOwnerBlocks (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) (b : Binding) (hb : b ∈ bs)
    (hn : b.owner ≠ rel.identity) : ¬ qualified rel ps er rs eb bs :=
  fun h => hn (qualifiedBinding rel ps er rs eb bs h b hb).1

theorem wrongRoleBlocks (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) (b : Binding) (hb : b ∈ bs)
    (hn : ∀ r, r ∈ rs → r.identity ≠ b.role) : ¬ qualified rel ps er rs eb bs := by
  intro h
  obtain ⟨_,r,_,hr,hi,_,_,_,_⟩ := qualifiedBinding rel ps er rs eb bs h b hb
  exact hn r hr hi

theorem noConformingParticipantBlocks (rel : RelationRow) (ps : List ResolvedParticipant)
    (er rs : List RoleDecl) (eb bs : List Binding) (b : Binding) (hb : b ∈ bs)
    (hn : ∀ r, r ∈ rs → r.identity = b.role → ¬ participantConforms ps b r) :
    ¬ qualified rel ps er rs eb bs := by
  intro h
  obtain ⟨_,r,p,hr,hi,_,hp,hpi,hpt⟩ := qualifiedBinding rel ps er rs eb bs h b hb
  exact hn r hr hi ⟨p,hp,hpi,hpt⟩

theorem singletonRoleExact (r : RoleDecl) (bs : List Binding)
    (h : roleOK r bs) (hmin : r.minimum = 1) (hmax : r.maximum = some 1) :
    ∃ b, roleRows r bs = [b] := by
  have lo := h.1
  have hi := h.2.1 1 hmax
  rw [hmin] at lo
  have len : (roleRows r bs).length = 1 := by omega
  cases he : roleRows r bs with
  | nil => simp [he] at len
  | cons a as =>
    cases as with
    | nil => exact ⟨a,rfl⟩
    | cons b bs => simp [he] at len

theorem unorderedNoPosition (r : RoleDecl) (bs : List Binding)
    (h : roleOK r bs) (ho : r.ordered = false) (b : Binding)
    (hb : b ∈ roleRows r bs) : b.position = none := by
  have hp := h.2.2.1
  simp only [ho,Bool.false_eq_true,ite_false] at hp
  exact hp b hb

theorem orderedUniquePositions (r : RoleDecl) (bs : List Binding)
    (h : roleOK r bs) (ho : r.ordered = true) :
    (∀ b, b ∈ roleRows r bs → b.position ≠ none) ∧
      ((roleRows r bs).map Binding.position).Nodup := by
  have hp := h.2.2.1
  simpa [ho] using hp

theorem distinctSubjectIdentity (r : RoleDecl) (bs : List Binding)
    (h : roleOK r bs) (hd : r.distinct = true) :
    ((roleRows r bs).map (fun b => b.participant.subject)).Nodup :=
  h.2.2.2 hd

theorem roleRowsPermutation (r : RoleDecl) (xs ys : List Binding)
    (h : xs.Perm ys) : (roleRows r xs).Perm (roleRows r ys) :=
  by
    unfold roleRows
    exact h.filter (fun (b : Binding) => decide (b.role = r.identity))

theorem roleQualificationPermutation (r : RoleDecl) (xs ys : List Binding)
    (h : xs.Perm ys) : roleOK r xs ↔ roleOK r ys := by
  have hp := roleRowsPermutation r xs ys h
  have hl := hp.length_eq
  have hm : ∀ b, b ∈ roleRows r xs ↔ b ∈ roleRows r ys := fun _ => hp.mem_iff
  have hpos := (hp.map Binding.position).nodup_iff
  have hsub := (hp.map (fun b => b.participant.subject)).nodup_iff
  unfold roleOK
  constructor
  · intro hx
    refine ⟨by simpa [← hl] using hx.1,?_,?_,?_⟩
    · intro n hn
      simpa [← hl] using hx.2.1 n hn
    · cases ho : r.ordered
      · have hh : ∀ b, b ∈ roleRows r xs → b.position = none := by simpa [ho] using hx.2.2.1
        simp
        exact fun b hb => hh b ((hm b).mpr hb)
      · have hh : (∀ b, b ∈ roleRows r xs → b.position ≠ none) ∧
          ((roleRows r xs).map Binding.position).Nodup := by simpa [ho] using hx.2.2.1
        simp only [ite_true]
        exact ⟨fun b hb => hh.1 b ((hm b).mpr hb),hpos.mp hh.2⟩
    · intro hd
      exact hsub.mp (hx.2.2.2 hd)
  · intro hy
    refine ⟨by simpa [hl] using hy.1,?_,?_,?_⟩
    · intro n hn
      simpa [hl] using hy.2.1 n hn
    · cases ho : r.ordered
      · have hh : ∀ b, b ∈ roleRows r ys → b.position = none := by simpa [ho] using hy.2.2.1
        simp
        exact fun b hb => hh b ((hm b).mp hb)
      · have hh : (∀ b, b ∈ roleRows r ys → b.position ≠ none) ∧
          ((roleRows r ys).map Binding.position).Nodup := by simpa [ho] using hy.2.2.1
        simp only [ite_true]
        exact ⟨fun b hb => hh.1 b ((hm b).mp hb),hpos.mpr hh.2⟩
    · intro hd
      exact hsub.mpr (hy.2.2.2 hd)

#print axioms roleRowsExact
#print axioms omittedBindingBlocks
#print axioms omittedRoleBlocks
#print axioms qualifiedBinding
#print axioms wrongOwnerBlocks
#print axioms wrongRoleBlocks
#print axioms noConformingParticipantBlocks
#print axioms singletonRoleExact
#print axioms unorderedNoPosition
#print axioms orderedUniquePositions
#print axioms distinctSubjectIdentity
#print axioms roleRowsPermutation
#print axioms roleQualificationPermutation
end UIF.E67RelationPopulation
