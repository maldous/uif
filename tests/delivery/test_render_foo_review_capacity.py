from hashlib import sha256
import importlib.util
from pathlib import Path
import re
import unittest
from unittest.mock import patch


MODULE = Path(__file__).parents[2] / "tools/delivery/render_foo_review_capacity.py"
SPEC = importlib.util.spec_from_file_location("render_foo_review_capacity", MODULE)
renderer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(renderer)


class RenderFooReviewCapacityTest(unittest.TestCase):
    def test_tiny_fixture_changes_only_exact_guard(self):
        old = renderer._OLD.encode()
        raw = b"prefix\n" + old + b"\nsuffix\n"
        with patch.object(renderer, "TRUSTED_LEGACY_SHA256", sha256(raw).hexdigest()):
            rendered = renderer.render_review_capacity(raw, expected_sha256=sha256(raw).hexdigest())
        self.assertEqual(rendered.replace(renderer._NEW.encode(), old), raw)
        self.assertIn(b"readonly and binding['branch'] == 'develop'", rendered)
        self.assertIn(b"re.fullmatch(r'[0-9a-f]{40}',str(binding['head']))", rendered)

    def test_refuses_wrong_pin_or_nonunique_guard(self):
        raw = renderer._OLD.encode()
        with self.assertRaisesRegex(ValueError, "capacity_pin"):
            renderer.render_review_capacity(raw, expected_sha256="0" * 64)
        duplicate = raw + raw
        with patch.object(renderer, "TRUSTED_LEGACY_SHA256", sha256(duplicate).hexdigest()):
            with self.assertRaisesRegex(ValueError, "capacity_guard"):
                renderer.render_review_capacity(duplicate, expected_sha256=sha256(duplicate).hexdigest())

    def test_read_only_develop_preserves_existing_head_and_write_checks(self):
        definition = ('def check(binding, readonly):\n    ' + renderer._OLD).encode()
        python = {'valid_branch': lambda branch: branch == 'bugfix/example', 're': re,
                  'AdmissionError': ValueError}
        fingerprint = sha256(definition).hexdigest()
        with patch.object(renderer, 'TRUSTED_LEGACY_SHA256', fingerprint):
            exec(renderer.render_review_capacity(definition, expected_sha256=fingerprint), python)
        check = python['check']
        check({'branch': 'develop', 'head': 'a' * 40}, True)
        check({'branch': 'bugfix/example', 'head': 'a' * 40}, False)
        for branch, head, readonly in (
                ('develop', 'a' * 40, False), ('develop', 'invalid', True), ('main', 'a' * 40, True)):
            with self.subTest(branch=branch, head=head, readonly=readonly):
                with self.assertRaisesRegex(ValueError, 'invalid_source_identity'):
                    check({'branch': branch, 'head': head}, readonly)

    def test_trusted_local_artifact_when_available(self):
        artifact = Path("/opt/uif-stokowski/releases/2d2782862330fdc738ebce6d125a9e254ca80f44/capacity/symphony_capacity.py")
        if not artifact.is_file():
            self.skipTest("qualified local capacity artifact unavailable")
        raw = artifact.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), renderer.TRUSTED_LEGACY_SHA256)
        rendered = renderer.render_review_capacity(raw, expected_sha256=renderer.TRUSTED_LEGACY_SHA256)
        self.assertNotEqual(rendered, raw)
        self.assertEqual(rendered.replace(renderer._NEW.encode(), renderer._OLD.encode()), raw)

