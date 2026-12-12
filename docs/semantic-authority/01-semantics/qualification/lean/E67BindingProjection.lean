import E67NamedLowering

/- Scoped C31 binding-to-environment correspondence. The projection
   consumes exact scalar bindings; it does not authenticate catalogue
   identities or establish arbitrary domain predicates. -/
namespace UIF.E67BindingProjection
open UIF.E67TypedScalar
open UIF.E67NamedParameters
open UIF.E67NamedLowering

def pickBool : Payload → Option (Value Bool)
  | .boolean b => some b
  | .integer _ => none

def pickInt : Payload → Option (Value Int)
  | .boolean _ => none
  | .integer i => some i

def project {α : Type} (pick : Payload → Option (Value α)) :
    List Binding → Entries α
  | [] => []
  | b :: rest =>
    match pick b.payload with
    | none => project pick rest
    | some v => (b.name,v) :: project pick rest

theorem memberProjects {α : Type} (pick : Payload → Option (Value α))
    (bs : List Binding) (b : Binding) (v : Value α)
    (hm : b ∈ bs) (hp : pick b.payload = some v) :
    (b.name,v) ∈ project pick bs := by
  induction bs with
  | nil => simp at hm
  | cons a rest ih =>
    rcases List.mem_cons.mp hm with he | ht
    · subst a
      simp [project,hp]
    · have h := ih ht
      cases ha : pick a.payload <;> simp [project,ha,h]

theorem projectionOrigin {α : Type} (pick : Payload → Option (Value α))
    (bs : List Binding) (n : Nat) (v : Value α)
    (hm : (n,v) ∈ project pick bs) :
    ∃ b, b ∈ bs ∧ b.name = n ∧ pick b.payload = some v := by
  induction bs with
  | nil => simp [project] at hm
  | cons a rest ih =>
    cases ha : pick a.payload with
    | none =>
      have ht : (n,v) ∈ project pick rest := by simpa [project,ha] using hm
      obtain ⟨b,hb,hn,hp⟩ := ih ht
      exact ⟨b,List.mem_cons.mpr (Or.inr hb),hn,hp⟩
    | some w =>
      have hx : (n,v) ∈ (a.name,w) :: project pick rest := by
        simpa [project,ha] using hm
      rcases List.mem_cons.mp hx with he | ht
      · have hn : a.name = n := congrArg Prod.fst he.symm
        have hv : w = v := congrArg Prod.snd he.symm
        exact ⟨a,List.mem_cons.mpr (Or.inl rfl),hn,ha.trans (congrArg some hv)⟩
      · obtain ⟨b,hb,hn,hp⟩ := ih ht
        exact ⟨b,List.mem_cons.mpr (Or.inr hb),hn,hp⟩

theorem projectionUnique {α : Type} (pick : Payload → Option (Value α))
    (bs : List Binding) (hu : (bs.map Binding.name).Nodup) :
    ((project pick bs).map Prod.fst).Nodup := by
  induction bs with
  | nil => simp [project]
  | cons a rest ih =>
    have hn : a.name ∉ rest.map Binding.name := (List.nodup_cons.mp hu).1
    have ht : (rest.map Binding.name).Nodup := (List.nodup_cons.mp hu).2
    cases ha : pick a.payload with
    | none => simpa [project,ha] using ih ht
    | some w =>
      simp only [project,ha,List.map_cons,List.nodup_cons]
      refine ⟨?_,ih ht⟩
      intro hm
      obtain ⟨p,hp,he⟩ := List.mem_map.mp hm
      rcases p with ⟨n,v⟩
      change n = a.name at he
      obtain ⟨b,hb,hbn,_⟩ := projectionOrigin pick rest n v hp
      exact hn (List.mem_map.mpr ⟨b,hb,hbn.trans he⟩)

def projectedFrame (bs : List Binding) : NamedFrame :=
  ⟨project pickBool bs,project pickInt bs⟩

theorem projectedLookup {α : Type} (pick : Payload → Option (Value α))
    (bs : List Binding) (hu : (bs.map Binding.name).Nodup)
    (b : Binding) (v : Value α) (hb : b ∈ bs) (hp : pick b.payload = some v) :
    namedLookup b.name (project pick bs) = v :=
  uniqueLookup _ (projectionUnique pick bs hu) _ _
    (memberProjects pick bs b v hb hp)

theorem declaredBoolResolves (decls : List Declaration) (bs : List Binding)
    (hc : complete decls bs) (d : Declaration) (hd : d ∈ decls)
    (hs : d.domain.sort = .boolean) :
    ∃ b v, b ∈ bs ∧ bindingMatches d b ∧ b.payload = .boolean v ∧
      namedLookup d.name (projectedFrame bs).bools = v := by
  obtain ⟨b,hb,hm⟩ := hc.2.2.1 d hd
  cases hp : b.payload with
  | boolean v =>
    refine ⟨b,v,hb,hm,hp,?_⟩
    rw [← hm.1]
    exact projectedLookup pickBool bs hc.2.1 b v hb (by simp [pickBool,hp])
  | integer v =>
    have hsort := hm.2.2
    simp [hp,payloadSort,hs] at hsort

theorem declaredIntResolves (decls : List Declaration) (bs : List Binding)
    (hc : complete decls bs) (d : Declaration) (hd : d ∈ decls)
    (hs : d.domain.sort = .integer) :
    ∃ b v, b ∈ bs ∧ bindingMatches d b ∧ b.payload = .integer v ∧
      namedLookup d.name (projectedFrame bs).ints = v := by
  obtain ⟨b,hb,hm⟩ := hc.2.2.1 d hd
  cases hp : b.payload with
  | boolean v =>
    have hsort := hm.2.2
    simp [hp,payloadSort,hs] at hsort
  | integer v =>
    refine ⟨b,v,hb,hm,hp,?_⟩
    rw [← hm.1]
    exact projectedLookup pickInt bs hc.2.1 b v hb (by simp [pickInt,hp])

#print axioms memberProjects
#print axioms projectionOrigin
#print axioms projectionUnique
#print axioms projectedLookup
#print axioms declaredBoolResolves
#print axioms declaredIntResolves
end UIF.E67BindingProjection
