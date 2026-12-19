"""Receiver census checks use the production channel parser."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tools.delivery import read_foo_bootstrap_receivers as reader
from tools.delivery.read_foo_bootstrap_receivers import _empty
from uif.handoff_store import digest, Hold
from uif.stokowski_foo_isolation_service_owner import ServiceState


class ReceiverTests(TestCase):
    def setUp(self):
        units = {r: r+'.service' for r in reader.ROLES}
        self.states = {unit: ServiceState(unit, str(i)*32, 'active', 'running', i,
                       '/system.slice/'+unit, (i,), '', ()) for i,unit in enumerate(units.values(), 2)}
        self.holder = reader.ControlProcessIdentity(90909, 'f'*32)
        self.owned = True
        installation = 'a'*64
        common = dict(native_unit='native.service', installation_sha256=installation, release_sha256='b'*64)
        self.install = dict(common, input_root='/input', install_root='/install', probe_root='/pr',
            preparation_root='/prep', evidence_root='/evid', fence_root='/fence',
            destination=dict(receipt_root='/receipts'), socket='/installer',
            probe_profile_path='/p', probe_profile_sha256='c'*64)
        custody = dict(common, journal_root='/freeze', socket='/custody')
        probe = dict(owner_unit=units['probe'], peer_unit='native.service', receipt_root='/pr',
                     input_root='/input', install_root='/install', destination=self.install['destination'],
                     socket='/probe')
        accounting = dict(unit=units['accounting'], destination_unit='native.service', socket='/accounting')
        args = {'--custody-profile': (Path('/c'),digest(custody),custody),
                '--profile': (Path('/p'),'c'*64,probe), '--enrollment': (None,None,accounting),
                '--stream': (None,None,dict(ingest='/ingest'))}
        self.rows = [f'u_str LISTEN 0 8 /{r} {self.states[u].pid} * 0' for r,u in units.items()]
        self.rows.extend(['u_str LISTEN 0 8 /ingest 7 * 0', 'u_str ESTAB 0 0 * 8 * 9',
                          'u_str ESTAB 0 0 /run/systemd/journal/stdout 9 * 8'])
        self.fds = {2:{'2','7'}, 3:{'3','8'}, 4:{'4'}, 5:{'5'}}
        roots = reader._roots(self.install,custody)
        self.enterContext(patch.multiple(reader, _validate_control=lambda *a: True,
            protected_record=lambda p:self.install,
            bind_control_systemd_identity=lambda unit: lambda:self.holder,
            _pair=lambda **kw: (('retirement',(1,1)),(Path('/install/installer.lock'),(1,2))),
            _owns_pair=lambda *a:self.owned,
            _selected_installer=lambda *a:reader.ControlProcessIdentity(4,'4'*32),
            _argument=lambda state,opt:args[opt], _read_unit=self.states.__getitem__,
            _fd_set=self.fds.__getitem__,
            _empty=lambda key,path,lock:(1,list(roots).index(key),3)))
        self.enterContext(patch.object(reader.subprocess,'check_output',
            side_effect=lambda *a, **kw:'\n'.join(self.rows).encode()))
        self.read = reader.bind_foo_bootstrap_receivers(enrollment_path=Path('/enrollment'),
            enrollment_sha256='f'*64,binding=SimpleNamespace(units=['native.service']),
            intent=SimpleNamespace(installation_sha256=installation),projects=('UIF',),role_units=units,
            installer_profile_path=Path('/i'),installer_profile_sha256=digest(self.install),
            custody_profile_path=Path('/c'),custody_profile_sha256=digest(custody),
            holder_identity=self.holder,holder_unit='hold.service',retirement_path=Path('/r'),
            retirement_sha256='e'*64)

    def test_exact_repeated_local_census(self):
        evidence = self.read()
        self.assertTrue(evidence['local_only'])
        self.assertEqual(len(evidence['roots']),8)
        self.assertEqual(set(evidence['channels']),set(reader.ROLES))

    def test_queued_or_missing_endpoint(self):
        self.rows[0] = self.rows[0].replace('LISTEN 0','LISTEN 1')
        with self.assertRaisesRegex(Hold,'backlog'):
            self.read()
        self.rows[0] = self.rows[0].replace('LISTEN 1','LISTEN 0').replace('/accounting','/other')
        with self.assertRaisesRegex(Hold,'listeners'):
            self.read()

    def test_unknown_peer_or_unmatched_inode(self):
        self.rows[-1] = self.rows[-1].replace('/run/systemd/journal/stdout','/other')
        with self.assertRaisesRegex(Hold,'peer'):
            self.read()
        self.fds[2].add('1234')
        with self.assertRaisesRegex(Hold,'receiver_fd'):
            self.read()

    def test_lost_lock_refuses(self):
        self.owned = False
        with self.assertRaisesRegex(Hold,'holder'):
            self.read()

    def test_alias_and_unexpected_request_refused(self):
        with self.assertRaisesRegex(Hold,'alias'):
            reader._roots(self.install,dict(journal_root='/install/also'))
        with patch.object(reader.os,'listdir',return_value=['queued']),self.assertRaisesRegex(Hold,'pending'):
            _empty('probe_root',Path('/usr'),None)
