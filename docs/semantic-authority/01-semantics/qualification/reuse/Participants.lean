import E67RelationPopulation

/- C06/C20/C21. This is a proposed interpretation at a single fixed view.
   Exact is the existing abstract revision token. No token authentication,
   envelope decoder, acyclicity, authority or predicate evaluator is assumed
   proved. Assertions are an independently checked relation linking an exact
   principal to an exact Instance, not extra fields proposed on Principal.
   A missing positive witness prevents certification, not a negative fact. -/
namespace UIF.Participants
open UIF.E67ReferenceDenotation (Exact)
open UIF.E67RelationPopulation

inductive Payload where
  | instanceRow (declaredType : Exact)
  | principalRow (representationLabel : Nat)

structure Record where
  identity : Exact
  payload : Payload

structure Assertion where
  identity : Exact
  principal : Exact
  instanceId : Exact

structure View where
  parent : Exact → Exact → Prop
  concreteEntity : Exact → Prop
  meets : Exact → Exact → Prop
  certified : Assertion → Prop
  instanceType : Exact → Option Exact

inductive Path (edge : Exact → Exact → Prop) : Exact → Exact → Prop where
  | refl (t : Exact) : Path edge t t
  | step {a b c : Exact} : Path edge a b → edge b c → Path edge a c

variable {v : View} {a b c : Exact} {r : Record}

theorem pathTrans {e : Exact → Exact → Prop}
    (p : Path e a b) (q : Path e b c) : Path e a c := by
  induction q with
  | refl => exact p
  | step _ h ih => exact .step ih h

def Ground (s : View) (row : Record) (t : Exact) : Prop :=
  match row.payload with
  | .instanceRow declared => declared = t ∧ s.instanceType row.identity = some t
  | .principalRow _ => ∃ link, s.certified link ∧ link.principal = row.identity ∧
      s.instanceType link.instanceId = some t

def Inherited (s : View) (subject ty : Exact) : Prop :=
  ∀ u, Path s.parent ty u → s.meets subject u

def Member (s : View) (row : Record) (target : Exact) : Prop :=
  ∃ t, Ground s row t ∧ s.concreteEntity t ∧
    Inherited s row.identity t ∧ Path s.parent t target

theorem inheritedUp (p : Path v.parent a b) (h : Inherited v c a) : Inherited v c b :=
  fun u q => h u (pathTrans p q)

theorem memberUp (h : Member v r a) (p : Path v.parent a b) : Member v r b := by
  obtain ⟨t,g,k,i,q⟩ := h
  exact ⟨t,g,k,i,pathTrans q p⟩

theorem meetsAllParents (h : Member v r a) : Inherited v r.identity a := by
  obtain ⟨_,_,_,i,q⟩ := h
  exact inheritedUp q i

theorem directInstance (source : v.instanceType a = some b) (ok : v.concreteEntity b)
    (valid : Inherited v a b) (p : Path v.parent b c) :
    Member v ⟨a,.instanceRow b⟩ c :=
  ⟨b,⟨rfl,source⟩,ok,valid,p⟩

theorem assertedPrincipal (label : Nat) (link : Assertion) (auth : v.certified link)
    (source : v.instanceType link.instanceId = some b) (ok : v.concreteEntity b)
    (valid : Inherited v link.principal b) (p : Path v.parent b c) :
    Member v ⟨link.principal,.principalRow label⟩ c :=
  ⟨b,⟨link,auth,rfl,source⟩,ok,valid,p⟩

theorem principalNeedsLink {label : Nat} (h : Member v ⟨a,.principalRow label⟩ c) :
    ∃ link t, v.certified link ∧ link.principal = a ∧
      v.instanceType link.instanceId = some t ∧ Path v.parent t c := by
  obtain ⟨t,g,_,_,p⟩ := h
  obtain ⟨link,hc,hi,ht⟩ := g
  exact ⟨link,t,hc,hi,ht,p⟩

theorem labelIrrelevant (m n : Nat) :
    Member v ⟨a,.principalRow m⟩ c ↔ Member v ⟨a,.principalRow n⟩ c :=
  Iff.rfl

