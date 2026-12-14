import json
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools.delivery.read_foo_accounting_repair import bind_accounting_repair
from uif.handoff_store import Hold, digest, require, wire


@dataclass
class Prior:
    receipts: dict = field(default_factory=lambda: {'terminal': '9' * 64})
    def verify(self): return True


@dataclass
class Group:
    units: dict


@dataclass
class Cold:
    directory: Path
    folder: Path
    pins: dict
    live: dict
    group: Group
    phase: str = 'native'
    passed: bool = True
    consumed: bool = True
    qualified: bool = False
    correction: object = field(default_factory=Prior)
    parked: dict = field(default_factory=dict)
    accounting_correction: object = None
    coverage_calls: list = field(default_factory=list)
    def coverage(self):
        self.coverage_calls.append(dict(self.live))
        expected = (62, 63) if getattr(self, 'feed_correction', None) else (52, 53)
        return self.live['accounting'][0] == 51 and (self.live['feed'][0], self.live['probe'][0]) == expected


class AccountingRepairReader(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = root / 'releases' / 'op'; self.directory.mkdir(parents=True)
        self.cold_folder = root / 'releases' / 'cold'; self.cold_folder.mkdir()
        self.folder = root / 'releases' / 'accounting'; self.folder.mkdir()
        self.live = {'native': [40, 'd'*32], 'accounting': [10, 'a'*32],
                     'feed': [20, 'b'*32], 'probe': [30, 'c'*32]}
        self.cold = Cold(self.directory, self.cold_folder, {'registered': '8'*64}, dict(self.live),
                         Group({role: role + '.service' for role in ('accounting','feed','probe')}))
        self.launcher = root / 'commissioned' / 'tools' / 'delivery' / 'run_foo_effect_observer.py'
        forward = root / 'op' / 'forward' / 'src' / 'uif'
        self.payloads = {}
        old = b'import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))\n'
        # Preserve valid Python while spelling the exact enrolled forward/src root.
        new = ("import sys\nfrom pathlib import Path\nsys.path.insert(0, " + repr(str(forward.parent)) + ")\n").encode()
        artifact = root / 'staged-launcher'; self.payloads[str(artifact)] = old
        self.payloads[str(self.launcher)] = new
        self.files = {'shared-launcher': {'target': str(self.launcher),
            'before': sha256(old).hexdigest(), 'after': sha256(new).hexdigest(), 'custody': {}}}
        members = {str(self.launcher): {'forward': {'artifact': {'path': str(artifact), 'sha256': self.files['shared-launcher']['before']}, 'custody': {}}}}
        for name, char in zip(('stokowski_foo_accounting_owner.py','stokowski_foo_effect_feed.py'), 'ef'):
            target, staged = forward / name, root / ('staged-' + name)
            raw = (name + '\n').encode(); self.payloads[str(target)] = self.payloads[str(staged)] = raw
            members[str(target)] = {'forward': {'artifact': {'path': str(staged), 'sha256': sha256(raw).hexdigest()}, 'custody': {}}}
        self.manifest = {'members': members, 'directions': {'forward': {'roles': {
            'accounting': {'launcher': str(self.launcher)}, 'feed': {'launcher': str(self.launcher)}}}}}
        self.payloads['/manifest'] = self.manifest
        self.approval = {'schema': 'uif.foo-accounting-group-repair/1', 'authorization': 'ok',
            'operation': 'op', 'registered': '8'*64, 'probe_correction': '9'*64,
            'previous': dict(self.live), 'images': self.files, 'order': ['accounting','feed','probe'],
            'manifest_sha256': '7'*64}
        self.pin = digest(self.approval); self._chain()
        self.enterContext(patch('tools.delivery.read_foo_accounting_repair.protected_record',
                                side_effect=lambda p: json.loads(Path(p).read_bytes())))
        self.enterContext(patch('tools.delivery.read_foo_accounting_repair._json', side_effect=lambda x: x))
        self.enterContext(patch('tools.delivery.read_foo_accounting_repair._read', side_effect=self._read))

    def _read(self, path, expected, custody=None):
        value = self.payloads[str(path)]
        if isinstance(value, bytes): require(sha256(value).hexdigest() == expected, 'test_digest')
        return value
    def _put(self, name, value): (self.folder / (name + '.json')).write_bytes(wire(value))
    def _chain(self):
        r = {'approval': self.pin}; self._put('approval', self.approval)
        roles = ('accounting','feed','probe'); units = {x:self.cold.group.units[x] for x in roles}
        prev = {x:self.live[x] for x in roles}
        stop = {'approval':self.pin,'initiator':'accounting','units':units,'previous':prev}; self._put('stop',stop); r['stop']=digest(stop)
        stopped={'action':r['stop'],'exits':{x:[prev[x][1],'inactive','dead'] for x in roles}}
        self._put('stopped',stopped); r['stopped']=digest(stopped)
        placement={'approval':self.pin,'images':self.files}; self._put('placement',placement); r['placement']=digest(placement)
        placed={'action':r['placement'],'images':digest(self.files)};self._put('placed',placed);r['placed']=digest(placed)
        live=dict(self.live)
        for role,pid,char in zip(roles,(51,52,53),'ef0'):
            start={'approval':self.pin,'role':role,'unit':units[role],'previous':prev[role],'receipts':digest(r)}
            self._put('start-'+role,start);r['start-'+role]=digest(start)
            owner=[pid,char*32]; began={'action':r['start-'+role],'owner':owner}
            self._put('started-'+role,began);r['started-'+role]=digest(began);live[role]=owner
        self.terminal={'approval':self.pin,'registered':'8'*64,'probe_correction':'9'*64,
            'processes':live,'receipts':digest(r),'images':digest(self.files)}
        self._put('terminal',self.terminal)

    def bind(self):
        return bind_accounting_repair(self.cold, folder=self.folder, approval_pin=self.pin,
            terminal_pin=digest(self.terminal), manifest_path='/manifest', manifest_sha256='7'*64)

    def test_rehydrates_latest_projection_before_coverage_without_pid_read(self):
        self.assertIs(self.bind(), self.cold)
        self.assertEqual(self.cold.live['native'], self.live['native'])
        self.assertEqual(self.cold.coverage_calls, [self.cold.live])
        self.assertTrue(self.cold.accounting_correction.verify())

    def test_refuses_image_receipt_or_manifest_drift_and_never_projects_partial_state(self):
        self.payloads[str(self.launcher)] = b'drift\n'
        with self.assertRaises(Hold): self.bind()
        self.assertIsNone(self.cold.accounting_correction); self.assertEqual(self.cold.live, self.live)
        self.payloads[str(self.launcher)] = ("import sys\nfrom pathlib import Path\nsys.path.insert(0, " + repr(str(self.directory.parent.parent / 'op' / 'forward' / 'src')) + ")\n").encode()
        with self.assertRaises(Hold): bind_accounting_repair(self.cold, folder=self.folder, approval_pin='0'*64,
            terminal_pin=digest(self.terminal), manifest_path='/manifest', manifest_sha256='7'*64)

    def test_refuses_replay_and_late_receipt(self):
        self.bind()
        with self.assertRaises(Hold): self.bind()
        (self.folder/'late.json').write_bytes(wire({}))
        with self.assertRaises(Hold): self.cold.accounting_correction.verify()

    def test_refuse_repin_to_other_launcher_content(self):
        raw = self.payloads[str(self.launcher)] + b'other_change = True\n'
        self.payloads[str(self.launcher)] = raw
        self.files['shared-launcher']['after'] = sha256(raw).hexdigest()
        self.pin = digest(self.approval)
        self._chain()
        with self.assertRaisesRegex(Hold, 'foo_accounting_repair_import_root'):
            self.bind()
        self.assertFalse(self.cold.coverage_calls)

    def test_refuse_stale_live_projection(self):
        self.bind()
        self.cold.live['native'] = [55, 'f'*32]
        with self.assertRaises(Hold):
            self.cold.accounting_correction.verify()
