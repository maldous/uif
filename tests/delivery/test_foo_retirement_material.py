from dataclasses import replace
from pathlib import Path
from unittest import TestCase

import test_ordinary_foo_control_host_binding as control_fixture
from uif.handoff_store import Hold
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_retirement_material import validate_retirement_material


class FooRetirementMaterialTest(TestCase):
    def setUp(self):
        fixture = control_fixture.ControlHostBindingTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.remote_control = fixture.data
        self.authority = OwnerEndpoint(Path('/run/selected-authority/control.sock'), 0)
        self.control = {key: value for key, value in self.remote_control.items()
                        if key not in {'authority_origin', 'credential_file', 'systemd_credential_unit'}}
        self.control.update(schema='uif.ordinary-foo-control-local-host/1',
                            local_authority_endpoint={'path': str(self.authority.path), 'uid': self.authority.uid},
                            local_authority_directory_uid=0)
        self.native = {name: self.control[name] for name in (
            'release_binding_sha256', 'installation_sha256', 'control_uid', 'native_uid',
            'projects', 'workspace_roots')}
        self.native.update(schema='uif.ordinary-foo-native-host/1', journal_root='/private/native/journal',
                           source_records='/protected/native/source-records', endpoints={
                               'control_workspace': {'path': '/run/uif/workspace-control.sock', 'uid': 983},
                               'control_completion': {'path': '/run/uif/completion.sock', 'uid': 983}})
        self.config = FooNormalOwnerConfiguration('2' * 64, '1' * 64, Path('/private/uif'),
            Path('/private/heads'), Path('/private/plans'), Path('/private/stages'),
            Path('/private/admission'), Path('/private/publisher'),
            OwnerEndpoint(Path('/run/uif/publisher.sock'), 0),
            OwnerEndpoint(Path('/run/uif/completion.sock'), 983),
            OwnerEndpoint(Path('/run/uif/workspace-read.sock'), 1000), 'uif-control.service')

    def verify(self, **changes):
        return validate_retirement_material(**({'config': self.config, 'control': self.control,
            'native': self.native, 'authority_endpoint': self.authority} | changes))

    def test_reads_actual_host_material_and_binds_peer_endpoints(self):
        control, native, source_records = self.verify()
        self.assertEqual(control.coordinator_epoch, self.control['coordinator_epoch'])
        self.assertEqual(native.journal_root, Path(self.native['journal_root']))
        self.assertEqual(source_records, Path(self.native['source_records']))

    def test_rejects_remote_transport_foreign_authority_and_untrusted_directory(self):
        for changed in ({'control': self.remote_control},
                        {'authority_endpoint': replace(self.authority, path=Path('/run/standby/control.sock'))},
                        {'control': self.control | {'local_authority_directory_uid': 983}}):
            with self.subTest(fields=tuple(changed)), self.assertRaisesRegex(Hold, 'material_authority'):
                self.verify(**changed)

    def test_rejects_invalid_schema_release_and_peer_endpoint(self):
        endpoints = self.native['endpoints'] | {'control_completion': {'path': '/run/other.sock', 'uid': 983}}
        for native, expected in ((self.native | {'schema': 'invalid'}, 'material_shape'),
                                 (self.native | {'release_binding_sha256': 'a' * 64}, 'material_binding'),
                                 (self.native | {'endpoints': endpoints}, 'material_socket')):
            with self.subTest(expected=expected), self.assertRaisesRegex(Hold, expected):
                self.verify(native=native)
