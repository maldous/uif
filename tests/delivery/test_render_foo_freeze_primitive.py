from hashlib import sha256
import unittest

from render_foo_freeze_primitive import _NAMES, render
from uif.handoff_store import Hold


class RenderFooFreezePrimitive(unittest.TestCase):
    def source(self):
        functions = '\n'.join(f'def {name}():\n    return FD\n' for name in sorted(_NAMES - {'Refused', '_MountAttr'}))
        return ('import os\nFD = 9\nISSUES = {"fixed": "old"}\n'
                'class Refused(Exception):\n    pass\nclass _MountAttr:\n    pass\n'
                + functions + '\ndef owner():\n    return ISSUES\n').encode()

    def test_retains_only_primitives_and_literal_inputs(self):
        source = self.source()
        actual = render(source, expected_sha256=sha256(source).hexdigest())
        namespace = {}
        exec(actual, namespace)
        self.assertEqual(namespace['freeze_handles'](), 9)
        self.assertNotIn('ISSUES', namespace)
        self.assertNotIn('owner', namespace)

    def test_pin_and_definition_drift_refused(self):
        source = self.source()
        with self.assertRaises(Hold):
            render(source, expected_sha256='0'*64)
        drift = source.replace(b'def clone_readonly_mount', b'def unrelated')
        with self.assertRaises(Hold):
            render(drift, expected_sha256=sha256(drift).hexdigest())
