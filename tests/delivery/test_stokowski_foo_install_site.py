"""Synthetic profile and composition checks; no host effects."""
import asyncio
from contextlib import nullcontext
from dataclasses import replace
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from uif.stokowski_foo_install_site import InstallSiteBindings, bind_foo_install_site


class InstallSite(TestCase):
    def setUp(self):
        self.path = Path('/synthetic/site')
        self.config = SimpleNamespace(installation_sha256='a'*64, release_sha256='b'*64,
            control_unit='control.service', native_workspace_endpoint=OwnerEndpoint(Path('/native/socket'), 1001),
            publisher_endpoint=OwnerEndpoint(Path('/publisher/socket'), 0),
            control_endpoint=OwnerEndpoint(Path('/control/socket'), 1002))
        enrollment = {'schema': 'synthetic-enrollment'}
        self.row = row = dict(schema='uif.foo-install-site/1', installation_sha256='a'*64,
            release_sha256='b'*64, installer_unit='installer.service', native_unit='native.service',
            native_gid=1001, socket='/installer/socket', input_root='/input', preparation_root='/preparation',
            install_root='/install', probe_root='/probe', evidence_root='/evidence', fence_root='/fence',
            publisher_enrollment_sha256='c'*64, install_enrollment_path='/enrollment',
            install_enrollment_sha256=digest(enrollment), probe_enrollment_sha256='d'*64,
            probe_profile_path='/probe-profile', probe_profile_sha256='',
            destination=dict(repository='maldous/uif', unit='native.service', selection_path='/selection',
                receipt_root='/receipts', entry_path='/entry'))
        self.probe = probe = {k: row[k] for k in ('destination', 'input_root', 'install_root',
            'publisher_enrollment_sha256', 'install_enrollment_sha256', 'probe_enrollment_sha256')}
        probe.update(schema='uif.foo-independent-probe-site/1', receipt_root='/probe',
            peer_unit='native.service', peer_uid=1001, owner_unit='probe.service',
            journal_root='/probe-journal', health_root='/health')
        row['probe_profile_sha256'] = digest(probe)
        self.records = {self.path: row, Path('/probe-profile'): probe, Path('/enrollment'): enrollment}
        self.enterContext(patch('uif.stokowski_foo_install_site.protected_record',
                                side_effect=lambda p: self.records[p]))
        self.enterContext(patch('uif.stokowski_foo_install_site._trigger_enrollment',
                                return_value={'installer_unit': 'installer.service'}))
        self.enterContext(patch('uif.stokowski_cloudflare.native_composition._handoff_directory',
                                side_effect=lambda *a: nullcontext(43)))
        self.enterContext(patch('uif.stokowski_cloudflare.ordinary_provisioning._protected_directory',
                                side_effect=lambda *a: nullcontext(42)))

    def bind(self, **kw):
        return bind_foo_install_site(config=self.config, profile_path=self.path,
            profile_sha256=digest(self.row), **kw)

    def cold_site(self, peer):
        import os
        module = 'uif.stokowski_foo_install_site.'
        self.enterContext(patch(module+'os.getresuid', return_value=(0,0,0)))
        self.enterContext(patch(module+'os.fstat',return_value=SimpleNamespace(st_dev=1,st_ino=2)))
        self.enterContext(patch(module+'bind_protected_probe_original_reader',return_value=Mock()))
        owners={'installer.service':lambda: ControlProcessIdentity(os.getpid(),'1'*32),
                'native.service':peer,
                'probe.service':lambda: ControlProcessIdentity(os.getpid()+2,'3'*32)}
        self.enterContext(patch(module+'bind_control_systemd_identity',side_effect=owners.__getitem__))
        return self.bind(bindings=InstallSiteBindings(Mock(),Mock(),Mock()))

    def test_park_until_native_and_recheck_before_serving(self):
        import os
        owner=ControlProcessIdentity(os.getpid()+1,'2'*32)
        peer=Mock(side_effect=[Hold('foo_admission_control_process'),owner,owner])
        site=self.cold_site(peer)
        peer.assert_not_called()
        module='uif.stokowski_foo_install_site.'
        with patch(module+'run_install_notice_owner') as serve, patch(module+'asyncio.sleep'):
            asyncio.run(site.run(asyncio.Event()))
            self.assertEqual(peer.call_count,3)
            serve.assert_awaited_once()

    def test_no_notice_on_stop_or_unexpected_hold(self):
        peer=Mock(side_effect=Hold('foo_admission_control_process'))
        site=self.cold_site(peer)
        module='uif.stokowski_foo_install_site.'
        stop=asyncio.Event()
        with patch(module+'run_install_notice_owner') as serve, patch(
                module+'asyncio.sleep',side_effect=lambda _:stop.set()):
            asyncio.run(site.run(stop))
            self.assertTrue(stop.is_set())
            peer.side_effect=Hold('different')
            with self.assertRaisesRegex(Hold,'different'):
                asyncio.run(site.run(asyncio.Event()))
            serve.assert_not_awaited()

    def test_check_does_not_import_peers_or_observe_processes(self):
        with patch('uif.stokowski_foo_install_site._bindings', side_effect=AssertionError), patch(
                'uif.stokowski_foo_install_site.bind_control_systemd_identity', side_effect=AssertionError):
            self.assertIsNone(self.bind(check_only=True))

    def test_probe_pin_destination_and_roles_must_agree(self):
        for key, value in (('input_root', '/wrong'), ('install_enrollment_sha256', 'e'*64),
                           ('destination', {**self.row['destination'], 'entry_path': '/wrong'})):
            with self.subTest(key=key):
                saved = self.probe[key]
                self.probe[key] = value
                self.row['probe_profile_sha256'] = digest(self.probe)
                with self.assertRaises(Hold):
                    self.bind(check_only=True)
                self.probe[key] = saved
        self.row['probe_profile_sha256'] = digest(self.probe)
        self.row['preparation_root'] = '/install/private'
        with self.assertRaises(Hold):
            self.bind(check_only=True)

    def test_locator_defers_and_joins_all_ports(self):
        module = 'uif.stokowski_foo_install_site.'
        import os
        processes = {'installer.service': ControlProcessIdentity(os.getpid(), '1'*32),
            'native.service': ControlProcessIdentity(os.getpid()+1, '2'*32),
            'probe.service': ControlProcessIdentity(os.getpid()+2, '3'*32)}
        self.enterContext(patch(module+'bind_control_systemd_identity',
                                side_effect=lambda unit: lambda: processes[unit]))
        self.enterContext(patch(module+'os.getresuid', return_value=(0, 0, 0)))
        self.enterContext(patch(module+'os.fstat', return_value=SimpleNamespace(st_dev=1, st_ino=2)))
        locator = ProbeOriginalLocator('1'*32, 'f'*64)
        proof = object()
        self.enterContext(patch(module+'continuation_fingerprint', return_value=locator.continuation_sha256))
        self.enterContext(patch(module+'bind_protected_probe_original_reader', return_value=lambda l: proof))
        async def ready(l, p):
            self.assertEqual((l, p), (locator, proof))
            return True
        attestation = SimpleNamespace(claim=Mock(), canonical=Mock(), current=Mock(), ready=ready)
        pins = SimpleNamespace(enrollment_path=Path('/enrollment'),
                               enrollment_sha256=self.row['install_enrollment_sha256'])
        deps = InstallSiteBindings(Mock(return_value=attestation), Mock(return_value=('inputs', pins)),
                                   Mock(return_value=Mock()))
        prepare = Mock(return_value=dict(inputs='inputs', verify_release_inputs=Mock(), prepare=Mock(),
            verify_protected_prepared=Mock(), observe_active=Mock()))
        dynamic = Mock(return_value=Mock())
        executed = Mock(return_value='readback')
        execution = Mock(return_value=executed)
        self.enterContext(patch(module+'bind_foo_install_preparation', prepare))
        self.enterContext(patch(module+'bind_dynamic_publish_installer', dynamic))
        self.enterContext(patch(module+'bind_foo_install_execution', execution))
        site = self.bind(bindings=deps)
        deps.prepared.assert_not_called()
        self.assertTrue(asyncio.run(site.ready(locator, proof)))
        deps.prepared.assert_called_once()
        prepare.assert_not_called()
        executed.assert_not_called()
        self.assertEqual(site.execute(locator), 'readback')
        self.assertEqual(deps.attestation.call_args.kwargs['operation'], locator.operation)
        self.assertEqual(deps.attestation.call_args.kwargs['role'], 'installer')
        self.assertEqual(deps.prepared.call_args.kwargs['locator'], locator)
        self.assertIs(dynamic.call_args.kwargs['read_current'], attestation.current)
        self.assertIs(execution.call_args.kwargs['observe_current_claim'], attestation.claim)
        self.assertIs(execution.call_args.kwargs['observe_canonical'], attestation.canonical)
        self.assertIsNone(dynamic.call_args.kwargs['authorize_rollback'](None, None))
        with self.assertRaises(Hold):
            dynamic.call_args.kwargs['rollback'](None, None)
        executed.assert_called_once_with(locator)
        runner = Mock()
        async def run_notice(**kw):
            runner(**kw)
        with patch(module+'run_install_notice_owner', run_notice):
            stop = asyncio.Event()
            asyncio.run(site.run(stop))
        self.assertIs(runner.call_args.kwargs['execute'], site.execute)
        self.assertIs(runner.call_args.kwargs['ready'], site.ready)

    def test_cli_check_never_runs_service(self):
        path = Path(__file__).resolve().parents[2] / 'tools/delivery/run_foo_install_owner.py'
        spec = importlib.util.spec_from_file_location('test_install_cli', path)
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        with patch.object(cli, 'read_foo_normal_owner_configuration', return_value=self.config), patch.object(
                cli, 'bind_foo_install_site', return_value=None) as bind, patch.object(cli.asyncio, 'run') as run:
            cli.main(['--configuration', '/configuration', '--configuration-sha256', 'a'*64,
                      '--profile', '/profile', '--profile-sha256', 'b'*64, '--check'])
        self.assertTrue(bind.call_args.kwargs['check_only'])
        run.assert_not_called()
