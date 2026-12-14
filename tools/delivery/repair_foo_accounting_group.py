"""One enrolled, one-shot repair of the linked Accounting/Feed/Probe trio."""
import os
from hashlib import sha256
from pathlib import Path
from subprocess import CalledProcessError, TimeoutExpired
from time import sleep

from uif.effect_authority import pinned_sha
from uif.handoff_store import Hold, digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_isolation_artifacts import _read
from uif.stokowski_foo_isolation_file_switch import _write
from uif.stokowski_foo_isolation_service_owner import _read_unit, _start, _stop
from tools.delivery.repair_foo_partial_start import _put


TRIO = ('accounting', 'feed', 'probe')


class _LinkedRepair:
    # Concrete owners fix the roles, preimage and predecessor receipts.
    # Callers cannot pass a start order or decide which unit to stop.
    def earlier(self):
        return {}

    def verify(self):
        require(digest(self.approval) == self.pin and self.approval['images'] == self.files
                and all(self.approval[key] == value for key, value in self.earlier().items())
                and self.approval['registered'] == self.cold.pins['registered']
                and self.approval['probe_correction'] == self.cold.correction.receipts['terminal']
                and (getattr(self.cold, self.attribute, None) is not self or set(os.listdir(self.folder))
                     == {name + '.json' for name in self.receipts} | self.staging)
                and ('terminal' not in self.receipts or
                     protected_record(self.folder / 'terminal.json')['processes']
                     == self.terminal_processes == self.cold.live)
                and all(digest(protected_record(self.folder / (name + '.json'))) == value
                        for name, value in tuple(self.receipts.items())),
                'foo_accounting_group_receipts')
        for row in self.files.values():
            _read(row['target'], row['after' if row['target'] in self.placed else 'before'], row['custody'])
        return True

    def project(self, members):
        self.verify()
        require(len(self.placed) == 1 and 'terminal' in self.receipts,
                'foo_accounting_group_preimage')
        result = dict(members)
        for row in self.files.values():
            require(members[row['target']] == dict(sha256=row['before'], custody=row['custody']),
                    'foo_accounting_group_preimage')
            result[row['target']] = dict(sha256=row['after'], custody=row['custody'])
        return result

    def run(self, *, payloads, ready, check_scope, qualify, wait_ready, stop=_stop, start=_start,
            read=_read_unit):
        cold = self.cold
        require(not self.receipts and getattr(cold, self.attribute, None) is None
                and self.approval['previous'] == cold.live and cold.correction.verify() is True
                and cold._guard() and ready() and check_scope()
                and set(payloads) == set(self.files)
                and all(type(payloads[name]) is bytes
                        and sha256(payloads[name]).hexdigest() == row['after']
                        for name, row in self.files.items())
                and self.verify(), 'foo_accounting_group_scope')
        self.folder.mkdir(mode=0o700)
        parent = os.open(self.folder.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
        setattr(cold, self.attribute, self)

        def guard(staging=False):
            expected = {name + '.json' for name in self.receipts}
            actual = set(os.listdir(self.folder))
            if staging:
                import re
                pending = actual - expected
                require(len(pending) == 1 and re.fullmatch(r'[.]owner-repair-[a-f0-9]{32}', next(iter(pending))),
                        'foo_accounting_group_staging')
                actual -= pending
                self.staging = pending
            try:
                require(actual == expected and self.verify() and cold._guard() and ready() and check_scope(),
                        'foo_accounting_group_changed')
                return True
            finally:
                self.staging = set()

        def save(name, value):
            require(name not in self.receipts, 'foo_accounting_group_replay')
            guard()
            _put(self.folder, name, value, lambda: guard(staging=True))
            self.receipts[name] = digest(value)
            print(self.label + ' receipt', name, self.receipts[name], flush=True)

        save('approval', self.approval)
        units = {role: cold.group.units[role] for role in self.roles}
        previous = {role: list(cold.live[role]) for role in self.roles}
        save('stop', dict(approval=self.pin, initiator=self.roles[0], units=units, previous=previous))
        guard()
        def stopped():
            for _ in range(40):
                try:
                    states = {role: read(unit) for role, unit in units.items()}
                    if all(state.unit == units[role] and not state.pid and not state.processes and not state.job
                           and state.invocation == previous[role][1]
                           and ((state.active, state.sub) == ('inactive', 'dead') or
                                role == 'feed' and (state.active, state.sub) == ('failed', 'failed'))
                           for role, state in states.items()):
                        return states
                except Hold as error:
                    if str(error) != 'foo_isolation_service_state':
                        raise
                sleep(.1)
            raise Hold('foo_accounting_group_stop_unknown')

        try:
            stop(units[self.roles[0]])
        except (TimeoutError, TimeoutExpired, CalledProcessError, OSError) as error:
            print('manager reply unavailable', 'stop', type(error).__name__, flush=True)
        states = stopped()
        cold.parked = dict(previous)
        cold.probe_started.clear()
        save('stopped', dict(action=self.receipts['stop'], exits={role: [state.invocation, state.active, state.sub]
                                                                   for role, state in states.items()}))
        save('placement', dict(approval=self.pin, images=self.files))
        for name, row in self.files.items():
            guard()
            _write(Path(row['target']), payloads[name], row['custody'])
            self.placed.add(row['target'])
        guard()
        require(qualify(self.files) is True, 'foo_accounting_group_qualification')
        save('placed', dict(action=self.receipts['placement'], images=digest(self.files)))
        for role in self.roles:
            save('start-' + role, dict(approval=self.pin, role=role, unit=units[role], previous=previous[role],
                                       receipts=digest(self.receipts)))
            guard()
            def started():
                for _ in range(40):
                    try:
                        state = read(units[role])
                        if (state.unit == units[role] and state.active == 'active' and state.sub == 'running'
                                and state.pid in state.processes and state.pid > 0
                                and state.pid != previous[role][0] and state.invocation
                                and state.invocation != previous[role][1] and not state.job):
                            return state
                    except Hold as error:
                        if str(error) != 'foo_isolation_service_state':
                            raise
                    sleep(.1)
                raise Hold('foo_accounting_group_start_unknown')
            try:
                start(units[role])
            except (TimeoutError, TimeoutExpired, CalledProcessError, OSError) as error:
                print('manager reply unavailable', 'start', role, type(error).__name__, flush=True)
            state = started()
            cold.live[role] = [state.pid, state.invocation]
            del cold.parked[role]
            if role == 'probe':
                cold.probe_started.set()
            require(wait_ready(role, state) and ready(), 'foo_accounting_group_unready')
            save('started-' + role, dict(action=self.receipts['start-' + role], owner=cold.live[role]))
        save('terminal', dict(approval=self.pin, registered=cold.pins['registered'],
                              probe_correction=cold.correction.receipts['terminal'], processes=cold.live,
                              receipts=digest(self.receipts), images=digest(self.files), **self.earlier()))
        self.terminal_processes = {role: list(value) for role, value in cold.live.items()}
        cold.terminal_sha256 = self.receipts['terminal']
        guard()


class AccountingGroupRepair(_LinkedRepair):
    roles = TRIO
    attribute = 'accounting_correction'
    label = 'accounting group'


    """Repair one shared launcher while Native and the Probe correction remain fixed."""
    def __init__(self, cold, folder, approval, pin, files):
        require(cold.phase == 'native' and cold.passed and cold.consumed and not cold.qualified
                and cold.correction is not None and cold.correction.verify() is True
                and getattr(cold, 'accounting_correction', None) is None and not cold.parked
                and folder.parent == cold.folder.parent and not os.path.lexists(folder)
                and digest(approval) == pin and set(approval) == {
                    'schema', 'authorization', 'operation', 'registered', 'probe_correction',
                    'previous', 'images', 'order', 'manifest_sha256'}
                and approval['schema'] == 'uif.foo-accounting-group-repair/1'
                and approval['authorization']
                and approval['previous'] is not cold.live
                and all(approval['previous'].get(role) is not cold.live.get(role) for role in cold.live)
                and approval['operation'] == cold.directory.name
                and approval['registered'] == cold.pins['registered']
                and approval['probe_correction'] == cold.correction.receipts['terminal']
                and approval['previous'] == cold.live and approval['images'] == files
                and pinned_sha(approval['manifest_sha256'])
                and set(files) == {'shared-launcher'} and approval['order'] == list(TRIO),
                'foo_accounting_group_approval')
        for row in files.values():
            require(type(row) is dict and set(row) == {'target', 'before', 'after', 'custody'}
                    and Path(row['target']).name == 'run_foo_effect_observer.py'
                    and row['before'] != row['after']
                    and _read(row['target'], row['before'], row['custody']),
                    'foo_accounting_group_preimage')
        self.cold, self.folder, self.approval, self.pin, self.files = cold, folder, approval, pin, files
        self.placed, self.receipts, self.terminal_processes = set(), {}, None
        self.staging = set()
