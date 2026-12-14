from hashlib import sha256
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tools.delivery.read_foo_cold_registration import bind_registered
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


@dataclass
class Group:
    units: dict
    previous: dict
    observed: object = None

    def verify(self, phase, live):
        self.observed = phase, live
        return phase == 'native' and set(live) == {'accounting', 'feed', 'probe', 'native'}


@dataclass
class Cold:
    directory: Path
    folder: Path
    approval: dict
    pin: str
    originals: dict
    old: dict
    group: Group
    identity: ControlProcessIdentity
    phase: str = 'initial'
    pins: dict = field(default_factory=dict)
    live: dict = field(default_factory=dict)
    consumed: bool = False
    passed: bool = False
    qualified: bool = False

    def native(self):
        return self.identity

    def coverage(self):
        return self.group.verify(self.phase, self.live) and self.scope() is True

    def scope(self):
        return True


class ReadColdRegistrationTests(TestCase):
    roles = ('accounting', 'feed', 'probe', 'native')

    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = root / 'cold'
        self.folder.mkdir()
        self.directory = root / 'op'
        self.directory.mkdir()
        self.old_identity = ControlProcessIdentity(1, 'a' * 32)
        self.identity = ControlProcessIdentity(8, 'b' * 32)
        operation = sha256(self.directory.name.encode()).hexdigest()
        intent = dict(operation_sha256=operation, custody_sha256='c'*64)
        self.original = dict(operation=self.directory.name, manifest='3'*64,
                             held_intent_sha256=digest(intent), successor_control_sha256='2'*64)
        self.applied = dict(intent=intent, manifest_sha256=self.original['manifest'])
        self.marker = dict(operation_sha256=operation,direction='forward',release_sha256='2'*64,
                           selection_sha256='3'*64,binding_sha256='4'*64,checkpoint_sha256='e'*64,
                           stop_entry_sha256=digest(self.applied),stop_receipt_sha256='7'*64)
        self.action = dict(schema='uif.foo-isolation-native-start-action/1', direction='forward',
                           unit='native.service', launcher_sha256='d'*64,
                           operation_sha256=operation,entry_sha256=digest(self.marker),
                           stop_entry_sha256=digest(self.applied),stop_receipt_sha256='7'*64)
        self.old = dict(schema='uif.foo-isolation-native-started/1', action_sha256=digest(self.action),
                        process={'pid': 1, 'invocation': 'a' * 32}, argv_sha256='c' * 64,
                        launcher_sha256='d' * 64, receipt=dict(self.marker,
                            entry_sha256=digest(self.marker),invocation='a'*32))
        (self.directory / 'held-switch-forward.json').write_bytes(wire(self.marker))
        previous = {role: (index + 1, chr(97 + index) * 32)
                    for index, role in enumerate(self.roles)}
        previous['native'] = (1, 'a' * 32)
        units = {role: role + '.service' for role in self.roles}
        # The group also owns unaffected roles.  Registration observes only
        # the linked Native path.
        units['publisher'] = 'publisher.service'
        previous['publisher'] = (99, 'f' * 32)
        self.group = Group(units, previous)
        self.approval = {'schema': 'uif.foo-cold-recovery/1', 'checkpoint': 'e' * 64}
        self.pin = digest(self.approval)
        self.originals = {'held-switch-forward':digest(self.marker),'native-start-forward': digest(self.action),
                          'native-started-forward': digest(self.old)}
        self.cold = Cold(self.directory, self.folder, self.approval, self.pin, self.originals,
                         self.old, self.group, self.identity)
        (self.directory / 'native-start-forward.json').write_bytes(wire(self.action))
        (self.directory / 'native-started-forward.json').write_bytes(wire(self.old))
        self._write_chain()
        self.enterContext(patch('tools.delivery.read_foo_cold_registration.protected_record',
                                side_effect=lambda path: __import__('json').loads(path.read_bytes())))

    def _put(self, name, value):
        (self.folder / (name + '.json')).write_bytes(wire(value))
        return value

    def _write_chain(self):
        pins = {'approval': self.pin}
        self._put('approval', self.approval)
        stop = dict(approval=self.pin, unit=self.group.units['native'], previous=self.old['process'],
                    linked=list(self.roles[:-1]))
        self._put('stop', stop)
        pins['stop'] = digest(stop)
        stopped = dict(action=pins['stop'], previous=self.old['process'])
        self._put('stopped', stopped)
        pins['stopped'] = digest(stopped)
        live = {}
        for index, role in enumerate(self.roles, start=10):
            start = dict(approval=self.pin, role=role, unit=self.group.units[role],
                         previous=list(self.group.previous[role]), receipts=digest(pins))
            self._put('start-' + role, start)
            pins['start-' + role] = digest(start)
            owner = [index, f'{index:032x}']
            live[role] = owner
            started = dict(action=pins['start-' + role], owner=owner)
            self._put('started-' + role, started)
            pins['started-' + role] = digest(started)
        self.cold.identity = ControlProcessIdentity(*live['native'])
        registered = dict(approval=self.pin,
            previous_terminal=self.originals['native-started-forward'], processes=live,
            argv_sha256=self.old['argv_sha256'], launcher_sha256=self.old['launcher_sha256'],
            handshake=True, checkpoint_sha256=self.approval['checkpoint'], receipts=digest(pins))
        self._put('registered', registered)
        self.registered = registered

    def test_reconstructs_exact_registered_cohort(self):
        result = bind_registered(self.cold, digest(self.registered))
        self.assertIs(result, self.cold)
        self.assertEqual(self.cold.phase, 'native')
        self.assertTrue(self.cold.consumed)
        self.assertTrue(self.cold.passed)
        self.assertEqual(self.cold.live['native'], [13, f'{13:032x}'])
        self.assertEqual(self.group.observed[0], 'native')

    def test_refuses_pin_chain_and_live_identity_drift(self):
        with self.assertRaises(Hold):
            bind_registered(self.cold, 'f' * 64)
        self.assertFalse(self.cold.pins)
        self.cold.identity = ControlProcessIdentity(99, 'f' * 32)
        with self.assertRaises(Hold):
            bind_registered(self.cold, digest(self.registered))
        self.assertFalse(self.cold.pins)

    def test_refuses_extra_or_changed_start_receipt(self):
        (self.folder / 'other.json').write_bytes(wire({}))
        with self.assertRaises(Hold):
            bind_registered(self.cold, digest(self.registered))
        (self.folder / 'other.json').unlink()
        start = __import__('json').loads((self.folder / 'start-feed.json').read_bytes())
        start['receipts'] = '0' * 64
        (self.folder / 'start-feed.json').write_bytes(wire(start))
        with self.assertRaises(Hold):
            bind_registered(self.cold, digest(self.registered))

    def test_switch_pin_drift_is_rejected(self):
        path=self.directory/'held-switch-forward.json'
        path.write_bytes(wire(dict(self.marker,release_sha256='e'*64)))
        with self.assertRaisesRegex(Hold,'foo_cold_registered_original'):
            bind_registered(self.cold,digest(__import__('json').loads((self.folder/'registered.json').read_bytes())))

    def test_completed_correction_projects_before_first_live_coverage(self):
        expected = dict(self.registered['processes'],probe=[90,'f'*32],feed=[91,'e'*32])
        def observe(cold, **row):
            self.assertEqual(row,dict(terminal_pin='a'*64))
            self.assertIsNone(cold.group.observed)
            self.assertEqual(cold.live,self.registered['processes'])
            self.assertTrue(cold.passed and cold.consumed)
            cold.live.update(expected)
            return cold
        with patch('tools.delivery.read_foo_probe_correction.bind_probe_correction',side_effect=observe):
            bind_registered(self.cold,digest(self.registered),probe_correction=dict(terminal_pin='a'*64))
        self.assertEqual(self.group.observed,('native',expected))

    def test_linked_repair_cannot_skip_probe_terminal(self):
        with self.assertRaisesRegex(Hold, 'foo_cold_accounting_scope'):
            bind_registered(self.cold, digest(self.registered), accounting_repair={})
        self.assertFalse(self.cold.pins)
        self.assertFalse(self.cold.live)

    def _prepare_qualified(self):
        terminal = 'f' * 64
        self.cold.correction = SimpleNamespace(receipts={'terminal': terminal})
        retained = {'invocation': self.registered['processes']['native'][1], 'accounting_epoch': '1'*64,
                    'accounting_baseline': '2'*64, 'retained_projection_sha256':'4'*64,
                    'settlements_sha256':'5'*64, 'reservations_sha256':'6'*64}
        self.cold.originals.update({'intent':digest(self.original), 'held-apply':digest(self.applied)})
        (self.directory/'intent.json').write_bytes(wire(self.original))
        (self.directory/'held-apply.json').write_bytes(wire(self.applied))
        resume = {'schema':'uif.foo-isolated-resume/1',
                  'original_sha256':digest(self.original),'manifest_sha256':'3'*64,'control_sha256':'2'*64,
                  'selection_sha256':'3'*64,'stop_entry_sha256':digest(self.applied),
                  'switch_entry_sha256':digest(self.marker),'custody_sha256':'c'*64,
                  'operation_sha256': sha256(self.directory.name.encode()).hexdigest(), 'retained': retained}
        (self.directory/'held-resume.json').write_bytes(wire(resume))
        qualified = {'registered': digest(self.registered), 'readback': '3'*64,
                     'repair_sha256': terminal, 'invocation': self.registered['processes']['native'][1],
                     'accounting_epoch':retained['accounting_epoch'], 'accounting_baseline':retained['accounting_baseline']}
        self._put('qualified', qualified)
        return qualified, resume

    def test_reattaches_existing_qualified_receipt_only_with_matching_resume_pin(self):
        qualified, resume = self._prepare_qualified()
        self.assertTrue(bind_registered(self.cold, digest(self.registered),
            qualified_pin=digest(qualified), held_resume_pin=digest(resume)).qualified)

    def test_rejects_unpaired_or_stale_qualification_pins(self):
        with self.assertRaisesRegex(Hold, 'foo_cold_qualified_scope'):
            bind_registered(self.cold, digest(self.registered), qualified_pin='f'*64)

    def test_mismatched_held_ownership_cannot_be_qualified_by_new_entry_pin(self):
        from copy import deepcopy
        qualified, resume = self._prepare_qualified()
        for key in ('manifest_sha256', 'control_sha256', 'selection_sha256', 'custody_sha256'):
            with self.subTest(key=key):
                drift = dict(resume, **{key:'7'*64})
                (self.directory/'held-resume.json').write_bytes(wire(drift))
                with self.assertRaisesRegex(Hold, 'foo_cold_qualified_receipt'):
                    bind_registered(deepcopy(self.cold), digest(self.registered),
                                    qualified_pin=digest(qualified), held_resume_pin=digest(drift))

    def test_rejects_mismatched_epoch_even_with_pinned_receipts(self):
        qualified, resume = self._prepare_qualified()
        resume['retained']['accounting_epoch'] = 'a'*64
        (self.directory/'held-resume.json').write_bytes(wire(resume))
        with self.assertRaisesRegex(Hold, 'foo_cold_qualified_receipt'):
            bind_registered(self.cold, digest(self.registered), qualified_pin=digest(qualified),
                            held_resume_pin=digest(resume))

    def test_rejects_stale_resume_pin(self):
        qualified, _ = self._prepare_qualified()
        with self.assertRaisesRegex(Hold, 'foo_cold_qualified_receipt'):
            bind_registered(self.cold, digest(self.registered), qualified_pin=digest(qualified),
                            held_resume_pin='0'*64)