theorem wrongRevisionBlocks (label : Nat)
    (absent : ∀ link, v.certified link → link.principal ≠ a) :
    ¬ Member v ⟨a,.principalRow label⟩ c := by
  intro h
  obtain ⟨link,_,hc,hi,_,_⟩ := principalNeedsLink h
  exact absent link hc hi

theorem unmetAncestorBlocks (p : Path v.parent a b) (invalid : ¬ v.meets r.identity b) :
    ¬ Member v r a :=
  fun h => invalid (meetsAllParents h b p)

-- Finite projection onto independently supplied candidate type identifiers.
-- Classical predicate filtering defines denotation, not a decision procedure.
noncomputable def resolve (s : View) (types : List Exact) (row : Record) :
    ResolvedParticipant := by
  classical
  exact ⟨row.identity, types.filter (fun t => decide (Member s row t))⟩

theorem projectionExact (types : List Exact) :
    a ∈ (resolve v types r).types ↔ a ∈ types ∧ Member v r a := by
  classical
  simp [resolve]

theorem bridgeIff (types : List Exact) (rows : List Record) (binding : Binding)
    (role : RoleDecl) :
    participantConforms (rows.map (resolve v types)) binding role ↔
      ∃ row, row ∈ rows ∧ row.identity = binding.participant ∧
        role.participantType ∈ types ∧ Member v row role.participantType := by
  constructor
  · rintro ⟨p,hp,hi,ht⟩
    obtain ⟨row,hr,rfl⟩ := List.mem_map.mp hp
    exact ⟨row,hr,hi,(projectionExact types).mp ht⟩
  · rintro ⟨row,hr,hi,ht⟩
    exact ⟨resolve v types row,List.mem_map.mpr ⟨row,hr,rfl⟩,hi,
      (projectionExact types).mpr ht⟩

-- Role and reference constraints must be met by the SAME concrete type
-- assignment. Separate existential checks could choose incompatible links.
structure Contract where
  identity : Exact
  target : Exact

def Dual (s : View) (row : Record) (binding : Binding) (role : RoleDecl)
    (policy : Contract) : Prop :=
  row.identity = binding.participant ∧ binding.role = role.identity ∧
  role.referenceContract = policy.identity ∧
  ∃ t, Ground s row t ∧ s.concreteEntity t ∧ Inherited s row.identity t ∧
    Path s.parent t role.participantType ∧ Path s.parent t policy.target

theorem dualSound {binding : Binding} {role : RoleDecl} {policy : Contract}
    (h : Dual v r binding role policy) :
    Member v r role.participantType ∧ Member v r policy.target := by
  obtain ⟨_,_,_,t,g,k,i,p,q⟩ := h
  exact ⟨⟨t,g,k,i,p⟩,⟨t,g,k,i,q⟩⟩

theorem dualCompleteUnderUnique {binding : Binding} {role : RoleDecl} {policy : Contract}
    (hi : r.identity = binding.participant) (hr : binding.role = role.identity)
    (hc : role.referenceContract = policy.identity)
    (hu : ∀ x y, Ground v r x → Ground v r y → x = y)
    (l : Member v r role.participantType) (m : Member v r policy.target) :
    Dual v r binding role policy := by
  obtain ⟨x,g,k,i,p⟩ := l
  obtain ⟨y,f,_,_,q⟩ := m
  obtain rfl := hu x y g f
  exact ⟨hi,hr,hc,x,g,k,i,p,q⟩

theorem qualifiedImpliesMembership (types : List Exact) (rows : List Record)
    (rel : RelationRow) (er rs : List RoleDecl) (eb bs : List Binding)
    (h : qualified rel (rows.map (resolve v types)) er rs eb bs)
    (binding : Binding) (hb : binding ∈ bs) :
    ∃ role row, role ∈ rs ∧ role.identity = binding.role ∧ row ∈ rows ∧
      row.identity = binding.participant ∧ Member v row role.participantType := by
  obtain ⟨_,role,p,hr,hi,_,hp,hpi,hpt⟩ := qualifiedBinding _ _ _ _ _ _ h binding hb
  obtain ⟨row,hm,hid,_,hc⟩ := (bridgeIff (v := v) types rows binding role).mp
    ⟨p,hp,hpi,hpt⟩
  exact ⟨role,row,hr,hi,hm,hid,hc⟩

