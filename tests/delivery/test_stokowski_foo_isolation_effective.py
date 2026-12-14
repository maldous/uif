"""Offline checks for the independently enrolled effective-state observer."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, require, wire
from uif.stokowski_foo_isolation_artifacts import DIRECTIONS, ROLES
from uif.stokowski_foo_isolation_effective import (
    _UNIT_PROPERTIES, _unit_digest, bind_foo_isolation_effective_observer,
)


MODULE = 'uif.stokowski_foo_isolation_effective.'


class EffectiveObserverTests(TestCase):
    def setUp(self):
        self.files = {}
        self.metadata = dict(uid=0, gid=1000, mode=0o440, acl=None)
        self.absent = set()
        self.units = {}
        directions = {}
        for direction in DIRECTIONS:
            members, roles, units = {}, {}, {}
            for role in ROLES:
                targets = {}
                for kind in ('launcher', 'configuration', 'service'):
                    target = f'/observed/{direction}/{role}/{kind}'
                    raw = (target + '\n').encode()
                    self.files[target] = raw
                    members[target] = dict(sha256=sha256(raw).hexdigest(), custody=deepcopy(self.metadata))
                    targets[kind] = target
                roles[role] = dict(**targets, startup=None, readers=[], sockets=[])
                state = dict((name, value) for name, value in zip(_UNIT_PROPERTIES,
                    ('loaded', 'no', targets['service'], '', targets['launcher'], '')))
                unit = f'uif-{direction}-{role}.service'
                self.units[unit] = state
                units[role] = dict(unit=unit, execstart_sha256=_unit_digest(state), socket_units=[])
            selector = f'/observed/{direction}/selector'
            configuration = f'/observed/{direction}/configuration'
            for target in (selector, configuration):
                raw = (target + '\n').encode()
                self.files[target] = raw
                members[target] = dict(sha256=sha256(raw).hexdigest(), custody=deepcopy(self.metadata))
            directions[direction] = dict(release_sha256='2' * 64, roles=roles,
                selector=selector, configuration=configuration, members=members, units=units)
        self.plan = dict(schema='uif.foo-isolation-effective-plan/1', installation_sha256='1' * 64,
            manifest_sha256='3' * 64, directions=directions)
        self.plan_path = Path('/observed/plan.json')
        self.plan_raw = wire(self.plan)
        self.files[str(self.plan_path)] = self.plan_raw
        self.pin = sha256(self.plan_raw).hexdigest()
        self.reader = self.enterContext(patch(MODULE + '_read', side_effect=self.read))
        self.enterContext(patch(MODULE + 'os.path.lexists', side_effect=lambda path: str(path) in self.files))
        self.absence = self.enterContext(patch(MODULE + '_verified_absence'))

    def read(self, path, pin, custody=None):
        raw = self.files[str(path)]
        if sha256(raw).hexdigest() != pin:
            raise Hold('changed')
        if custody is not None and custody != self.metadata:
            raise Hold('custody')
        return raw

    def observer(self):
        return bind_foo_isolation_effective_observer(plan_path=self.plan_path,
            plan_sha256=self.pin, clock=lambda: 100, read_unit=lambda unit: deepcopy(self.units[unit]))

    def test_returns_only_independently_measured_plan_projection(self):
        observed = self.observer()('forward')
        self.assertEqual(observed['direction'], 'forward')
        self.assertEqual(observed['members'], self.plan['directions']['forward']['members'])
        self.assertEqual(observed['roles'], self.plan['directions']['forward']['roles'])

    def test_rejects_manager_drift(self):
        unit = self.plan['directions']['forward']['units']['native']['unit']
        self.units[unit]['ExecStart'] = '/wrong'
        with self.assertRaisesRegex(Hold, 'manager'):
            self.observer()('forward')

    def test_volatile_manager_activation_fields_do_not_change_unit_pin(self):
        unit = self.plan['directions']['forward']['units']['native']['unit']
        from uif.stokowski_foo_isolation_effective import _unit_digest
        row = self.units[unit]
        command = '{ path=/bin/python ; argv[]=/bin/python /a pid=6 ; ignore_errors=no'
        row['ExecStart'] = command + ' ; start_time=[n/a] ; stop_time=[n/a] ; pid=0 ; code=(null) ; status=0/0 }'
        old = _unit_digest(row)
        row['ExecStart'] = command + ' ; start_time=[Tue 2026-01-01 09:40:03 UTC] ; stop_time=[n/a] ; pid=42 ; code=(null) ; status=0/0 }'
        self.assertEqual(old, _unit_digest(row))
        row['ExecStart'] = row['ExecStart'].replace('pid=6 ', 'pid=7 ')
        self.assertNotEqual(old, _unit_digest(row))

    def test_socket_uses_listen_property_and_requires_binding(self):
        from uif.stokowski_foo_isolation_effective import _default_read_unit, _unit_digest
        raw = ('LoadState=loaded\nNeedDaemonReload=no\nFragmentPath=/example.socket\n'
               'DropInPaths=\nListen=/run/example.sock (Stream)\n')
        with patch(MODULE + 'subprocess.check_output', return_value=raw):
            row = _default_read_unit('example.socket')
        self.assertNotEqual(_unit_digest(row), _unit_digest(dict(row, Listen='/different')))

    def test_triggered_by_inventory_must_match_enrolled_socket_units(self):
        unit = self.plan['directions']['forward']['units']['native']['unit']
        original = _unit_digest(self.units[unit])
        self.units[unit]['TriggeredBy'] = 'unexpected.socket'
        self.assertEqual(original, _unit_digest(self.units[unit]))
        self.plan['directions']['forward']['units']['native']['execstart_sha256'] = _unit_digest(self.units[unit])
        self.plan_raw = wire(self.plan)
        self.files[str(self.plan_path)] = self.plan_raw
        self.pin = sha256(self.plan_raw).hexdigest()
        with self.assertRaisesRegex(Hold, 'manager'):
            self.observer()('forward')

    def test_rejects_manager_launcher_or_fragment_drift(self):
        unit = self.plan['directions']['forward']['units']['native']['unit']
        self.units[unit]['ExecStart'] = '/wrong/path'
        with self.assertRaisesRegex(Hold, 'manager'):
            self.observer()('forward')

    def test_rejects_unmeasured_manager_dropin(self):
        unit = self.plan['directions']['forward']['units']['native']['unit']
        self.units[unit]['DropInPaths'] = '/etc/unmeasured.conf'
        self.plan['directions']['forward']['units']['native']['execstart_sha256'] = _unit_digest(self.units[unit])
        self.plan_raw = wire(self.plan)
        self.files[str(self.plan_path)] = self.plan_raw
        self.pin = sha256(self.plan_raw).hexdigest()
        with self.assertRaisesRegex(Hold, 'manager'):
            self.observer()('forward')
        self.units[unit]['ExecStart'] = self.plan['directions']['forward']['roles']['native']['launcher']
        self.units[unit]['FragmentPath'] = '/wrong.service'
        with self.assertRaisesRegex(Hold, 'manager'):
            self.observer()('forward')

    def test_rejects_declared_absence_when_path_exists(self):
        target = '/observed/forward/removed'
        self.plan['directions']['forward']['members'][target] = None
        self.files[target] = b'present'
        self.plan_raw = wire(self.plan)
        self.files[str(self.plan_path)] = self.plan_raw
        self.pin = sha256(self.plan_raw).hexdigest()
        self.absence.side_effect = lambda path: require(str(path) not in self.files, 'foo_isolation_effective_absence')
        with self.assertRaisesRegex(Hold, 'absence'):
            self.observer()('forward')

    def test_rejects_plan_readback_drift(self):
        observer = self.observer()
        original = self.reader.side_effect
        calls = 0
        def changing(path, pin, custody=None):
            nonlocal calls
            calls += 1
            result = original(path, pin, custody)
            if calls == 2:
                self.files[str(self.plan_path)] = wire({**self.plan, 'schema': 'changed'})
            return result
        self.reader.side_effect = changing
        with self.assertRaisesRegex(Hold, 'changed|effective_plan'):
            observer('forward')

    def test_unchanged_anchor_requires_the_same_measured_service_pin_in_each_direction(self):
        from uif.stokowski_foo_isolation_effective import _plan
        for direction in DIRECTIONS:
            self.plan['directions'][direction]['units']['authority']['execstart_sha256'] = 'b'*64
        self.plan['unchanged_anchors'] = {'authority': 'b'*64}
        self.assertEqual(_plan(wire(self.plan))['unchanged_anchors'], {'authority': 'b'*64})
        self.plan['directions']['inverse']['units']['authority']['execstart_sha256'] = 'c'*64
        with self.assertRaisesRegex(Hold, 'anchor'):
            _plan(wire(self.plan))
