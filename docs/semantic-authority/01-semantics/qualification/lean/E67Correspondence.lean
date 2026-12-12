import DeterminationFieldPopulation

/- Scoped E67 finite representation theorem. Arbitrary Fin cardinalities,
   with explicit exact enumeration of independent raw fields, journal and
   submitted edges. This is not a proof of authenticity, catalogue decoding,
   authority qualification, or correctness of an external SMT serializer. -/
namespace UIF.E67Correspondence
open UIF.DeterminationSelection
open UIF.DeterminationFieldPopulation (FieldRow RawEdge fieldRowsOK)

def declared (rows : List FieldRow) (e : RawEdge) : Prop :=
  ∃ row, row ∈ rows ∧ e.source = row.source ∧
    e.target ∈ row.supersedes ∧ e.boundary = row.boundary

def indexedDerived {a : Nat} (f : Frame) (raw : Fin a → RawEdge) (e : RawEdge) : Prop :=
  ∃ i, raw i = e ∧ relevant f (raw i).source

def indexedValid {n : Nat} (f : Frame) (rec : Fin n → Record)
    (q : Record → Nat → Int → Prop) (e : RawEdge) : Prop :=
  ∃ i b, relevant f (rec i) ∧ (rec i).identity = e.target ∧
    e.boundary = some b ∧ q e.source e.target b ∧
    e.source.identity ≠ (rec i).identity ∧ e.source.key = (rec i).key ∧
    (rec i).assessedAt < e.source.assessedAt ∧ e.source.assessedAt ≤ b

def indexedSuppressed {a n : Nat} (f : Frame) (raw : Fin a → RawEdge)
    (rec : Fin n → Record) (q : Record → Nat → Int → Prop) (r : Record) : Prop :=
  ∃ i b, relevant f (raw i).source ∧ indexedValid f rec q (raw i) ∧
    (raw i).target = r.identity ∧ (raw i).boundary = some b ∧ b ≤ f.validAt

def indexedEffective {a n : Nat} (f : Frame) (raw : Fin a → RawEdge)
    (rec : Fin n → Record) (q : Record → Nat → Int → Prop) (r : Record) : Prop :=
  (∃ i, rec i = r) ∧ current f r ∧ ¬ indexedSuppressed f raw rec q r

def indexedComplete {a n s : Nat} (f : Frame) (rows : List FieldRow)
    (journal : List Record) (submitted : List RawEdge)
    (raw : Fin a → RawEdge) (rec : Fin n → Record) (sub : Fin s → RawEdge)
    (q : Record → Nat → Int → Prop) : Prop :=
  submitted.Nodup ∧ fieldRowsOK rows journal ∧
  (∀ i, relevant f (raw i).source →
    (∃ k, sub k = raw i) ∧ indexedValid f rec q (raw i)) ∧
  (∀ k, indexedDerived f raw (sub k))

theorem derivedIff {a : Nat} (f : Frame) (rows : List FieldRow)
    (raw : Fin a → RawEdge)
    (ha : ∀ e, declared rows e ↔ ∃ i, raw i = e) (e : RawEdge) :
    UIF.DeterminationFieldPopulation.derived f rows e ↔ indexedDerived f raw e := by
  constructor
  · intro h
    obtain ⟨row,hm,hv,hs,ht,hb⟩ := h
    obtain ⟨i,hi⟩ := (ha e).mp ⟨row,hm,hs,ht,hb⟩
    have he : relevant f e.source := hs.symm ▸ hv
    exact ⟨i,hi,hi.symm ▸ he⟩
  · intro h
    obtain ⟨i,hi,hv⟩ := h
    obtain ⟨row,hm,hs,ht,hb⟩ := (ha e).mpr ⟨i,hi⟩
    have he : relevant f e.source := hi ▸ hv
    exact ⟨row,hm,hs ▸ he,hs,ht,hb⟩

theorem validIff {n : Nat} (f : Frame) (journal : List Record)
    (rec : Fin n → Record) (hj : ∀ r, r ∈ journal ↔ ∃ i, rec i = r)
    (q : Record → Nat → Int → Prop) (e : RawEdge) :
    UIF.DeterminationFieldPopulation.validEdge f journal q e ↔ indexedValid f rec q e := by
  constructor
  · intro h
    obtain ⟨old,b,hm,hr,ht,hb,hlink⟩ := h
    obtain ⟨i,hi⟩ := (hj old).mp hm
    obtain ⟨hq,_,_,hne,hkey,hl,hu⟩ := hlink
    subst old
    exact ⟨i,b,hr,ht,hb,hq,hne,hkey,hl,hu⟩
  · intro h
    obtain ⟨i,b,hr,ht,hb,hq,hne,hkey,hl,hu⟩ := h
    exact ⟨rec i,b,(hj (rec i)).mpr ⟨i,rfl⟩,hr,ht,hb,
      hq,rfl,ht.symm,hne,hkey,hl,hu⟩

