"""Exhaustive finite recovery model, not an implementation or live certification.

Run from an ordinary checkout. No network, provider, host or tracker effects.
Each step chooses any event and any evidence mask. Evidence predicates are
abstract; success assumes they accurately identify the bound originals.
"""
from collections import deque
from dataclasses import dataclass
from itertools import product
import json

# Independent environment choices at each step; all bit masks are checked.
OWNER, ORIGINAL, RECEIPT, INDEPENDENT, CURRENT, DISTINCT, QUIESCENT = (
    1 << index for index in range(7)
)
MASKS = range(128)
if not __debug__:
    raise RuntimeError("proof requires Python assertions; do not run under optimization")
SOURCE_WIRE, STOP_WIRE, OBSERVER_WIRE = (1 << index for index in range(3))
ALL_WIRING = 7


@dataclass(frozen=True)
class Rule:
    event: str
    start: str
    end: str
    evidence: int
    wiring: int = 0
    effect: str = ""


# Each effect transition separates commitment from observed acknowledgement.
# A recovery step never runs the provider or manufactures a publish receipt.
DELIVERY = (
    Rule("verify-source", "stale", "ready", CURRENT | RECEIPT, SOURCE_WIRE),
    Rule("admit", "ready", "claimed", CURRENT | RECEIPT),
    Rule("assess", "claimed", "assessed", RECEIPT),
    Rule("author-start", "assessed", "author-unknown", RECEIPT, effect="author"),
    Rule("author-stops-before-send", "assessed", "author-stopped", RECEIPT),
    Rule("observe-author", "author-unknown", "authored", RECEIPT),
    Rule("attest-stopped", "author-stopped", "negative", RECEIPT | INDEPENDENT, STOP_WIRE),
    Rule("commit-negative-release", "negative", "negative-unobserved", RECEIPT, STOP_WIRE, "release"),
    Rule("observe-negative-release", "negative-unobserved", "negative-released", RECEIPT, STOP_WIRE),
    Rule("independent-review", "authored", "reviewed", RECEIPT | INDEPENDENT),
    Rule("commit-publication", "reviewed", "publication-unobserved", RECEIPT, effect="publish"),
    Rule("observe-publication", "publication-unobserved", "published", RECEIPT),
    Rule("observe-deployment", "published", "deployed", RECEIPT | INDEPENDENT, OBSERVER_WIRE),
    Rule("attest-publication", "deployed", "positive", RECEIPT | INDEPENDENT),
    Rule("commit-release", "positive", "release-unobserved", RECEIPT, effect="release"),
    Rule("observe-release", "release-unobserved", "released", RECEIPT),
    Rule("refill", "released", "refilled", CURRENT | RECEIPT | DISTINCT),
)
CUTOVER = (
    Rule("hold-and-drain", "incumbent", "paused", QUIESCENT | RECEIPT),
    Rule("prepare", "paused", "prepared", QUIESCENT | RECEIPT | INDEPENDENT),
    Rule("replace-first-member", "prepared", "partial", QUIESCENT | RECEIPT, effect="install"),
    Rule("replace-rest", "partial", "selected", QUIESCENT | RECEIPT),
    Rule("verify-selected", "selected", "verified", QUIESCENT | RECEIPT | INDEPENDENT, OBSERVER_WIRE),
    Rule("open-intake", "verified", "live", QUIESCENT | CURRENT | RECEIPT),
    Rule("rollback-partial-prefix", "partial", "rolled-back", QUIESCENT | RECEIPT | INDEPENDENT),
    Rule("rollback-selected-prefix", "selected", "rolled-back", QUIESCENT | RECEIPT | INDEPENDENT),
)


@dataclass(frozen=True)
class State:
    phase: str
    # Keep the actual irreversible effects, not just notification state.
    effects: tuple[str, ...] = ()


def step(state, event, mask, wiring, rules):
    for rule in rules:
        if (state.phase, event) == (rule.start, rule.event):
            required = OWNER | ORIGINAL | rule.evidence
            if (mask & required) == required and (wiring & rule.wiring) == rule.wiring:
                return State(rule.end, state.effects + ((rule.effect,) if rule.effect else ()))
    return state


DELIVERY_EFFECTS = {
    **dict.fromkeys(("stale", "ready", "claimed", "assessed", "author-stopped", "negative"), ()),
    **dict.fromkeys(("negative-unobserved", "negative-released"), ("release",)),
    **dict.fromkeys(("author-unknown", "authored", "reviewed"), ("author",)),
    **dict.fromkeys(("publication-unobserved", "published", "deployed", "positive"), ("author", "publish")),
    **dict.fromkeys(("release-unobserved", "released", "refilled"), ("author", "publish", "release")),
}
CUTOVER_EFFECTS = {
    **dict.fromkeys(("incumbent", "paused", "prepared"), ()),
    **dict.fromkeys(("partial", "selected", "verified", "live", "rolled-back"), ("install",)),
}
REQUIRES_INDEPENDENCE = {"attest-stopped", "independent-review", "observe-deployment",
                         "attest-publication", "prepare", "verify-selected",
                         "rollback-partial-prefix", "rollback-selected-prefix"}


