-- Installation smoke test only, not a programme acceptance proof.
theorem toolchainSmoke (p q : Prop) (hp : p) (hq : q) : p ∧ q :=
  And.intro hp hq

#print axioms toolchainSmoke