theorem suppressedIff {a n : Nat} (f : Frame) (rows : List FieldRow)
    (journal : List Record) (raw : Fin a → RawEdge) (rec : Fin n → Record)
    (ha : ∀ e, declared rows e ↔ ∃ i, raw i = e)
    (hj : ∀ r, r ∈ journal ↔ ∃ i, rec i = r)
    (q : Record → Nat → Int → Prop) (r : Record) :
    UIF.DeterminationFieldPopulation.suppressed f rows journal q r ↔
      indexedSuppressed f raw rec q r := by
  constructor
  · intro h
    obtain ⟨e,b,hd,hv,ht,hb,he⟩ := h
    obtain ⟨i,hi,hr⟩ := (derivedIff f rows raw ha e).mp hd
    subst e
    exact ⟨i,b,hr,(validIff f journal rec hj q (raw i)).mp hv,ht,hb,he⟩
  · intro h
    obtain ⟨i,b,hr,hv,ht,hb,he⟩ := h
    exact ⟨raw i,b,(derivedIff f rows raw ha (raw i)).mpr ⟨i,rfl,hr⟩,
      (validIff f journal rec hj q (raw i)).mpr hv,ht,hb,he⟩

theorem effectiveIff {a n : Nat} (f : Frame) (rows : List FieldRow)
    (journal : List Record) (raw : Fin a → RawEdge) (rec : Fin n → Record)
    (ha : ∀ e, declared rows e ↔ ∃ i, raw i = e)
    (hj : ∀ r, r ∈ journal ↔ ∃ i, rec i = r)
    (q : Record → Nat → Int → Prop) (r : Record) :
    UIF.DeterminationFieldPopulation.effective f rows journal q r ↔
      indexedEffective f raw rec q r := by
  have hs := suppressedIff f rows journal raw rec ha hj q r
  constructor
  · intro h
    exact ⟨(hj r).mp h.1,h.2.1,fun hbad => h.2.2 (hs.mpr hbad)⟩
  · intro h
    exact ⟨(hj r).mpr h.1,h.2.1,fun hbad => h.2.2 (hs.mp hbad)⟩

theorem completeIff {a n s : Nat} (f : Frame) (rows : List FieldRow)
    (journal : List Record) (submitted : List RawEdge)
    (raw : Fin a → RawEdge) (rec : Fin n → Record) (sub : Fin s → RawEdge)
    (ha : ∀ e, declared rows e ↔ ∃ i, raw i = e)
    (hj : ∀ r, r ∈ journal ↔ ∃ i, rec i = r)
    (hs : ∀ e, e ∈ submitted ↔ ∃ k, sub k = e)
    (q : Record → Nat → Int → Prop) :
    UIF.DeterminationFieldPopulation.complete f rows journal q submitted ↔
      indexedComplete f rows journal submitted raw rec sub q := by
  constructor
  · intro h
    refine ⟨h.1,h.2.2.2,?_,?_⟩
    · intro i hr
      have hd := (derivedIff f rows raw ha (raw i)).mpr ⟨i,rfl,hr⟩
      exact ⟨(hs (raw i)).mp ((h.2.1 (raw i)).mp hd),
        (validIff f journal rec hj q (raw i)).mp (h.2.2.1 (raw i) hd)⟩
    · intro k
      exact (derivedIff f rows raw ha (sub k)).mp
        ((h.2.1 (sub k)).mpr ((hs (sub k)).mpr ⟨k,rfl⟩))
  · intro h
    refine ⟨h.1,?_,?_,h.2.1⟩
    · intro e
      constructor
      · intro hd
        obtain ⟨i,hi,hr⟩ := (derivedIff f rows raw ha e).mp hd
        subst e
        exact (hs (raw i)).mpr (h.2.2.1 i hr).1
      · intro hm
        obtain ⟨k,hk⟩ := (hs e).mp hm
        subst e
        exact (derivedIff f rows raw ha (sub k)).mpr (h.2.2.2 k)
    · intro e hd
      obtain ⟨i,hi,hr⟩ := (derivedIff f rows raw ha e).mp hd
      subst e
      exact (validIff f journal rec hj q (raw i)).mpr (h.2.2.1 i hr).2

#print axioms derivedIff
#print axioms validIff
#print axioms suppressedIff
#print axioms effectiveIff
#print axioms completeIff
end UIF.E67Correspondence
