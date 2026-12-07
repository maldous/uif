from unittest import TestCase

from tools.delivery.render_retained_foo_receiver import render_retained_foo_receiver, SOURCES
from tools.delivery.render_retained_native_probe import render_probe, MODULES


class RetainedReceiversTest(TestCase):
    def test_separate_fixed_wrappers_no_request_selected_mode(self):
        source = {name: b"pass\n" for name in SOURCES}
        args = dict(selection_sha256="a"*64, packet_sha256="b"*64)
        stage = render_retained_foo_receiver(source, stage_only=True, **args)
        apply = render_retained_foo_receiver(source, stage_only=False, **args)
        self.assertIn(b"STAGE_ONLY = True", stage)
        self.assertIn(b"STAGE_ONLY = False", apply)
        self.assertIn(b"or os.getresuid() != (0, 0, 0)", stage)
        self.assertIn(b"/retained-cutovers-v1/" + b"a"*64, apply)
        with self.assertRaises(ValueError):
            render_retained_foo_receiver(source, stage_only="stage", **args)

    def test_probe_binds_exact_protected_stage(self):
        source = {name: b"pass\n" for name in MODULES}
        with self.assertRaises(ValueError):
            render_probe(source, "/tmp/other")
        probe = render_probe(source, "/opt/uif-stokowski/uif1313-normal-foo")
        self.assertIn(b"native_pid=int(sys.argv[1])", probe)
        self.assertIn(b"os.geteuid() != 879", probe)
