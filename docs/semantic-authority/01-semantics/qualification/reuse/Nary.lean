import Std

/- General C06 relation profile. At each tuple key, columns are indexed by
   typed roles/positions. Different occurrences require different indices.
   No assumption equates an omitted field with a null payload. -/
namespace UIF.Nary
variable {K I : Type} {V : I → Type}

def project (r : K → ((i : I) → V i) → Prop) (k : K) (i : I) (v : V i) :=
  ∃ f, r k f ∧ f i = v

def join (p : K → (i : I) → V i → Prop) (k : K) (f : (i : I) → V i) :=
  ∀ i, p k i (f i)

def keyed (r : K → ((i : I) → V i) → Prop) :=
  ∀ k f g, r k f → r k g → f = g

theorem roleRoundTrip [Nonempty I] (r : K → ((i : I) → V i) → Prop)
    (fd : keyed r) : join (project r) = r := by
  funext k f
  apply propext
  constructor
  · intro h
    obtain ⟨j⟩ := ‹Nonempty I›
    obtain ⟨g,hg,_⟩ := h j
    have eq : g = f := by
      funext i
      obtain ⟨v,hv,he⟩ := h i
      exact (congrFun (fd k g v hg hv) i).trans he
    exact eq ▸ hg
  · intro h i
    exact ⟨f,h,rfl⟩

def functional (p : K → (i : I) → V i → Prop) :=
  ∀ k i x y, p k i x → p k i y → x = y

def sameDomain (p : K → (i : I) → V i → Prop) :=
  ∀ k i v, p k i v → ∀ j, ∃ w, p k j w

theorem rebuiltKeyed (p : K → (i : I) → V i → Prop) (fd : functional p) :
    keyed (join p) := by
  intro k f g hf hg
  funext i
  exact fd k i (f i) (g i) (hf i) (hg i)

theorem projectionFunctional (r : K → ((i : I) → V i) → Prop) (fd : keyed r) :
    functional (project r) := by
  rintro k i x y ⟨f,hf,hx⟩ ⟨g,hg,hy⟩
  exact hx.symm.trans ((congrFun (fd k f g hf hg) i).trans hy)

theorem roleColumns (p : K → (i : I) → V i → Prop) (fd : functional p) :
    project (join p) = p ↔ sameDomain p := by
  constructor
  · intro he k i x hx j
    rw [← he] at hx
    obtain ⟨f,hf,_⟩ := hx
    exact ⟨f j,hf j⟩
  · intro cov
    funext k i x
    apply propext
    constructor
    · rintro ⟨f,hf,rfl⟩
      exact hf i
    · intro hx
      obtain ⟨f,hf⟩ := Classical.axiomOfChoice (cov k i x hx)
      exact ⟨f,hf,fd k i (f i) x (hf i) hx⟩

#print axioms roleRoundTrip
#print axioms rebuiltKeyed
#print axioms projectionFunctional
#print axioms roleColumns
end UIF.Nary
