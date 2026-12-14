from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from tools.delivery import repair_foo_accounting_group as m
from uif.handoff_store import Hold, digest, wire


@dataclass
class PriorCorrection:
    receipts: dict = field(default_factory=lambda: {'terminal': 'a' * 64})

    def verify(self):
        return True


@dataclass
class Group:
    units: dict


@dataclass
class Cold:
    folder: Path
    directory: Path
    group: Group
    live: dict
    pins: dict = field(default_factory=lambda: {'registered': 'b' * 64})
    phase: str = 'native'
    passed: bool = True
    consumed: bool = True
    qualified: bool = False
    correction: object = field(default_factory=PriorCorrection)
    parked: dict = field(default_factory=dict)
    accounting_correction: object = None
    probe_started: Event = field(default_factory=Event)
    terminal_sha256: object = None

    def _guard(self):
        return self.accounting_correction is None or self.accounting_correction.verify()


class AccountingGroupRepairTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        cold_folder, folder = root / 'cold', root / 'accounting-repair'
        cold_folder.mkdir()
        directory = root / 'operation'
        directory.mkdir()
        units = {role: role + '.service' for role in m.TRIO}
        live = {'accounting': [1, '1' * 32], 'feed': [2, '2' * 32],
                'probe': [3, '3' * 32], 'native': [4, '4' * 32]}
        self.cold = Cold(cold_folder, directory, Group(units), dict(live))
        self.target = str(root / 'shared-launcher.py')
        self.before, self.payload = b'old = 1\n', b'new = 2\n'
        self.current = self.before
        self.files = {'shared-launcher': dict(target=self.target, before=sha256(self.before).hexdigest(),
                                               after=sha256(self.payload).hexdigest(), custody={})}
        self.approval = dict(schema='uif.foo-accounting-group-repair/1', authorization='approved',
            operation='operation', registered='b' * 64, probe_correction='a' * 64,
            previous=dict(live), images=self.files, order=list(m.TRIO))
        self.calls, self.started = [], set()
        def read(unit):
            role = unit.split('.')[0]
            old = live[role]
            if role in self.started:
                pid = old[0] + 20
                return SimpleNamespace(unit=unit, pid=pid, invocation=f'{pid:032x}', processes=(pid,),
                    active='active', sub='running', job='')
            if self.calls and self.calls[0] == ('stop', 'accounting.service'):
                return SimpleNamespace(unit=unit, pid=0, invocation=old[1], processes=(),
                    active='inactive', sub='dead', job='')
            return SimpleNamespace(unit=unit, pid=old[0], invocation=old[1], processes=(old[0],),
                active='active', sub='running', job='')
        self.read = read
        self.args = dict(payloads={'shared-launcher': self.payload}, ready=lambda: True,
            check_scope=lambda: True, qualify=lambda _: True, wait_ready=lambda *_: True,
            read=read, stop=lambda unit: self.calls.append(('stop', unit)),
            start=lambda unit: (self.calls.append(('start', unit)), self.started.add(unit.split('.')[0])))
        self.enterContext(patch.object(m, '_read', side_effect=self._read))
        self.enterContext(patch.object(m, '_write', side_effect=self._write))
        self.enterContext(patch.object(m, 'protected_record', side_effect=self._record))
        self.enterContext(patch.object(m, '_put', side_effect=self._put))
        self.repair = m.AccountingGroupRepair(self.cold, folder, self.approval, digest(self.approval), self.files)

    def _read(self, path, expected, custody):
        value = self.current
        m.require(sha256(value).hexdigest() == expected, 'test_image_changed')
        return value

    def _write(self, path, payload, custody):
        self.current = payload

    def _record(self, path):
        import json
        return json.loads(Path(path).read_bytes())

    def _put(self, folder, name, row, before_publish):
        temp = folder / ('.owner-repair-' + 'b' * 32)
        temp.write_bytes(wire(row))
        self.assertTrue(before_publish())
        temp.rename(folder / (name + '.json'))

    def test_repairs_exact_trio_and_preserves_prior_correction(self):
        self.repair.run(**self.args)
        self.assertEqual(self.calls, [('stop', 'accounting.service'), ('start', 'accounting.service'),
                                      ('start', 'feed.service'), ('start', 'probe.service')])
        self.assertEqual(self.cold.parked, {})
        self.assertIs(self.cold.accounting_correction, self.repair)
        self.assertEqual(self.cold.correction.receipts['terminal'], 'a' * 64)
        self.assertEqual(self.cold.terminal_sha256, self.repair.receipts['terminal'])
        self.assertTrue(self.cold.probe_started.is_set())
        members = {self.target: dict(sha256=self.files['shared-launcher']['before'], custody={})}
        self.assertEqual(self.repair.project(members)[self.target]['sha256'],
                         self.files['shared-launcher']['after'])

    def test_lost_start_is_never_reissued(self):
        start = Mock(side_effect=TimeoutError)
        self.args['start'] = start
        with self.assertRaises(TimeoutError):
            self.repair.run(**self.args)
        self.assertTrue((self.repair.folder / 'start-accounting.json').exists())
        with self.assertRaises(Hold):
            self.repair.run(**self.args)
        start.assert_called_once_with('accounting.service')

    def test_requires_prior_correction_and_exact_single_image(self):
        self.cold.correction = None
        with self.assertRaises(Hold):
            m.AccountingGroupRepair(self.cold, self.repair.folder, self.approval,
                                    digest(self.approval), self.files)
        self.cold.correction = PriorCorrection()
        files = dict(self.files, another=dict(self.files['shared-launcher']))
        changed = dict(self.approval, images=files)
        with self.assertRaises(Hold):
            m.AccountingGroupRepair(self.cold, self.repair.folder, changed, digest(changed), files)

    def test_refuses_late_unclassified_receipt(self):
        self.repair.run(**self.args)
        (self.repair.folder / 'late.json').write_bytes(wire({}))
        with self.assertRaises(Hold):
            self.repair.verify()
