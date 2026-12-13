import Std
/- C05. Bounds are on preselected occurrences at a fixed complete cut.
   A projection that merges two occurrences is not a bijection. -/
namespace UIF.Bounds
inductive Bound where
 | one | optional | someMany | anyMany
def lo : Bound → Nat
 | .one | .someMany => 1
 | _ => 0
def hi : Bound → Option Nat
 | .one | .optional => some 1
 | _ => none
def forward : Bound → Nat → Prop
 | .one, n => n = 1
 | .optional, n => n ≤ 1
 | .someMany, n => n > 0
 | .anyMany, _ => True
def shape (m : Nat) (M : Option Nat) (n : Nat) : Prop :=
 ¬ (n < m) ∧ ¬ ∃ u, M = some u ∧ n > u

theorem boundsIff (b : Bound) (n : Nat) :
    forward b n ↔ shape (lo b) (hi b) n := by
  cases b <;> simp [forward, shape, lo, hi] <;> omega
theorem distinctBounds (b c : Bound) (h : ∀ n, forward b n ↔ forward c n) : b = c := by
  have h0 := h 0
  have h2 := h 2
  cases b <;> cases c <;> simp [forward] at h0 h2 ⊢
theorem occurrenceCount {A B : Type} [DecidableEq B] (rows : List A) (key : A → B)
    (nodes : List B) (h : nodes.Perm (rows.map key)) (b : Bound) :
    forward b rows.length ↔ shape (lo b) (hi b) nodes.length := by
  rw [h.length_eq, List.length_map, boundsIff]
theorem collapsed :
    ¬ forward .one [1,1].length ∧ forward .one [1,1].eraseDups.length := by
  change ¬ (2 = 1) ∧ (1 = 1)
  decide
#print axioms boundsIff
#print axioms distinctBounds
#print axioms occurrenceCount
#print axioms collapsed
end UIF.Bounds
