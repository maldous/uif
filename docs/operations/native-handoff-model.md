# Foo native handoff: executable proof and exclusions

## Claim

The exhaustive check proves the stated invariants for every finite or
infinite execution of the specified abstract transition graph, assuming
its evidence predicates are correct. It does **not** prove the full program
refines that model, that all possible real failures were modelled, or that
the selected installation supplies evidence today. In particular, the
claim that the current wiring supports recovery under every condition is
false. Even the model with every route available cannot guarantee progress
under an infinite outage or continuous loss of authenticated evidence.

Replay:

```sh
python3 tools/delivery/check_foo_handoff_model.py
```

No simulator action can acquire or release a real claim. The
[handoff coverage inventory](native-handoff-coverage.json) links code
fixtures to this audit. Its “exact” evidence fields are the closest
component or joined positive test; they are not all full transition
witnesses. Read the explicit exclusions for partial or environment-bound
tests.

## Model and proof

There are two finite relations: ordinary issue delivery, with one distinct
waiting issue represented at refill, and maintenance cutover/rollback.
State is the current phase and a tuple of actual irreversible effects.
Committing an effect and observing its receipt are separate transitions.
An event carries seven independently chosen evidence bits: exact current
owner, original, receipt, independent evidence, canonical source, distinct
next issue, and quiescence. Unrecognised events and missing evidence
stutter. The three separately modelled connections are Source verification,
stopped-Author recovery, and independent deployment observation.

The checker computes the reachable fixed point for each wiring permutation from both
initial states. Each of four selected retained states is checked under
its missing-route scenario and in an all-wired comparison. Every reachable state is processed once per run, and
every event × evidence choice is checked there. Inductively, if a trace is
at a reachable state, its next step is already in the checked relation;
therefore the verified invariants extend to arbitrary trace length in
this finite abstraction. There is no depth cutoff. The checker validates states, including retained
initial states, and checks independent evidence separately from rule guards;
mutation tests verify that removing selected guards fails the proof. Python
optimized mode is rejected so it cannot disable proof assertions.

- A state-changing event has the exact owner and original.
- Abstract Author, publish and release events occur at most once per
  modelled original. Committed versus observed states are separate.
  Restart, cancellation and timeout are identity steps by assumption;
  this cannot establish real durability or restart reconstruction.
- Negative Author settlement performs no Author or publication effect.
- Publication requires independent review; a release requires a
  positive or negative disposition. Only an observed **positive** release
  can witness completion-driven refill, and only for a distinct issue
  against current source.
- Modelled cutover requires quiescence. Intake does not resume until
  deployment is independently verified. Rollback is reachable only from
  partial or selected states with matching evidence assumed by the inputs.
  This is a phase check, not a proof of real file effects or prefix identity.

With all routes available, reverse reachability verifies that every
reachable state has a path to an authorised outcome when the remaining
exact evidence is supplied. The maximum shortest distance to any authorised outcome is nine steps
for delivery and four for a cutover or rollback. A negative release is a
safe terminal recovery, never a successful refill witness. Repeating
the restart event alone stutters indefinitely, so reachability is not a
promise of progress under arbitrary faults. The checker separately proves unreachable goals when a
required route is absent:

| Retained state | Missing route | No reachable action can produce |
| --- | --- | --- |
| Stale selected source | Source verification | Fresh authorised claim |
| Author stopped before send | Stopped-Author disposition/release | Verified negative release |
| Publication observed | Independent deployment observer | Positive completion and unattended refill |
| Combined release selected | Independent deployment observer | Qualified resumption of intake |

## Refinement still to prove

The release client and Authority transaction can be exercised with exact
authenticated fixtures. The stopped-Author Control and Native factories
must also be called by the enrolled production sites and must read the
two genuine independent observations. A source module, call-graph
definition, or configured test witness is not live composition.

The observer-epoch test checks the actual accounting implementation:
an old feed and stale client do not open coverage; fresh Native alone is
insufficient; fresh Native and Probe together permit correctly bound
readback under a new epoch, without reusing the old bracket. That test
does not perform a service restart. The actual maintenance transaction
must still start the roles together and retain the active release's
originals. This is not inferred from the offline result.

Coverage does not represent persistent evidence identity or invalidation,
generation changes, partial member writes, actual rollback bytes, arbitrary
concurrent issues, SQL/process crash internals, every provider, network
partition recovery, generated workflow variants, or real-time liveness. Linear Done is a separate contract and
is not simulated by the publication-only refill proof. Extend the
abstraction and add an implementation witness when making any stronger
claim; never count skipped or fixture-qualified cases as live proof.
