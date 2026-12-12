import Std

/- Detached prospective fragment of RC4.2 at 21fd6de9. This is a new
   mathematical model; no actual journal, lease, authority or admission.
   C04/C05/C11/C15/C21/C34/C35/C43/C44 selected clauses only. -/
namespace UIF.GreenfieldCapacity

inductive Stop where
  | finite (endAt : Int)
  | forever
  deriving DecidableEq, Repr

structure Period where
  start : Int
  stop : Stop
  deriving DecidableEq, Repr

def Period.active (p : Period) (t : Int) : Prop :=
  p.start ≤ t ∧ match p.stop with
                | .finite e => t < e
                | .forever => True

instance (p : Period) (t : Int) : Decidable (p.active t) := by
  unfold Period.active
  cases p.stop <;> infer_instance

def Period.valid (p : Period) : Bool :=
  match p.stop with
  | .finite e => decide (p.start < e)
  | .forever => true

def Period.edges (p : Period) : List Int :=
  p.start :: match p.stop with
             | .finite e => [e]
             | .forever => []

structure Demand where
  period : Period
  amount : Nat
  deriving DecidableEq, Repr

def candidates (ds : List Demand) : List Int :=
  ds.flatMap (fun d => d.period.edges)

def load (t : Int) : List Demand → Nat
  | [] => 0
  | d :: ds => (if d.period.active t then d.amount else 0) + load t ds

theorem maximalBoundary (xs : List Int) (t : Int) :
    (∀ e, e ∈ xs → t < e) ∨
    ∃ b, b ∈ xs ∧ b ≤ t ∧ ∀ e, e ∈ xs → e ≤ t → e ≤ b := by
  induction xs with
  | nil => left; simp
  | cons a tail ih =>
    rcases ih with hlate | ⟨b,hb,hbt,hmax⟩
    · by_cases ha : a ≤ t
      · right
        refine ⟨a,by simp,ha,?_⟩
        intro e he het
        rcases List.mem_cons.mp he with hp | hm
        · subst e; exact Int.le_refl a
        · exact False.elim (Int.not_lt_of_ge het (hlate e hm))
      · left
        intro e he
        rcases List.mem_cons.mp he with hp | hm
        · subst e; omega
        · exact hlate e hm
    · by_cases ha : a ≤ b
      · right
        refine ⟨b,List.mem_cons_of_mem _ hb,hbt,?_⟩
        intro e he het
        rcases List.mem_cons.mp he with hp | hm
        · subst e; exact ha
        · exact hmax e hm het
      · by_cases hat : a ≤ t
        · right
          refine ⟨a,by simp,hat,?_⟩
          intro e he het
          rcases List.mem_cons.mp he with hp | hm
          · subst e; exact Int.le_refl a
          · have hx := hmax e hm het
            omega
        · right
          refine ⟨b,List.mem_cons_of_mem _ hb,hbt,?_⟩
          intro e he het
          rcases List.mem_cons.mp he with hp | hm
          · subst e; exact False.elim (hat het)
          · exact hmax e hm het

theorem edgeMember (ds : List Demand) (d : Demand) (hd : d ∈ ds)
    (e : Int) (he : e ∈ d.period.edges) : e ∈ candidates ds :=
  List.mem_flatMap.mpr ⟨d, hd, he⟩

theorem activeSameAtLastBoundary (ds : List Demand) (b t : Int) (hbt : b ≤ t)
    (hmax : ∀ e, e ∈ candidates ds → e ≤ t → e ≤ b)
    (d : Demand) (hd : d ∈ ds) : d.period.active b ↔ d.period.active t := by
  have hstart : d.period.start ∈ candidates ds :=
    edgeMember ds d hd _ (by unfold Period.edges; simp)
  unfold Period.active
  cases h : d.period.stop with
  | forever =>
    constructor
    · intro hb; exact ⟨Int.le_trans hb.1 hbt, trivial⟩
    · intro ht; exact ⟨hmax _ hstart ht.1,trivial⟩
  | finite e =>
    have hend : e ∈ candidates ds :=
      edgeMember ds d hd _ (by simp [Period.edges,h])
    constructor
    · intro hb
      refine ⟨Int.le_trans hb.1 hbt,?_⟩
      change t < e
      by_cases he : t < e
      · exact he
      · have he' : e ≤ t := by omega
        have hm := hmax _ hend he'
        have hu := hb.2
        change b < e at hu
        omega
    · intro ht
      exact ⟨hmax _ hstart ht.1,Int.lt_of_le_of_lt hbt ht.2⟩

theorem loadByActivity (ds : List Demand) (s t : Int)
    (h : ∀ d, d ∈ ds → (d.period.active s ↔ d.period.active t)) : load s ds = load t ds := by
  induction ds with
  | nil => rfl
  | cons d tail ih =>
    have hhead := h d (by simp)
    have htail := ih (fun e he => h e (List.mem_cons_of_mem _ he))
    by_cases hs : d.period.active s
    · simp [load, hs, hhead.mp hs, htail]
    · have ht : ¬ d.period.active t := fun ht => hs (hhead.mpr ht)
      simp [load, hs, ht, htail]

theorem loadBeforeFirstBoundary (ds : List Demand) (t : Int)
    (h : ∀ e, e ∈ candidates ds → t < e) : load t ds = 0 := by
  induction ds with
  | nil => rfl
  | cons d tail ih =>
    have hs : t < d.period.start :=
      h _ (edgeMember (d::tail) d (by simp) _ (by unfold Period.edges; simp))
    have ha : ¬ d.period.active t := fun ha => Int.not_lt_of_ge ha.1 hs
    have ht := ih (fun e he => by
      obtain ⟨d',hd',he'⟩ := List.mem_flatMap.mp he
      exact h e (edgeMember _ _ (List.mem_cons_of_mem d hd') _ he'))
    simp [load, ha, ht]

-- Exact capacity test for arbitrarily many finite or explicitly unbounded
-- leases with constant canonical amounts/capacity at the selected view,
-- measured in a common additive positive quantum.
theorem allSegmentsIff (ds : List Demand) (cap : Nat) :
    (∀ t, load t ds ≤ cap) ↔ ∀ b, b ∈ candidates ds → load b ds ≤ cap := by
  constructor
  · intro h b _; exact h b
  · intro h t
    rcases maximalBoundary (candidates ds) t with hlate | ⟨b,hb,hbt,hmax⟩
    · exact loadBeforeFirstBoundary ds t hlate ▸ Nat.zero_le cap
    · rw [← loadByActivity ds b t (activeSameAtLastBoundary ds b t hbt hmax)]
      exact h b hb

#print axioms maximalBoundary
#print axioms edgeMember
#print axioms activeSameAtLastBoundary
#print axioms loadByActivity
#print axioms loadBeforeFirstBoundary
#print axioms allSegmentsIff

end UIF.GreenfieldCapacity
