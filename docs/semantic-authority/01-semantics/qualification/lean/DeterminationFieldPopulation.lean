import DeterminationSelection

/- E67 candidate, scoped C24/C44/C50 field-population interpretation.
   The input rows must come from the independently established journal.
   Authority qualification is explicitly an outstanding external premise.
   This does not establish catalogue decoding or complete E67. -/
namespace UIF.DeterminationFieldPopulation
open UIF.DeterminationSelection

structure FieldRow where
  source : Record
  supersedes : List Nat
  boundary : Option Int

structure RawEdge where
  source : Record
  target : Nat
  boundary : Option Int
  deriving DecidableEq

-- Select by visible source, not target validity: malformed targets and
-- missing boundaries remain in the population and cannot vanish.
def derived (f : Frame) (rows : List FieldRow) (e : RawEdge) : Prop :=
  ∃ row, row ∈ rows ∧ relevant f row.source ∧
    e.source = row.source ∧ e.target ∈ row.supersedes ∧
    e.boundary = row.boundary

def validEdge (f : Frame) (journal : List Record)
    (qualified : Record → Nat → Int → Prop) (e : RawEdge) : Prop :=
  ∃ old b, old ∈ journal ∧ relevant f old ∧
    old.identity = e.target ∧ e.boundary = some b ∧
    linkOK (fun _ => qualified e.source e.target b)
      ⟨e.source.identity,e.target,b⟩ e.source old

def complete (f : Frame) (rows : List FieldRow) (journal : List Record)
    (qualified : Record → Nat → Int → Prop) (submitted : List RawEdge) : Prop :=
  submitted.Nodup ∧
  (∀ e, derived f rows e ↔ e ∈ submitted) ∧
  (∀ e, derived f rows e → validEdge f journal qualified e)

def suppressed (f : Frame) (rows : List FieldRow) (journal : List Record)
    (qualified : Record → Nat → Int → Prop) (r : Record) : Prop :=
  ∃ e b, derived f rows e ∧ validEdge f journal qualified e ∧
    e.target = r.identity ∧ e.boundary = some b ∧ b ≤ f.validAt

def effective (f : Frame) (rows : List FieldRow) (journal : List Record)
    (qualified : Record → Nat → Int → Prop) (r : Record) : Prop :=
  r ∈ journal ∧ current f r ∧ ¬ suppressed f rows journal qualified r

theorem sourceRelevant (f : Frame) (rows : List FieldRow) (e : RawEdge)
    (h : derived f rows e) : relevant f e.source := by
  obtain ⟨row,_,hr,he,_,_⟩ := h
  exact he.symm ▸ hr

theorem declarationIncluded (f : Frame) (rows : List FieldRow)
    (row : FieldRow) (target : Nat) (hr : row ∈ rows)
    (hv : relevant f row.source) (ht : target ∈ row.supersedes) :
    derived f rows ⟨row.source,target,row.boundary⟩ :=
  ⟨row,hr,hv,rfl,ht,rfl⟩

theorem omissionBlocks (f : Frame) (rows : List FieldRow) (journal : List Record)
    (q : Record → Nat → Int → Prop) (submitted : List RawEdge) (e : RawEdge)
    (hd : derived f rows e) (hm : e ∉ submitted) :
    ¬ complete f rows journal q submitted :=
  fun h => hm ((h.2.1 e).mp hd)

theorem extraBlocks (f : Frame) (rows : List FieldRow) (journal : List Record)
    (q : Record → Nat → Int → Prop) (submitted : List RawEdge) (e : RawEdge)
    (hs : e ∈ submitted) (hn : ¬ derived f rows e) :
    ¬ complete f rows journal q submitted :=
  fun h => hn ((h.2.1 e).mpr hs)

theorem missingBoundaryBlocks (f : Frame) (rows : List FieldRow)
    (journal : List Record) (q : Record → Nat → Int → Prop)
    (submitted : List RawEdge) (e : RawEdge)
    (hd : derived f rows e) (hn : e.boundary = none) :
    ¬ complete f rows journal q submitted := by
  intro h
  obtain ⟨old,b,_,_,_,hb,_⟩ := h.2.2 e hd
  rw [hn] at hb
  contradiction

theorem invalidEdgeBlocks (f : Frame) (rows : List FieldRow) (journal : List Record)
    (q : Record → Nat → Int → Prop) (submitted : List RawEdge) (e : RawEdge)
    (hd : derived f rows e) (hv : ¬ validEdge f journal q e) :
    ¬ complete f rows journal q submitted :=
  fun h => hv (h.2.2 e hd)

theorem suppressionPersistsAfterExpiry (f : Frame) (rows : List FieldRow)
    (journal : List Record) (q : Record → Nat → Int → Prop)
    (e : RawEdge) (b : Int) (r : Record)
    (hd : derived f rows e) (hv : validEdge f journal q e)
    (ht : e.target = r.identity) (hb : e.boundary = some b)
    (he : b ≤ f.validAt) (_expired : e.source.finish ≤ f.validAt) :
    ¬ effective f rows journal q r :=
  fun h => h.2.2 ⟨e,b,hd,hv,ht,hb,he⟩

#print axioms sourceRelevant
#print axioms declarationIncluded
#print axioms omissionBlocks
#print axioms extraBlocks
#print axioms missingBoundaryBlocks
#print axioms invalidEdgeBlocks
#print axioms suppressionPersistsAfterExpiry
end UIF.DeterminationFieldPopulation
