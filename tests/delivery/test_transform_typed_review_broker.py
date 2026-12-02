from hashlib import sha256
from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/delivery'))
from transform_typed_review_broker import PIN, transform


class TypedReviewBrokerTransformTest(unittest.TestCase):
    def test_exact_legacy_broker_keeps_neutral_static_integrity_but_not_live_custody(self):
        source = Path('/opt/uif-stokowski/uif1348-typed-review-f9a1c855/uif/role_broker.py')
        if not source.is_file():
            self.skipTest('Pinned typed-review broker package is unavailable')
        raw = source.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), PIN)
        rendered = transform(raw).decode()
        compile(rendered, str(source), 'exec')
        self.assertEqual(sha256(rendered.encode()).hexdigest(),
                         '48299be9d345fead847084e6b5c61bee49e582901dd7717d40fc7d9759d8fb08')
        self.assertEqual(rendered.count('if not typed_only:'), 1)
        self.assertIn('if name != "neutral" or not typed_only:', rendered)
        self.assertIn('role["runner_uid"] in {item["uid"] for item in roles.values()}', rendered)
        self.assertIn('if isinstance(request, NeutralLaunchRequest) and (typed_only', rendered)

    def test_wrong_source_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'source pin'):
            transform(b'wrong source')
