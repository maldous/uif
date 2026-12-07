from unittest import TestCase
from tools.delivery.render_retained_control_activation import render_control_activation


class RetainedControlActivationTest(TestCase):
    def test_fixed_control_no_request_selected_scope(self):
        args = dict(stage="/opt/uif-stokowski/uif1313-normal-retained", selection_pin="a"*64,
                    config_pin="b"*64, manifest_pin="c"*64, installation_pin="d"*64,
                    release_pin="e"*64, control_unit="retained-control.service", control_previous="existing-id",
                    original_directory="/var/lib/uif-stokowski/ordinary-uif1348/control/retained-"+"a"*64)
        raw = render_control_activation(**args)
        self.assertIn(b"FixedNormalActivationCaller", raw)
        self.assertIn(b'authority-access.json', raw)
        self.assertNotIn(b"Bearer", raw)
        with self.assertRaises(ValueError):
            render_control_activation(**(args | {"original_directory": "/tmp/other"}))
