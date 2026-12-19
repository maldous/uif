"""Linked scheduling repair using the real preceding receipt reader."""
import json
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tools.delivery import repair_foo_accounting_group as linked
from tools.delivery import repair_foo_feed_schedule as schedule
from tools.delivery.read_foo_accounting_repair import bind_accounting_repair
from uif.handoff_store import Hold, digest, wire


class ScheduleRepairTests(TestCase):
    def setUp(self):
        from test_read_foo_accounting_repair import AccountingRepairReader
        fixture = self.fixture = AccountingRepairReader()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.cold = c = fixture.bind()
        c.terminal_sha256 = digest(fixture.terminal)
        c.probe_started = Event()
        c._guard = lambda: c.accounting_correction.verify()
        self.folder = c.folder.parent / 'schedule'
        self.target = str(c.directory.parent.parent / c.directory.name / 'forward/src/uif' / schedule.MODULE)
        self.raw = b'updated = True'
        self.enterContext(patch.object(schedule, '_read', side_effect=fixture._read))
        self.enterContext(patch.object(schedule, '_json', side_effect=lambda row: row))
        self.enterContext(patch.object(linked, '_read', side_effect=fixture._read))
        self.enterContext(patch.object(linked, 'protected_record',
                                       side_effect=lambda path: json.loads(path.read_bytes())))
        self.enterContext(patch.object(linked, '_write',
            side_effect=lambda path, raw, custody: fixture.payloads.update({str(path): raw})))
        self.enterContext(patch.object(linked, '_put', side_effect=self.put))
        self.enterContext(patch.object(linked, 'sleep'))
        fixture.manifest['members'][self.target]['role'] = 'shared'
        self.files = schedule.images(c, manifest_path='/manifest', manifest_sha256='7'*64, payload=self.raw)
        self.previous = {k: list(v) for k, v in c.live.items()}
        self.approval = dict(schema='uif.foo-feed-schedule-repair/1', authorization='test',
            operation=c.directory.name, registered=c.pins['registered'],
            probe_correction=c.correction.receipts['terminal'], accounting_repair=c.terminal_sha256,
            previous=self.previous, images=self.files, order=['feed', 'probe'], manifest_sha256='7'*64)
        self.calls = []
        self.repair = self.new_repair()
        self.args = dict(payloads={'effect-feed': self.raw}, ready=lambda: True, check_scope=lambda: True,
                         qualify=lambda files: files == self.files, wait_ready=lambda *args: True,
                         stop=self.stop, start=self.start, read=self.read)

    def new_repair(self):
        return schedule.FeedScheduleRepair(self.cold, self.folder, self.approval,
                                           digest(self.approval), self.files, manifest_path='/manifest')

    def put(self, folder, name, value, check):
        temporary = folder / ('.owner-repair-' + '1'*32)
        temporary.write_bytes(wire(value))
        self.assertTrue(check())
        temporary.rename(folder / (name+'.json'))

    def stop(self, unit):
        self.calls.append(('stop', unit))
        raise TimeoutError

    def start(self, unit):
        self.calls.append(('start', unit))
        raise TimeoutError

    def read(self, unit):
        old = self.previous[unit.split('.')[0]]
        if ('start', unit) in self.calls:
            pid = old[0] + 10
            return SimpleNamespace(unit=unit, pid=pid, invocation=f'{pid:032x}', processes=(pid,),
                                   active='active', sub='running', job='')
        return SimpleNamespace(unit=unit, pid=0, invocation=old[1], processes=(),
                               active='inactive', sub='dead', job='')

    def rebind(self):
        c, fixture = self.cold, self.fixture
        c.accounting_correction = c.feed_correction = None
        c.live = dict(fixture.live)
        c.coverage_calls.clear()
        return bind_accounting_repair(c, folder=fixture.folder, approval_pin=fixture.pin,
            terminal_pin=digest(fixture.terminal), manifest_path='/manifest', manifest_sha256='7'*64,
            feed_schedule=dict(folder=self.folder, approval_pin=digest(self.approval),
                               terminal_pin=self.repair.receipts['terminal']))

    def test_lost_replies_then_reconstruct_without_another_action(self):
        self.repair.run(**self.args)
        self.assertEqual(self.calls, [('stop','feed.service'), ('start','feed.service'),
                                      ('start','probe.service')])
        self.assertTrue(self.cold.accounting_correction.verify())
        self.assertEqual(self.cold.live['accounting'], self.previous['accounting'])
        self.assertEqual(self.cold.live['native'], self.previous['native'])
        with self.assertRaises(Hold):
            self.repair.run(**self.args)
        c = self.rebind()
        self.assertEqual(c.coverage_calls, [c.live])
        self.assertTrue(c.feed_correction.verify())
        member = {self.target: dict(sha256=self.files['effect-feed']['before'], custody={})}
        self.assertEqual(c.feed_correction.project(member)[self.target]['sha256'], sha256(self.raw).hexdigest())
        self.assertEqual(len(self.calls), 3)
        c.live['feed'] = self.previous['feed']
        with self.assertRaises(Hold):
            c.accounting_correction.verify()

    def test_requires_reconciled_prior_terminal(self):
        self.cold.accounting_correction = SimpleNamespace(verify=lambda: True)
        with self.assertRaisesRegex(Hold, 'foo_feed_schedule_approval'):
            self.new_repair()
        self.assertFalse(self.calls)

    def test_refuses_custody_not_in_manifest(self):
        self.files['effect-feed']['custody'] = {'different': True}
        with self.assertRaisesRegex(Hold, 'foo_feed_schedule_preimage'):
            self.new_repair()
        self.assertFalse(self.calls)

    def test_refuses_manifest_and_target_drift(self):
        self.approval['manifest_sha256'] = 'f'*64
        with self.assertRaises(Hold):
            self.new_repair()
        self.approval['manifest_sha256'] = '7'*64
        self.files['effect-feed']['target'] = '/other/' + schedule.MODULE
        with self.assertRaises(Hold):
            self.new_repair()
        self.assertFalse(self.calls)

    def test_unknown_start_retains_original_and_blocks_replay(self):
        self.args['start'] = lambda unit: None
        with self.assertRaisesRegex(Hold, 'start_unknown'):
            self.repair.run(**self.args)
        self.assertTrue((self.folder/'start-feed.json').exists())
        self.assertFalse((self.folder/'started-feed.json').exists())
        with self.assertRaises(Hold):
            self.new_repair()
        self.assertEqual(self.calls, [('stop','feed.service')])

    def test_reconstruction_refuses_tampered_receipt(self):
        self.repair.run(**self.args)
        (self.folder/'started-probe.json').write_bytes(wire({}))
        with self.assertRaises(Hold):
            self.rebind()
        self.assertIsNone(self.cold.feed_correction)
        self.assertIsNone(self.cold.accounting_correction)
