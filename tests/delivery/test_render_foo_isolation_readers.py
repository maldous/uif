from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_held_transport import HeldReadBinding
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_production_readbacks import FooSelectedDestination
from uif.stokowski_foo_writer_barrier import WriterBarrier
from tools.delivery.render_foo_isolation_readers import (
    FooIsolationProbeReader, render_isolated_readers,
)


class RenderFooIsolationReadersTests(TestCase):
    def setUp(self):
        root = Path('/protected')
        barrier = WriterBarrier(root / 'writers', 3, 4, '1' * 64, '2' * 64)
        self.config = FooNormalOwnerConfiguration(
            '1' * 64, '3' * 64, root / 'workspace', root / 'heads', root / 'records',
            root / 'stages', root / 'leaves', root / 'journal', OwnerEndpoint(root / 'publisher.sock', 0),
            OwnerEndpoint(root / 'control.sock', 983), OwnerEndpoint(root / 'native.sock', 1000),
            'control.service', barrier, '4' * 64)
        self.destination = FooSelectedDestination('maldous/uif', 'native.service',
            root / 'commissioned-selection', root / 'receipts', root / 'stage' / 'launch.py')
        ordinary = FooSelectedDestination('maldous/uif', 'native.service', root / 'delivery-selection',
            root / 'receipts', root / 'stage' / 'launch.py')
        self.probe = FooIsolationProbeReader('probe.service', ordinary, root / 'probe.sock',
            root / 'accounting.json', '8' * 64)

    def render(self, **changes):
        args = dict(direction='forward', operation_sha256='2' * 64,
            selector_path=self.destination.selection_path,
            selector={'schema': 'uif.stokowski-commissioned-normal/1', 'mode': 'normal',
                      'unit': 'native.service', 'stage': '/protected/stage', 'release_sha256': '4' * 64},
            destination=self.destination, native_configuration=self.config, probe=self.probe,
            installer_unit='installer.service',
            continuation_sha256='6' * 64, deployment_sha256='7' * 64)
        args.update(changes)
        return render_isolated_readers(**args)

    def test_renders_exact_v2_binding_consumable_by_held_reader(self):
        row = self.render()
        self.assertEqual(row['schema'], 'uif.foo-isolated-readers/2')
        self.assertEqual(row['owner_release_binding_sha256'], '3' * 64)
        self.assertEqual(row['release_sha256'], '4' * 64)
        docs = {Path('/protected/binding.json'): row}
        import uif.stokowski_foo_held_transport as held
        from unittest.mock import patch
        with patch.object(held, 'protected_record', side_effect=docs.__getitem__), \
             patch.object(held, '_bind_identity_batch', return_value=lambda: ()), \
             patch.object(held, 'WriterBarrier', return_value=self.config.writer_barrier):
            binding = HeldReadBinding(path='/protected/binding.json', sha256=digest(row),
                                      verify_exclusion=lambda: True)
        self.assertEqual(binding.row, row)

    def test_operation_direction_and_physical_owner_mapping_are_required(self):
        for change in (dict(direction='bad'), dict(operation_sha256='f' * 64)):
            with self.subTest(change=change), self.assertRaises(Hold):
                self.render(**change)
        config = FooNormalOwnerConfiguration(**{**self.config.__dict__, 'physical_release_sha256': None})
        with self.assertRaises(Hold):
            self.render(native_configuration=config)

    def test_role_socket_and_path_joins_are_required(self):
        same_unit = FooIsolationProbeReader('native.service', self.probe.destination, Path('/protected/probe2.sock'),
                                            Path('/protected/accounting2.json'), '8' * 64)
        with self.assertRaisesRegex(Hold, 'roles'):
            self.render(probe=same_unit)
        shared_socket = FooIsolationProbeReader('probe.service', self.probe.destination, Path('/protected/native.sock'),
                                                Path('/protected/accounting2.json'), '8' * 64)
        with self.assertRaisesRegex(Hold, 'overlap'):
            self.render(probe=shared_socket)

    def test_commissioned_selector_and_installer_are_separate_exact_joins(self):
        for change in (
            dict(selector_path=self.probe.destination.selection_path),
            dict(selector={'schema': 'wrong', 'mode': 'normal', 'unit': 'native.service',
                           'stage': '/protected/stage', 'release_sha256': '4' * 64}),
            dict(installer_unit='control.service'),
        ):
            with self.subTest(change=change), self.assertRaises(Hold):
                self.render(**change)

    def test_bootstrap_identity_survives_ordinary_listener_replacement(self):
        from unittest.mock import patch
        from uif import stokowski_foo_held_transport as held
        from uif.stokowski_foo_writer_barrier import selected_owner_release
        for direction in ('forward', 'rollback'):
            row = self.render(direction=direction, bootstrap_unit='bootstrap.service')
            with patch.object(held, 'protected_record', return_value=row), \
                    patch.object(held, '_bind_identity_batch', return_value=lambda: ()):
                binding = HeldReadBinding(path='/protected/readers.json', sha256=digest(row),
                                          verify_exclusion=lambda: True)
                self.assertEqual(binding.units, ('native.service', 'probe.service', 'bootstrap.service'))
                self.assertTrue(binding.matches_delivery('native.service', 'probe.service',
                                                         'installer.service', 'control.service'))
                self.assertFalse(binding.matches_delivery('native.service', 'probe.service',
                                                          'bootstrap.service', 'control.service'))
                self.assertFalse(binding.matches_delivery('native.service', 'probe.service',
                                                          'installer.service', 'bootstrap.service'))
                self.assertEqual(selected_owner_release(binding, self.config), '4'*64)
                row['delivery_installer_unit'] = 'bootstrap.service'
                with self.assertRaisesRegex(Hold, 'delivery_installer'):
                    HeldReadBinding(path='/protected/readers.json', sha256=digest(row),
                                    verify_exclusion=lambda: True)
        for unit in ('installer.service', 'native.service', 'probe.service', 'control.service'):
            with self.subTest(unit=unit), self.assertRaises(Hold):
                self.render(bootstrap_unit=unit)
