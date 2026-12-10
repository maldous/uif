from pathlib import Path
import runpy
import sys
from unittest import TestCase

ROOT=Path(__file__).resolve().parents[1]
class NormalReceiverSelectionTest(TestCase):
    def setUp(self):
        sys.path.insert(0,str(ROOT))
        self.addCleanup(sys.path.remove,str(ROOT))
        self.receiver=runpy.run_path(str(ROOT/'receiver.py'))
    def test_absent_profile_preserves_exact_engineering_routes(self):
        required=self.receiver['normal_delivery_packet_required']
        for route in ('/v1/grant','/v1/claim','/v1/claim/observe','/v1/transition/original'):
            self.assertFalse(required(route))
        self.assertTrue(required('/v1/ordinary/delivery/continue'))
        self.assertTrue(required('/v1/review/bind'))
        self.assertFalse(self.receiver['normal_delivery_standing']({}))
    def test_standing_requires_explicit_complete_release_binding(self):
        profile={'schema':'uif.foo-normal-delivery-standing/1','installation_sha256':'a'*64,
            'release_sha256':'b'*64,'native_session':'native','control_session':'control'}
        bound=self.receiver['normal_delivery_standing']
        self.assertTrue(bound({'normal_delivery':profile}))
        for change in ({'release_sha256':None},{'native_session':'control'}, {'schema':'other'}):
            self.assertFalse(bound({'normal_delivery':profile|change}))
