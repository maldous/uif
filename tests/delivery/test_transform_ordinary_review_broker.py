import ast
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
        self.assertIn(b'"launch": request.to_record()', output)
        self.assertIn(b'"evaluation_sha256": work["ordinary_review"]["evaluation_sha256"]', output)
        self.assertIn(b'"role_launch_operation_fence_not_held"', output)
        self.assertIn(b'"role_launch_lease"', output)
        self.assertIn(b'_wait_empty(cg)', output)
        self.assertIn(b'if now >= next_fence_check:\n                                check_fence()', output)
        self.assertIn(b'ordinary_review_cancelled_before_settlement', output)
        self.assertEqual(output, render_broker(raw))

        function = next(node for node in ast.parse(output).body
                        if isinstance(node, ast.FunctionDef) and node.name == '_ordinary_native_pool')
        namespace = {'Path': Path}
        exec(compile(ast.Module(body=[function], type_ignores=[]), '<pool reader>', 'exec'), namespace)
        pool = namespace['_ordinary_native_pool']
        database = Path('/var/lib/uif-stokowski/runtime/pool/state.sqlite')
        cfg = {'controller_uid': 879, 'ordinary_review': {}}
        self.assertTrue(pool(cfg, database))
        self.assertFalse(pool({**cfg, 'controller_uid': 1000}, database))
        self.assertFalse(pool(cfg, database.with_name('other.sqlite')))
