from dataclasses import asdict
import os
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, decode, wire
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif import stokowski_foo_probe_site as site


class ProbeSite(TestCase):
    def setUp(self):
        self.native = ControlProcessIdentity(os.getpid(), 'a'*32)
        self.probe = ControlProcessIdentity(os.getpid()+1, 'b'*32)
        self.units = {'native.service': lambda: self.native, 'probe.service':lambda: self.probe}
        self.enterContext(patch.object(site, 'bind_control_systemd_identity',side_effect=self.units.__getitem__))

    def test_kernel_listener_is_bound_to_the_actual_native_process(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = Path(directory).resolve()/'native.sock'
        # Abstract Unix names need not be valid UTF-8 on a shared host.
        other = self.enterContext(socket.socket(socket.AF_UNIX))
        other.bind(b'\x00uif-\xff-'+os.urandom(12))
        listener = self.enterContext(socket.socket(socket.AF_UNIX))
        listener.bind(str(path))
        path.chmod(0o760)
        observe = site.native_listener(OwnerEndpoint(path, os.getuid()), 'native.service')
        with self.assertRaises(Hold):
            observe(str(path))
        listener.listen()
        row = observe(str(path))
        self.assertEqual((row.inode, row.process), (path.stat().st_ino, self.native))
        with self.assertRaises(Hold):
            observe(str(path.parent/'foreign'))
        path.chmod(0o762)
        with self.assertRaises(Hold):
            observe(str(path))

    def test_status_uses_native_remote_and_filters_fields(self):
        config = SimpleNamespace(native_workspace_endpoint=OwnerEndpoint(Path('/native/workspace'), 1000),
                                 installation_sha256='a'*64)
        remote = Mock()
        status = dict.fromkeys(site._FIELDS, 1)
        status.update(installation_sha256='a'*64, commissioned_sha256='a'*64, role='native')
        remote.status.return_value = dict(status, unrelated='omit')
        receive = site.bind_probe_status(config=config, native_unit='native.service',
            probe_unit='probe.service', remote=remote)
        message = dict(schema=site._STATUS, installation_sha256=config.installation_sha256)
        connection = Mock()
        connection.__enter__ = Mock(return_value=connection)
        connection.__exit__ = Mock(return_value=False)
        self.assertFalse(receive(connection, b'{}', {}))
        with patch.object(site.os, 'getresuid',return_value=(1000,)*3), \
                patch.object(site, '_peer',return_value=self.probe):
            with self.assertRaises(Hold):
                receive(connection, wire(dict(message, foreign=True)), message)
            remote.status.assert_not_called()
            self.assertTrue(receive(connection, wire(message), message))
            self.assertEqual(decode(connection.sendall.call_args.args[0]),
                dict(schema=site._STATUS, native=asdict(self.native),status=status))
            remote.status.return_value['commissioned_sha256'] = 'b'*64
            with self.assertRaises(Hold):
                receive(connection, wire(message), message)

    def test_service_entrypoints_load_without_site_packages_or_working_tree_imports(self):
        import subprocess
        import sys
        scripts = Path(__file__).resolve().parents[2] / 'tools' / 'delivery'
        with tempfile.TemporaryDirectory() as root:
            for role in ('probe_owner', 'effect_observer', 'normal_source_owner',
                         'deployment_readback_owner', 'install_owner'):
                with self.subTest(role=role):
                    run = subprocess.run([sys.executable, '-I', '-B', '-S',
                        str(scripts/('run_foo_' + role + '.py')), '--help'], cwd=root,
                        timeout=30, capture_output=True, check=True)
                    self.assertIn(b'--check', run.stdout)
                    if role in ('normal_source_owner', 'deployment_readback_owner'):
                        self.assertIn(b'--process-listener', run.stdout)


class IsolatedProbeDestinationTests(TestCase):
    def setUp(self):
        from dataclasses import replace
        from uif.handoff_store import digest
        from uif.stokowski_foo_production_readbacks import FooSelectedDestination
        self.ordinary = FooSelectedDestination('maldous/uif', 'native.service',
            Path('/owner/delivery.json'), Path('/owner/receipts'), Path('/stage/launch.py'))
        self.selected = replace(self.ordinary, selection_path=Path('/commissioned/selection.json'))
        self.record = dict(schema='uif.stokowski-commissioned-normal/1', mode='normal',
            unit='native.service', stage='/stage', release_sha256='a'*64, launcher_sha256='b'*64)
        self.binding = SimpleNamespace(destination=self.selected, row=dict(
            schema='uif.foo-isolated-readers/2', selection_sha256=digest(self.record),
            release_sha256='a'*64))

    def test_only_commissioned_selector_is_read(self):
        with patch.object(site, 'protected_record', return_value=self.record) as read:
            self.assertTrue(site._held_destination(self.binding, self.ordinary))
            read.assert_called_once_with(self.selected.selection_path)
        self.assertEqual(self.ordinary.selection_path, Path('/owner/delivery.json'))

    def test_rejects_substituted_destination_or_selector(self):
        from dataclasses import replace
        from uif.handoff_store import digest
        for field, value in [('repository', 'maldous/other'), ('unit', 'other.service'),
                             ('receipt_root', Path('/other')), ('entry_path', Path('/other/launch.py')),
                             ('selection_path', self.ordinary.selection_path)]:
            self.binding.destination = replace(self.selected, **{field: value})
            with self.subTest(field=field), self.assertRaisesRegex(Hold, 'probe_destination'):
                site._held_destination(self.binding, self.ordinary)
        self.binding.destination = self.selected
        for field, value in [('stage', '/other'), ('mode', 'test'), ('unit', 'other.service'),
                             ('release_sha256', 'c'*64), ('schema', 'other')]:
            row = dict(self.record, **{field: value})
            self.binding.row['selection_sha256'] = digest(row)
            with self.subTest(field=field), patch.object(site, 'protected_record', return_value=row), \
                    self.assertRaisesRegex(Hold, 'probe_selection'):
                site._held_destination(self.binding, self.ordinary)
        with patch.object(site, 'protected_record', return_value=self.record), \
                self.assertRaisesRegex(Hold, 'probe_selection'):
            site._held_destination(self.binding, self.ordinary)

    def test_legacy_requires_exact_destination(self):
        self.binding.row['schema'] = 'uif.foo-isolated-readers/1'
        self.assertFalse(site._held_destination(self.binding, self.ordinary))
        self.binding.destination = self.ordinary
        self.assertTrue(site._held_destination(self.binding, self.ordinary))
