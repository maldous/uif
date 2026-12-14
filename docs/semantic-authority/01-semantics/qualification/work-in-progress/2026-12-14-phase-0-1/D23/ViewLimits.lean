import Refinement
namespace UIF.ViewLimits
open Shared Channels Alternatives

-- Scope of the two existing restricted views. Count authority stays with i.
structure Limited (i : Interface) : Prop where
  model : i.model = Observer.demo
  filtered : filterOK i = true
  maker : makeOK i = false
  review : reviewOK i = false

theorem audiences : Limited reader ∧ Limited compliance :=
  ⟨⟨rfl,rfl,rfl,rfl⟩,⟨rfl,rfl,rfl,rfl⟩⟩

variable {i : Interface} {W : Type}
def word (x : Alternative i) := x.world.source.review.summary.outcome
def total (x : Alternative i) := x.world.complaints.length

theorem fullIff (h : Limited i) (rel : W → W → Prop) (src : W → Alternative i) :
    noGain rel (fun x => observe i (src x)) ↔
    (∀ x y, rel x y → word (src x) = word (src y)) ∧
    (countOK i = true → ∀ x y, rel x y → total (src x) = total (src y)) := by
  rw [noGainIff]
  simp only [fun a b => Audience.limits i a b h.model h.filtered,h.maker,h.review,
    Bool.false_eq_true,false_implies,true_and]
  exact ⟨fun eq => ⟨fun x y r => (eq x y r).1,fun ok x y r => (eq x y r).2 ok⟩,
    fun eq x y r => ⟨eq.1 x y r,fun ok => eq.2 ok x y r⟩⟩

-- Check the actual source on the externally given alternatives. An admission
-- packet must also cover the whole domain, with a live history.
def check (d : Domain) (packet : List History) (src : History → Alternative i) :=
  admission d packet (fun x => word (src x)) &&
    (!countOK i || Alternatives.compare d (fun x => total (src x)))

theorem checkIff (h : Limited i) (d : Domain) (packet : List History)
    (src : History → Alternative i) :
    check d packet src = true ↔
    (packet.Perm (histories d) ∧ packet ≠ []) ∧ noGain (same d) (fun x => observe i (src x)) := by
  simp only [check,admission,Bool.and_eq_true_iff,decide_eq_true_eq,Bool.or_eq_true,
    Bool.not_eq_true',Alternatives.exact,fullIff h,noGainIff,and_assoc]
  cases countOK i <;> simp

-- If public records characterize permitted equality, independence means
-- exactly that a rendering from those records alone reproduces the field.
theorem factors {P A : Type} [Inhabited A] (validInput : W → Prop)
    (pub : W → P) (field : W → A) :
    (∀ x y, (validInput x ∧ validInput y ∧ pub x = pub y) → field x = field y) ↔
      ∃ render : P → A, ∀ x, validInput x → field x = render (pub x) := by
  classical
  constructor
  · intro eq
    refine ⟨fun p => if e : ∃ y, validInput y ∧ p = pub y then field e.choose else default,?_⟩
    intro x hx
    have e : ∃ y, validInput y ∧ pub x = pub y := ⟨x,hx,rfl⟩
    rw [dif_pos e]
    exact eq _ _ ⟨hx,e.choose_spec⟩
  · rintro ⟨render,bound⟩ x y ⟨vx,vy,r⟩
    rw [bound x vx,bound y vy,r]

theorem publicIff {P : Type} (h : Limited i) (d : Domain) (pub : History → P)
    (pin : ∀ x y, valid d x → valid d y → (d.permitted x y = true ↔ pub x = pub y))
    (src : History → Alternative i) :
    noGain (same d) (fun x => observe i (src x)) ↔
      (∃ render : P → String, ∀ x, valid d x → word (src x) = render (pub x)) ∧
      (countOK i = true → ∃ count : P → Nat, ∀ x, valid d x → total (src x) = count (pub x)) := by
  have eq : same d = fun x y => valid d x ∧ valid d y ∧ pub x = pub y := by
    funext x y
    apply propext
    exact ⟨fun ⟨a,b,c⟩ => ⟨a,b,(pin x y a b).mp c⟩,fun ⟨a,b,c⟩ => ⟨a,b,(pin x y a b).mpr c⟩⟩
  rw [eq,fullIff h,factors (valid d) pub (fun x => word (src x)),
    factors (valid d) pub (fun x => total (src x))]

-- Conditional only. There is no default binding from approval to outcome.
-- For a fixed public context, a confidential roster flip is decisive exactly
-- when the two words differ. Count equality remains a separate obligation.
theorem renderingIff (h : Limited i) (rel : W → W → Prop) (src : W → Alternative i)
    (vote : W → Bool) (render : Bool → String)
    (bound : ∀ x, word (src x) = render (vote x)) :
    noGain rel (fun x => observe i (src x)) ↔
      ((∃ x y, rel x y ∧ vote x ≠ vote y) → render false = render true) ∧
      (countOK i = true → ∀ x y, rel x y → total (src x) = total (src y)) := by
  rw [fullIff h]
  apply and_congr_left'
  simp only [bound]
  constructor
  · rintro eq ⟨x,y,r,ne⟩
    have e := eq x y r
    cases vote x <;> cases vote y <;> grind
  · intro eq x y r
    by_cases a : vote x = vote y
    · rw [a]
    · have e := eq ⟨x,y,r,a⟩
      cases vote x <;> cases vote y <;> grind

theorem roster (h : Limited i) (rel : Mandates.Registry → Mandates.Registry → Prop)
    (src : Mandates.Registry → Alternative i) (render : Bool → String)
    (bound : ∀ x, word (src x) = render (Audience.approval x))
    (confidential : rel Audience.one Audience.two) :
    noGain rel (fun x => observe i (src x)) ↔ render false = render true ∧
      (countOK i = true → ∀ x y, rel x y → total (src x) = total (src y)) := by
  have flip : Audience.approval Audience.one ≠ Audience.approval Audience.two := by decide +kernel
  rw [renderingIff h rel src Audience.approval render bound]
  exact and_congr_left' ⟨fun t => t ⟨_,_,confidential,flip⟩,fun e _ => e⟩
end UIF.ViewLimits
#print axioms UIF.ViewLimits.audiences
#print axioms UIF.ViewLimits.fullIff
#print axioms UIF.ViewLimits.checkIff
#print axioms UIF.ViewLimits.factors
#print axioms UIF.ViewLimits.publicIff
#print axioms UIF.ViewLimits.renderingIff
#print axioms UIF.ViewLimits.roster
