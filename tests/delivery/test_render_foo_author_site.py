import hashlib
import runpy
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
RENDER = runpy.run_path(str(ROOT / "tools/delivery/render_foo_author_site.py"))["render"]
SOURCE = b"""def build_enrolled_author_inputs(**context):
    return dict(read_control_decision='control', observe_workspace='native',
                senders=('private-sender',))
"""
MANIFEST = b'{"fixture":"protected"}'
PINS = dict(manifest_sha256=hashlib.sha256(MANIFEST).hexdigest(),
            owner_sha256=hashlib.sha256(SOURCE).hexdigest(),
            installation_sha256="a" * 64, release_sha256="b" * 64)


class RenderFooAuthorSiteTests(TestCase):
    def test_site_supplies_typed_enrollment_and_exact_context(self):
        context = dict(composition=object(), orchestration=object(), publication=object())
        out = RENDER(MANIFEST, SOURCE, **PINS)
        self.assertEqual(out, RENDER(MANIFEST, SOURCE, **PINS))
        with patch("uif.stokowski_foo_author_enrollment.bind_pinned_foo_author_site") as bind:
            scope = {}
            exec(compile(out, "ordinary_author_runtime_site.py", "exec"), scope)
            bind.assert_not_called()
            self.assertIs(scope["build_author_ports"](**context), bind.return_value.return_value)
            bind.assert_called_once_with(
                manifest=MANIFEST, manifest_sha256=PINS["manifest_sha256"],
                installation_sha256=PINS["installation_sha256"], release_sha256=PINS["release_sha256"],
                read_control_decision="control", observe_workspace="native", senders=("private-sender",))
            bind.return_value.assert_called_once_with(**context)

    def test_rejects_swapped_or_unbound_inputs(self):
        with self.assertRaises(ValueError):
            RENDER(MANIFEST + b" ", SOURCE, **PINS)
        with self.assertRaises(ValueError):
            RENDER(MANIFEST, SOURCE + b" ", **PINS)
        wrong = b"def another_owner(**context): pass\n"
        with self.assertRaisesRegex(ValueError, "exactly one"):
            RENDER(MANIFEST, wrong, **dict(PINS, owner_sha256=hashlib.sha256(wrong).hexdigest()))
