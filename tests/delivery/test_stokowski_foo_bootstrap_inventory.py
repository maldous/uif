import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest, wire
from uif import stokowski_foo_bootstrap_inventory as inventory


class BootstrapInventoryTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name)
        self.roots = {k: base / k for k in inventory._ROOTS}
        for path in self.roots.values():
            path.mkdir()
        self.workspace = base / 'workspace'
        self.markers = self.workspace / 'UIF-1/.git/uif-original-effects'
        self.markers.mkdir(parents=True)
        self.fences = ('1'*64, '2'*64)
        self.file = self.markers / 'original'
        self.file.write_bytes(wire({'fence': self.fences[0]}))

    def read(self):
        return inventory.measure_inventory(self.roots, self.workspace, self.fences)

    def test_all_fences_are_retained_and_marker_drift_is_visible(self):
        before = self.read()
        self.assertEqual(self.read(), before)
        self.assertEqual(tuple(dict(before[1])), self.fences)
        self.file.unlink()
        after = self.read()
        self.assertEqual(before[0], after[0])
        self.assertNotEqual(before[1], after[1])
        (self.roots['publisher'] / 'intent').write_bytes(b'original')
        self.assertNotEqual(after[0], self.read()[0])

    def test_links_missing_roots_and_duplicate_marker_locations_fail(self):
        link = self.roots['native'] / 'substitution'
        link.symlink_to(self.file)
        with self.assertRaises(Hold):
            self.read()
        link.unlink()
        os.link(self.file, link)
        with self.assertRaises(Hold):
            self.read()
        link.unlink()
        second = self.workspace / 'UIF-2/.git/uif-original-effects'
        second.mkdir(parents=True)
        (second / 'other').write_bytes(self.file.read_bytes())
        with self.assertRaisesRegex(Hold, 'duplicate'):
            self.read()
        del self.roots['native']
        with self.assertRaisesRegex(Hold, 'scope'):
            self.read()

    def test_bound_reader_rechecks_real_roster_and_exclusion(self):
        doc = dict(schema='uif.foo-bootstrap-inventory/1', installation_sha256='4'*64,
                   operation_sha256='5'*64, roots={k: str(v) for k, v in self.roots.items()},
                   workspace_root=str(self.workspace))
        claims = tuple((f, '3'*64) for f in self.fences)
        with patch.object(inventory.os, 'getresuid', return_value=(0, 0, 0)), \
                patch.object(inventory, 'protected_record', return_value=doc):
            observations = iter([claims, claims, claims, claims[:1]])
            observe = inventory.bind_bootstrap_inventory(path=Path('/enrolled'), pin=digest(doc),
                installation_sha256='4'*64, operation_sha256='5'*64,
                read_authority=lambda: next(observations), verify_installer_exclusion=lambda: True)
            self.assertEqual(observe(), self.read())
            with self.assertRaisesRegex(Hold, 'changed'):
                observe()

    def test_bootstrap_owner_uses_only_the_pinned_operation_ports(self):
        from types import SimpleNamespace
        from tools.delivery import run_foo_install_owner as entry
        args = dict(reservation_path=Path('/owner/bootstrap.json'), reservation_sha256='a'*64,
                    intent=SimpleNamespace(installation_sha256='1'*64, operation_sha256='2'*64),
                    verify_installer_exclusion=lambda: True)
        with patch.object(inventory, 'bootstrap_reservation_ports') as ports, \
                patch.object(entry, 'bind_coupled_owner') as owner:
            with self.assertRaisesRegex(Hold, 'override'):
                entry.bind_bootstrap_owner(**args, authority={})
            ports.assert_not_called()
            with self.assertRaisesRegex(Hold, 'bootstrap_stop'):
                entry.bind_bootstrap_owner(**args)
            self.assertIs(entry.bind_bootstrap_owner(**args, resume_recovery_original_sha256='b'*64),
                          owner.return_value)
            self.assertEqual(ports.call_args.kwargs['operation_sha256'], '2'*64)
            self.assertIs(owner.call_args.kwargs['authority'], ports.return_value)

    def test_cross_directory_or_reused_inputs_fail_before_observation(self):
        for path in ('/owner/reservations.json', '/outside/authority.json'):
            doc = dict(schema='uif.foo-bootstrap-reservations/1', installation_sha256='4'*64,
                operation_sha256='5'*64, authority={'path': path, 'sha256': '6'*64},
                inventory={}, journal={}, custody={})
            with patch.object(inventory.os, 'getresuid', return_value=(0, 0, 0)), \
                    patch.object(inventory, 'protected_record', return_value=doc), \
                    self.assertRaisesRegex(Hold, 'port_path'):
                inventory.bootstrap_reservation_ports(enrollment_path=Path('/owner/reservations.json'),
                    enrollment_sha256=digest(doc), installation_sha256='4'*64,
                    operation_sha256='5'*64, verify_installer_exclusion=lambda: True)

    def test_stop_and_rollback_use_the_enrolled_native_and_real_reader(self):
        from types import SimpleNamespace
        from tools.delivery import run_foo_install_owner as entry
        from uif import stokowski_foo_coupled_isolation as coupled
        from uif import stokowski_foo_isolation_stop_owner as controller
        from uif.stokowski_cloudflare import remote_authority
        profile = dict(native_unit='native.service', directions={'forward': {}, 'rollback': {}},
                       projects=['UIF'])
        role = SimpleNamespace(binding=SimpleNamespace(units=('native.service',), barrier=object()))
        args = dict(reservation_path=Path('/owner/reservations'), reservation_sha256='1'*64,
            stop_enrollment_path=Path('/owner/stop'), stop_enrollment_sha256=digest(profile),
            intent=SimpleNamespace(installation_sha256='2'*64, operation_sha256='3'*64),
            manifest_sha256='4'*64, operation_directory=Path('/original'),
            forward_owners=role, rollback_owners=role, projects=('UIF',),
            observe_start=lambda: None, verify_installer_exclusion=lambda: True,
            verify_persistent_exclusion=lambda: True)
        with patch.object(remote_authority, 'protected_record', return_value=profile), \
                patch.object(inventory, 'bootstrap_reservation_ports', return_value={}), \
                patch.object(coupled, 'bind_installer_reservations') as reservations, \
                patch.object(controller, 'bind_foo_isolation_stop_owner') as stop, \
                patch.object(entry, 'bind_coupled_owner') as owner:
            entry.bind_bootstrap_owner(**args)
            self.assertIs(stop.call_args.kwargs['read_reservations'], reservations.return_value)
            self.assertIs(owner.call_args.kwargs['stop'], stop.return_value.stop)
            self.assertIs(owner.call_args.kwargs['observe_stop'], stop.return_value.observe_stop)
            for key in ('stop', 'observe_stop', 'controller'):
                with self.assertRaisesRegex(Hold, 'override'):
                    entry.bind_bootstrap_owner(**args, **{key: lambda: None})
            del profile['directions']['rollback']
            with self.assertRaisesRegex(Hold, 'bootstrap_stop'):
                entry.bind_bootstrap_owner(**dict(args, stop_enrollment_sha256=digest(profile)))
