"""Generated instruction pointers must not hide or rewrite retained holds."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "tools/agents"), *sys.path]):
    from install_policy_bundle import startup_text


class StartupTests(unittest.TestCase):
    def render(self, letter, original, root="/bundles", policy="a"):
        revision = letter * 40
        return startup_text(Path(root) / revision, revision, policy * 64, original)

    def test_repeated_install_is_idempotent_and_compacts_identical_boilerplate(self):
        retained = "Keep owner instructions and independent holds ✓\n".encode()
        second = self.render("b", retained)
        legacy = self.render("a", b"tail\n").removesuffix(b"tail\n") + second
        current = self.render("c", legacy)
        self.assertEqual(current, self.render("c", retained))
        self.assertEqual(self.render("c", current), current)

    def test_preserve_hand_edits_different_policy_and_other_installations(self):
        old = self.render("a", b"Retained\n")
        for original in (
            old.replace(b"Preserve original", b"Extra instruction.\nPreserve original"),
            self.render("a", b"Retained\n", root="/another"),
            self.render("a", b"Retained\n", policy="e"),
            b"Owner text\n" + old,
        ):
            self.assertTrue(self.render("b", original).endswith(original))
