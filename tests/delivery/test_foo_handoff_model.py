"""Run the finite-model proof as part of offline qualification."""
from dataclasses import replace
from unittest import TestCase

from tools.delivery.check_foo_handoff_model import (
    ALL_WIRING, CUTOVER, DELIVERY, INDEPENDENT, State, explore, prove,
)


class FooHandoffModelProofTests(TestCase):
    def test_exhaustive_proof_distinguishes_safety_and_conditional_progress(self):
        result = prove()
        self.assertEqual(result["wiring_permutations"], 8)
        self.assertEqual(result["evidence_permutations_per_event"], 128)
        self.assertGreater(result["state_event_evidence_cases"], 250000)
        self.assertEqual(result["witnesses"]["normal_success"][-1], "refill")
        self.assertEqual(result["cooperative_shortest_path_bounds"], {"delivery": 9, "cutover": 4})
        for key, goal in (("source_unwired", "claimed"),
                          ("stopped_release_unwired", "negative-released"),
                          ("deployment_observer_unwired", "refilled"),
                          ("cutover_observer_unwired", "live")):
            self.assertEqual(result["witnesses"][key]["unreachable"], goal)


    def test_checker_rejects_removing_independent_evidence_from_sensitive_edges(self):
        for rules, start, is_delivery, edge in (
            (DELIVERY, State('authored', ('author',)), True, 'independent-review'),
            (DELIVERY, State('author-stopped'), True, 'attest-stopped'),
            (CUTOVER, State('selected', ('install',)), False, 'verify-selected'),
        ):
            with self.subTest(edge=edge):
                mutated = tuple(replace(rule, evidence=rule.evidence & ~INDEPENDENT)
                                if rule.event == edge else rule for rule in rules)
                with self.assertRaisesRegex(AssertionError, 'missing independent evidence'):
                    explore(start, mutated, ALL_WIRING, delivery=is_delivery)

    def test_checker_rejects_invalid_initial_state(self):
        with self.assertRaisesRegex(AssertionError, 'state effect invariant'):
            explore(State('author-stopped', ('author',)), DELIVERY, ALL_WIRING)