def invariant(state, delivery):
    expected = DELIVERY_EFFECTS if delivery else CUTOVER_EFFECTS
    assert state.phase in expected and state.effects == expected[state.phase], "state effect invariant"
    assert len(set(state.effects)) == len(state.effects), "duplicate abstract effect"


def safety(previous, current, event, mask, delivery):
    invariant(current, delivery)
    if current == previous:
        return
    assert mask & (OWNER | ORIGINAL | RECEIPT) == OWNER | ORIGINAL | RECEIPT
    if event in REQUIRES_INDEPENDENCE:
        assert mask & INDEPENDENT, "missing independent evidence"
    if delivery:
        if current.phase == "refilled":
            assert previous.phase == "released" and mask & DISTINCT and mask & CURRENT
        if "publish" in current.effects and "publish" not in previous.effects:
            assert previous.phase == "reviewed"
        if "release" in current.effects and "release" not in previous.effects:
            assert previous.phase in {"positive", "negative"}
    else:
        assert mask & QUIESCENT
        if current.phase == "live":
            assert previous.phase == "verified"
        if current.phase == "rolled-back":
            assert previous.phase in {"partial", "selected"}

def explore(initial, rules, wiring, *, delivery=None):
    delivery = rules is DELIVERY if delivery is None else delivery
    invariant(initial, delivery)
    labels = sorted({r.event for r in rules} | {"timeout", "restart", "cancel", "foreign-event"})
    assert len({(r.start, r.event) for r in rules}) == len(rules)
    queue = deque([initial])
    discovered = {initial: []}
    count = 0
    while queue:
        previous = queue.popleft()
        for event, mask in product(labels, MASKS):
            current = step(previous, event, mask, wiring, rules)
            count += 1
            safety(previous, current, event, mask, delivery)
            if current not in discovered:
                discovered[current] = discovered[previous] + [event]
                queue.append(current)
    return discovered, count



def terminal_distances(states, rules, finished):
    """Reverse reachability with all required future evidence available."""
    distance = {s: 0 for s in states if s.phase in finished}
    labels = {rule.event for rule in rules}
    while True:
        change = {}
        for previous in states.keys() - distance.keys():
            reached = [distance[current] for event in labels
                       if (current := step(previous, event, MASKS[-1], ALL_WIRING, rules)) in distance]
            if reached:
                change[previous] = 1 + min(reached)
        if not change:
            break
        distance.update(change)
    assert set(distance) == set(states), "cooperative evidence cannot finish a reachable state"
    # Restart alone is an admitted infinite execution with no guaranteed
    # progress, at any nonterminal phase, even with all routes available.
    for state in states:
        assert step(state, "restart", MASKS[-1], ALL_WIRING, rules) == state
    return max(distance.values())

def prove():
    checked, reachable, witnesses, bounds = 0, 0, {}, {}
    for wiring in range(ALL_WIRING + 1):
        for rules, initial in ((DELIVERY, State("stale")), (CUTOVER, State("incumbent"))):
            result, cases = explore(initial, rules, wiring)
            checked += cases
            reachable += len(result)
            phases = {s.phase for s in result}
            if rules is DELIVERY:
                assert ("refilled" in phases) == bool(wiring & SOURCE_WIRE and wiring & OBSERVER_WIRE)
                assert ("negative-released" in phases) == bool(wiring & SOURCE_WIRE and wiring & STOP_WIRE)
                if wiring == ALL_WIRING:
                    witnesses["normal_success"] = next(trace for s, trace in result.items() if s.phase == "refilled")
                    bounds["delivery"] = terminal_distances(result, rules, {"refilled", "negative-released"})
            else:
                assert ("live" in phases) == bool(wiring & OBSERVER_WIRE)
                if wiring == ALL_WIRING:
                    bounds["cutover"] = terminal_distances(result, rules, {"live", "rolled-back"})
    # Minimal diagnostic counterexamples start at an already-retained state.
    for name, start, rules, missing, goal in (
        ("source_unwired", State("stale"), DELIVERY, SOURCE_WIRE, "claimed"),
        ("stopped_release_unwired", State("author-stopped"), DELIVERY, STOP_WIRE, "negative-released"),
        ("deployment_observer_unwired", State("published", ("author", "publish")), DELIVERY,
         OBSERVER_WIRE, "refilled"),
        ("cutover_observer_unwired", State("selected", ("install",)), CUTOVER, OBSERVER_WIRE, "live"),
    ):
        result, cases = explore(start, rules, ALL_WIRING ^ missing)
        checked += cases
        reachable += len(result)
        assert all(s.phase != goal for s in result)
        comparison, comparison_cases = explore(start, rules, ALL_WIRING)
        checked += comparison_cases
        reachable += len(comparison)
        assert any(s.phase == goal for s in comparison)
        witnesses[name] = {"from": start.phase, "unreachable": goal}
    return {"state_event_evidence_cases": checked, "reachable_states_across_runs": reachable,
            "wiring_permutations": 8, "evidence_permutations_per_event": len(MASKS),
            "cooperative_shortest_path_bounds": bounds, "witnesses": witnesses}


if __name__ == '__main__':
    print(json.dumps(prove(), indent=2, sort_keys=True))
