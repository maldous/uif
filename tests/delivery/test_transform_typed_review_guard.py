from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools/delivery'))
from transform_typed_review_guard import PIN, transform


class GuardTransformTest(unittest.TestCase):
    def test_exact_guard_selects_stdio_and_preserves_confinement(self):
        source = subprocess.run([
            'git', 'show', '2d2782862330fdc738ebce6d125a9e254ca80f44:tools/delivery/uif_coding_child_guard.c',
        ], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
        if source.returncode:
            self.skipTest('Historical protected guard Git object is unavailable')
        self.assertEqual(sha256(source.stdout).hexdigest(), PIN)
        rendered = transform(source.stdout).decode()
        self.assertIn('"app-server", "--stdio"', rendered)
        self.assertIn('forced_login_method=', rendered)
        self.assertIn('fd == 1 && !S_ISFIFO', rendered)
        self.assertIn('PR_SET_SECCOMP, SECCOMP_MODE_FILTER', rendered)
        self.assertIn('check_auth(auth_home)', rendered)
        self.assertNotIn('"--output-last-message"', rendered)

    def test_wrong_source_is_refused(self):
        with self.assertRaisesRegex(ValueError, 'source pin'):
            transform(b'wrong source')
