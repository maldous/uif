import ast
import hashlib
from unittest import TestCase

from render_foo_control_entry_overlay import render
from uif.handoff_store import Hold


class RenderFooControlEntryOverlayTest(TestCase):
    def setUp(self):
        self.table = {
            "uif": {"path": "/prior/uif/__init__.py", "sha256": "a"*64, "package": True},
            "uif.control": {"path": "/prior/uif/control.py", "sha256": "b"*64, "package": False},
        }
        self.source = ("import os\nMODULES = " + repr(self.table) +
                       "\nraise RuntimeError('never run the predecessor during render')\n").encode()
        self.pin = hashlib.sha256(self.source).hexdigest()
        self.successor = {"path": "/next/uif/control.py", "sha256": "c"*64, "package": False}

    def test_exact_replacement_keeps_loader_unexecuted_and_unchanged(self):
        result = render(self.source, expected_sha256=self.pin,
                        replacements={"uif.control": self.successor})
        self.assertEqual(result.splitlines()[0::2], self.source.splitlines()[0::2])
        self.assertEqual(ast.literal_eval(ast.parse(result).body[1].value),
                         self.table | {"uif.control": self.successor})

    def test_wrong_predecessor_or_new_package_is_refused(self):
        with self.assertRaisesRegex(Hold, "entry_predecessor"):
            render(self.source, expected_sha256="e"*64,
                   replacements={"uif.control": self.successor})
        with self.assertRaisesRegex(Hold, "entry_module_table"):
            render(self.source, expected_sha256=self.pin, replacements={
                "uif.other.control": self.successor})
