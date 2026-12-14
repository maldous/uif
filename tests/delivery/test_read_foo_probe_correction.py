import json
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from tools.delivery.read_foo_probe_correction import bind_probe_correction
from uif.handoff_store import Hold, digest, require, wire


@dataclass
class Group:
    units: dict


@dataclass
class Cold:
    directory: Path
    folder: Path
    approval: dict
    pins: dict
    live: dict
    group: Group
    phase: str = 'native'
    passed: bool = True
    consumed: bool = True
    qualified: bool = False
    correction: object = None
    parked: dict = field(default_factory=dict)
    observed: list = field(default_factory=list)

    def coverage(self):
        self.observed.append(dict(self.live))
        expected = (71, 72) if getattr(self, 'accounting_correction', None) else (50, 60)
        return (self.phase == 'native' and not self.parked
                and (self.live['feed'][0], self.live['probe'][0]) == expected)


class ProbeCorrectionReadTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = root / 'releases' / 'operation'
        self.directory.mkdir(parents=True)
        self.cold_folder = root / 'releases' / 'cold'
        self.cold_folder.mkdir()
        self.folder = root / 'releases' / 'probe-correction'
        self.folder.mkdir()
        self.live = {'accounting': [10, 'a' * 32], 'feed': [20, 'b' * 32],
                     'probe': [30, 'c' * 32], 'native': [40, 'd' * 32]}
        self.cold = Cold(self.directory, self.cold_folder,
            {'repair_sha256': '9' * 64}, {'registered': '8' * 64}, dict(self.live),
            Group({'feed': 'feed.service', 'probe': 'probe.service'}))
        target_root = root / 'operation' / 'forward' / 'src' / 'uif'
        self.files = {}
        self.payloads = {}
        members = {}
        for index, name in enumerate(('stokowski_foo_independent_probe_service.py',
                                      'stokowski_foo_probe_site.py')):
            target = target_root / name
            artifact = root / ('preimage-' + str(index))
            self.payloads[str(artifact)] = b'old = 1\n'
            self.payloads[str(target)] = b'new = 2\n'
            before = sha256(self.payloads[str(artifact)]).hexdigest()
            after = sha256(self.payloads[str(target)]).hexdigest()
            self.files[name] = dict(target=str(target), before=before, after=after, custody={})
            members[str(target)] = {'forward': {'artifact': {'sha256': before, 'path': str(artifact)},
                                                'custody': {}}}
        self.manifest = {'members': members}
        self.payloads['/manifest'] = self.manifest
        self.approval = dict(operation='operation', schema='uif.foo-probe-correction/1', authorization='test',
            registered='8' * 64, repair='9' * 64, images=self.files, order=['feed', 'probe'],
            previous=dict(self.live))
        self.approval_pin = digest(self.approval)
        self._write_chain()
        self.enterContext(patch('tools.delivery.read_foo_probe_correction.protected_record',
            side_effect=lambda path: json.loads(path.read_bytes())))
        self.enterContext(patch('tools.delivery.read_foo_probe_correction._json', side_effect=lambda value: value))
        self.enterContext(patch('tools.delivery.read_foo_probe_correction._read',
            side_effect=lambda path, expected, custody=None: self._read(path, expected)))

    def _read(self, path, expected):
        value = self.payloads[str(path)]
        if isinstance(value, bytes):
            require(sha256(value).hexdigest() == expected, 'test_read_changed')
        return value

    def _put(self, name, value):
        (self.folder / (name + '.json')).write_bytes(wire(value))

    def _write_chain(self):
        receipts = {'approval': self.approval_pin}
        self._put('approval', self.approval)
        previous = {role: self.live[role] for role in ('feed', 'probe')}
        units = {role: self.cold.group.units[role] for role in ('feed', 'probe')}
        stop = dict(approval=self.approval_pin, units=units, previous=previous)
        self._put('stop', stop)
        receipts['stop'] = digest(stop)
        stopped = dict(action=receipts['stop'], exits={'feed': ['b' * 32, 'inactive', 'dead'],
                                                        'probe': ['c' * 32, 'inactive', 'dead']})
        self._put('stopped', stopped)
        receipts['stopped'] = digest(stopped)
        placement = dict(approval=self.approval_pin, images=self.files)
        self._put('placement', placement)
        receipts['placement'] = digest(placement)
        placed = dict(action=receipts['placement'], images=digest(self.files))
        self._put('placed', placed)
        receipts['placed'] = digest(placed)
        live = dict(self.live)
        for role, owner in (('feed', [50, 'e' * 32]), ('probe', [60, 'f' * 32])):
            start = dict(approval=self.approval_pin, role=role, unit=units[role], previous=previous[role],
                         receipts=digest(receipts))
            self._put('start-' + role, start)
            receipts['start-' + role] = digest(start)
            started = dict(action=receipts['start-' + role], owner=owner)
            self._put('started-' + role, started)
            receipts['started-' + role] = digest(started)
            live[role] = owner
        self.terminal = dict(approval=self.approval_pin, registered='8' * 64, processes=live,
                             receipts=digest(receipts), images=digest(self.files))
        self._put('terminal', self.terminal)

    def bind(self):
        return bind_probe_correction(self.cold, folder=self.folder, approval_pin=self.approval_pin,
            terminal_pin=digest(self.terminal), manifest_path='/manifest', manifest_sha256='7' * 64)

    def test_reconstructs_completed_pair_before_coverage(self):
        result = self.bind()
        self.assertIs(result, self.cold)
        self.assertEqual(self.cold.live['feed'], [50, 'e' * 32])
        self.assertEqual(self.cold.live['probe'], [60, 'f' * 32])
        self.assertFalse(self.cold.parked)
        self.assertEqual(self.cold.correction.receipts['terminal'], digest(self.terminal))
        self.assertEqual(self.cold.observed, [self.cold.live])

    def test_refuses_terminal_or_placed_image_drift(self):
        with self.assertRaises(Hold):
            bind_probe_correction(self.cold, folder=self.folder, approval_pin=self.approval_pin,
                terminal_pin='0' * 64, manifest_path='/manifest', manifest_sha256='7' * 64)
        self.payloads[self.files['stokowski_foo_probe_site.py']['target']] = b'drift = 3\n'
        with self.assertRaises(Hold):
            self.bind()
        self.assertIsNone(self.cold.correction)
        self.assertEqual(self.cold.live, self.live)

    def test_refuses_replay_or_receipt_ambiguity(self):
        (self.folder / 'extra.json').write_bytes(wire({}))
        with self.assertRaises(Hold):
            self.bind()
        (self.folder / 'extra.json').unlink()
        self.bind()
        with self.assertRaises(Hold):
            self.bind()

    def test_refuses_late_unclassified_receipt(self):
        self.bind()
        (self.folder / 'late.json').write_bytes(wire({}))
        with self.assertRaises(Hold):
            self.cold.correction.verify()

    def test_linked_terminal_precedes_first_live_check(self):
        from types import SimpleNamespace
        linked = dict(folder=self.folder.parent / 'linked', approval_pin='1' * 64, terminal_pin='2' * 64)
        def attach(cold, **kwargs):
            self.assertEqual(kwargs, dict(linked, manifest_path=Path('/manifest'), manifest_sha256='7' * 64))
            self.assertFalse(cold.observed)
            self.assertEqual(cold.live, self.terminal['processes'])
            self.assertTrue(cold.correction.verify())
            cold.accounting_correction = SimpleNamespace(receipts={'terminal': linked['terminal_pin']},
                                                         verify=lambda: True)
            cold.live.update(accounting=[70, '1'*32], feed=[71, '2'*32], probe=[72, '3'*32])
            return cold
        with patch('tools.delivery.read_foo_accounting_repair.bind_accounting_repair', side_effect=attach):
            bind_probe_correction(self.cold, folder=self.folder, approval_pin=self.approval_pin,
                terminal_pin=digest(self.terminal), manifest_path='/manifest', manifest_sha256='7' * 64,
                accounting_repair=linked)
        self.assertEqual(self.cold.observed, [self.cold.live])
        self.assertEqual(self.cold.live['accounting'][0], 70)

    def test_rejects_unpinned_linked_terminal_and_restores_original_cohort(self):
        with self.assertRaisesRegex(Hold, 'foo_cold_accounting_scope'):
            bind_probe_correction(self.cold, folder=self.folder, approval_pin=self.approval_pin,
                terminal_pin=digest(self.terminal), manifest_path='/manifest', manifest_sha256='7' * 64,
                accounting_repair={'terminal_pin': '2' * 64})
        self.assertIsNone(self.cold.correction)
        self.assertIsNone(self.cold.accounting_correction)
        self.assertEqual(self.cold.live, self.live)
        self.assertFalse(self.cold.observed)
