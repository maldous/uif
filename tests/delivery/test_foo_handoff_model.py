"""Run the finite-model proof as part of offline qualification."""
from unittest import TestCase

from tools.delivery.check_foo_handoff_model import prove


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
