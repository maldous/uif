from hashlib import sha256
import os
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[2] / 'tools/delivery'
sys.path.insert(0, str(TOOLS))
from transform_ordinary_review_broker import BROKER_SHA256, render_broker


class OrdinaryReviewBrokerRenderTest(unittest.TestCase):
    def test_requires_the_exact_effective_broker(self):
        with self.assertRaisesRegex(ValueError, 'unrecognized effective role broker'):
            render_broker(b'other broker')

    def test_exact_effective_broker_retains_protected_guard_and_typed_decision(self):
        fixture = os.environ.get('UIF_EFFECTIVE_TYPED_REVIEW_BROKER_FIXTURE')
        if fixture is None:
            self.skipTest('Provide the separately retained effective protected broker fixture')
        raw = Path(fixture).read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), BROKER_SHA256)
        output = render_broker(raw)
        self.assertIn(b'command = [str(dropper), MODES[request.key.role]', output)
        self.assertIn(b'callback_root=witness, check_live=check_review_liveness', output)
        self.assertIn(b'"decision-event.json", 0, decision_pin', output)
        self.assertIn(b'"role_launch_operation_fence_not_held"', output)
        self.assertIn(b'"role_launch_lease"', output)
        self.assertIn(b'_wait_empty(cg)', output)
        self.assertEqual(output, render_broker(raw))