-- Synthetic revision tokens. Their integer labels have no catalogue status.
def ex (n : Nat) : Exact := ⟨⟨0,0,n⟩,0⟩
def linkA : Assertion := ⟨ex 10,ex 1,ex 2⟩
def linkB : Assertion := ⟨ex 11,ex 1,ex 3⟩
def principal : Record := ⟨ex 1,.principalRow 17⟩
def worker : Record := ⟨ex 2,.instanceRow (ex 4)⟩
def demoRole : RoleDecl := ⟨ex 20,ex 21,ex 6,1,some 1,false,true,ex 22⟩
def demoBinding : Binding := ⟨ex 23,ex 24,ex 20,ex 1,none⟩
def demoPolicy : Contract := ⟨ex 22,ex 5⟩
def demo : View where
  parent x y := (x = ex 4 ∧ y = ex 5) ∨ (x = ex 5 ∧ y = ex 6)
  concreteEntity x := x = ex 4
  meets subject _ := subject = ex 1 ∨ subject = ex 2
  certified link := link = linkA
  instanceType x := if x = ex 2 then some (ex 4) else none

theorem twoEdges : Path demo.parent (ex 4) (ex 6) :=
  .step (.step (.refl _) (Or.inl ⟨rfl,rfl⟩)) (Or.inr ⟨rfl,rfl⟩)

theorem nonemptyPair : Member demo worker (ex 6) ∧
    Dual demo principal demoBinding demoRole demoPolicy := by
  refine ⟨directInstance (a := ex 2) (b := ex 4) ?_ rfl
    (fun _ _ => Or.inr rfl) twoEdges, rfl,rfl,rfl,ex 4,
    ⟨linkA,rfl,rfl,?_⟩,rfl,(fun _ _ => Or.inl rfl),twoEdges,
    .step (.refl _) (Or.inl ⟨rfl,rfl⟩)⟩
  · rfl
  · rfl

theorem nonemptyBridge :
    participantConforms ([principal,worker].map (resolve demo [ex 4, ex 5, ex 6]))
      demoBinding demoRole := by
  apply (bridgeIff _ _ _ _).mpr
  exact ⟨principal, .head _,rfl, .tail _ (.tail _ (.head _)),
    (dualSound nonemptyPair.2).1⟩

def splitView : View where
  parent _ _ := False
  concreteEntity x := x = ex 5 ∨ x = ex 6
  meets subject _ := subject = ex 1
  certified link := link = linkA ∨ link = linkB
  instanceType x := if x = ex 2 then some (ex 6) else
    if x = ex 3 then some (ex 5) else none

theorem isolatedTypes (p : Path splitView.parent a b) : a = b := by
  cases p with
  | refl => rfl
  | step _ h => exact False.elim h

theorem splitAssignmentCounterexample :
    Member splitView principal demoRole.participantType ∧
    Member splitView principal demoPolicy.target ∧
    ¬ Dual splitView principal demoBinding demoRole demoPolicy := by
  refine ⟨⟨ex 6,⟨linkA,Or.inl rfl,rfl,rfl⟩,Or.inr rfl,
    (fun _ _ => rfl),.refl _⟩,⟨ex 5,⟨linkB,Or.inr rfl,rfl,rfl⟩,
    Or.inl rfl,(fun _ _ => rfl),.refl _⟩,?_⟩
  rintro ⟨_,_,_,_,_,_,_,p,q⟩
  have bad : ex 6 = ex 5 := (isolatedTypes p).symm.trans (isolatedTypes q)
  have neq : ex 6 ≠ ex 5 := by decide
  exact neq bad

#print axioms twoEdges
#print axioms nonemptyPair
#print axioms nonemptyBridge
#print axioms isolatedTypes
#print axioms splitAssignmentCounterexample
#print axioms pathTrans
#print axioms inheritedUp
#print axioms memberUp
#print axioms meetsAllParents
#print axioms directInstance
#print axioms assertedPrincipal
#print axioms principalNeedsLink
#print axioms labelIrrelevant
#print axioms wrongRevisionBlocks
#print axioms unmetAncestorBlocks
#print axioms projectionExact
#print axioms bridgeIff
#print axioms dualSound
#print axioms dualCompleteUnderUnique
#print axioms qualifiedImpliesMembership
end UIF.Participants
