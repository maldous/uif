"""Read a completed Accounting/Feed/Probe launcher repair without replaying it."""
from dataclasses import dataclass
from pathlib import Path
import os

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_isolation_artifacts import _json, _read
from tools.delivery.repair_foo_accounting_group import TRIO


_RECEIPTS = ('approval', 'stop', 'stopped', 'placement', 'placed', 'start-accounting',
             'started-accounting', 'start-feed', 'started-feed', 'start-probe',
             'started-probe', 'terminal')
_MODULES = ('stokowski_foo_accounting_owner.py', 'stokowski_foo_effect_feed.py')


def _record(path):
    row = protected_record(path)
    require(type(row) is dict, 'foo_accounting_repair_receipt')
    return row


def _files(cold, approval, manifest_path, manifest_sha256, *, scheduled=False):
    """Bind the sole repaired launcher and its imported forward modules."""
    manifest = _json(_read(manifest_path, manifest_sha256))
    members = manifest.get('members') if type(manifest) is dict else None
    files = approval['images']
    require(type(members) is dict and type(files) is dict and set(files) == {'shared-launcher'},
            'foo_accounting_repair_images')
    _, row = next(iter(files.items()))
    target = Path(row.get('target', '')) if type(row) is dict else None
    require(type(row) is dict and set(row) == {'target', 'before', 'after', 'custody'}
            and target is not None and target.name == 'run_foo_effect_observer.py'
            and target.is_absolute() and '..' not in target.parts,
            'foo_accounting_repair_images')
    member = members.get(str(target))
    require(type(member) is dict and type(member.get('forward')) is dict
            and type(member['forward'].get('artifact')) is dict
            and member['forward']['artifact'].get('sha256') == pinned_sha(row['before'])
            and member['forward'].get('custody') == row['custody'],
            'foo_accounting_repair_images')
    directions = manifest.get('directions')
    require(type(directions) is dict and type(directions.get('forward')) is dict
            and type(directions['forward'].get('roles')) is dict
            and all(type(directions['forward']['roles'].get(role)) is dict
                    and directions['forward']['roles'][role].get('launcher') == str(target)
                    for role in ('accounting', 'feed')),
            'foo_accounting_repair_launcher_roles')
    preimage = _read(member['forward']['artifact']['path'], row['before'], row['custody'])
    placed = _read(target, pinned_sha(row['after']), row['custody'])
    require(preimage != placed and placed.count(b'sys.path.insert(') == 1, 'foo_accounting_repair_images')
    compile(placed, str(target), 'exec', dont_inherit=True)
    forward = cold.directory.parent.parent / cold.directory.name / 'forward' / 'src' / 'uif'
    # Constructing through Path avoids accepting an arbitrary current operation
    # root; the rendered line must be precisely the enrolled forward/src root.
    import_root = ("sys.path.insert(0, " + repr(str(forward.parent)) + ")").encode()
    from tools.delivery.render_foo_accounting_launcher import _OLD
    require(preimage.count(_OLD) == 1 and placed == preimage.replace(_OLD, import_root),
            'foo_accounting_repair_import_root')
    for name in _MODULES:
        path = forward / name
        module = members.get(str(path))
        require(type(module) is dict and type(module.get('forward')) is dict
                and type(module['forward'].get('artifact')) is dict,
                'foo_accounting_repair_modules')
        image = module['forward']
        raw = _read(image['artifact']['path'], image['artifact']['sha256'], image['custody'])
        if scheduled and name == 'stokowski_foo_effect_feed.py':
            # The independent schedule reader verifies this exact preimage
            # against its own approval and the actual deployed replacement.
            continue
        require(_read(path, image['artifact']['sha256'], image['custody']) == raw,
                'foo_accounting_repair_modules')
    return files


@dataclass(frozen=True)
class AccountingRepairRead:
    cold: object
    folder: Path
    approval: dict
    pin: str
    terminal_pin: str
    files: dict
    receipts: dict

    def _cohort(self):
        previous = _record(self.folder / 'terminal.json')['processes']
        schedule = getattr(self.cold, 'feed_correction', None)
        if schedule is None:
            return previous == self.cold.live
        # Only the separately pinned Feed and Probe descendants may differ.
        return (schedule.approval['previous'] == previous
                and schedule.approval['accounting_repair'] == self.terminal_pin
                and schedule.approval['order'] == ['feed', 'probe']
                and set(previous) == set(self.cold.live)
                and all(previous[k] == self.cold.live[k] for k in ('accounting', 'native'))
                and schedule.verify() is True)

    def verify(self):
        require(set(os.listdir(self.folder)) == {name + '.json' for name in _RECEIPTS}
                and digest(self.approval) == self.pin
                and self.approval['registered'] == self.cold.pins['registered']
                and self.approval['probe_correction'] == self.cold.correction.receipts['terminal']
                and self._cohort()
                and all(digest(_record(self.folder / (name + '.json'))) == value
                        for name, value in self.receipts.items()), 'foo_accounting_repair_receipts')
        for row in self.files.values():
            _read(row['target'], row['after'], row['custody'])
        return True

    def project(self, members):
        self.verify()
        result = dict(members)
        for row in self.files.values():
            require(members[row['target']] == dict(sha256=row['before'], custody=row['custody']),
                    'foo_accounting_repair_preimage')
            result[row['target']] = dict(sha256=row['after'], custody=row['custody'])
        return result


def _actions(cold, folder, approval_pin, files, roles):
    receipts = {'approval': approval_pin}
    units = {role: cold.group.units[role] for role in roles}
    previous = {role: list(cold.live[role]) for role in roles}
    stop = _record(folder / 'stop.json')
    require(stop == dict(approval=approval_pin, initiator=roles[0], units=units, previous=previous),
            'foo_accounting_repair_stop')
    receipts['stop'] = digest(stop)
    stopped = _record(folder / 'stopped.json')
    require(set(stopped) == {'action', 'exits'} and stopped['action'] == receipts['stop']
            and type(stopped['exits']) is dict and set(stopped['exits']) == set(roles)
            and all(type(value) is list and len(value) == 3 and value[0] == previous[role][1]
                    and (value[1], value[2]) in (('inactive', 'dead'), ('failed', 'failed')
                                                   if role == 'feed' else ('inactive', 'dead'))
                    for role, value in stopped['exits'].items()), 'foo_accounting_repair_stopped')
    receipts['stopped'] = digest(stopped)
    placement = _record(folder / 'placement.json')
    require(placement == dict(approval=approval_pin, images=files), 'foo_accounting_repair_placement')
    receipts['placement'] = digest(placement)
    placed = _record(folder / 'placed.json')
    require(placed == dict(action=receipts['placement'], images=digest(files)), 'foo_accounting_repair_placed')
    receipts['placed'] = digest(placed)
    live = dict(cold.live)
    for role in roles:
        start = _record(folder / ('start-' + role + '.json'))
        require(start == dict(approval=approval_pin, role=role, unit=units[role], previous=previous[role],
                              receipts=digest(receipts)), 'foo_accounting_repair_start')
        receipts['start-' + role] = digest(start)
        started = _record(folder / ('started-' + role + '.json'))
        owner = started.get('owner')
        require(set(started) == {'action', 'owner'} and started['action'] == receipts['start-' + role]
                and type(owner) is list and len(owner) == 2 and type(owner[0]) is int and owner[0] > 0
                and type(owner[1]) is str and len(owner[1]) == 32
                and all(char in '0123456789abcdef' for char in owner[1])
                and owner[0] != previous[role][0] and owner[1] != previous[role][1],
                'foo_accounting_repair_started')
        live[role] = owner
        receipts['started-' + role] = digest(started)
    return receipts, live


def bind_accounting_repair(cold, *, folder, approval_pin, terminal_pin, manifest_path, manifest_sha256,
                           feed_schedule=None):
    """Rehydrate a completed repair and its final process projection read-only."""
    approval_pin, terminal_pin, manifest_sha256 = (pinned_sha(value) for value in
                                                    (approval_pin, terminal_pin, manifest_sha256))
    folder, manifest_path = Path(folder), Path(manifest_path)
    require(cold.phase == 'native' and cold.passed and cold.consumed and not cold.qualified
            and cold.correction is not None and cold.correction.verify() is True
            and getattr(cold, 'accounting_correction', None) is None and not cold.parked
            and 'registered' in cold.pins and folder.parent == cold.folder.parent
            and set(os.listdir(folder)) == {name + '.json' for name in _RECEIPTS},
            'foo_accounting_repair_replay')
    approval, terminal = _record(folder / 'approval.json'), _record(folder / 'terminal.json')
    require(digest(approval) == approval_pin and digest(terminal) == terminal_pin
            and type(approval) is dict and set(approval) == {
                'schema', 'authorization', 'operation', 'registered', 'probe_correction',
                'previous', 'images', 'order', 'manifest_sha256'}
            and approval['schema'] == 'uif.foo-accounting-group-repair/1'
            and approval['authorization'] and approval['operation'] == cold.directory.name
            and approval['registered'] == cold.pins['registered']
            and approval['probe_correction'] == cold.correction.receipts['terminal']
            and approval['manifest_sha256'] == manifest_sha256
            and approval['previous'] == cold.live and approval['order'] == list(TRIO),
            'foo_accounting_repair_approval')
    require(getattr(cold, 'feed_correction', None) is None, 'foo_accounting_repair_replay')
    files = _files(cold, approval, manifest_path, manifest_sha256, scheduled=feed_schedule is not None)
    receipts, live = _actions(cold, folder, approval_pin, files, TRIO)
    require(live['native'] == cold.live['native'], 'foo_accounting_repair_scope')
    require(terminal == dict(approval=approval_pin, registered=cold.pins['registered'],
                             probe_correction=cold.correction.receipts['terminal'], processes=live,
                             receipts=digest(receipts), images=digest(files)),
            'foo_accounting_repair_terminal')
    receipts['terminal'] = terminal_pin
    reader = AccountingRepairRead(cold, folder, approval, approval_pin, terminal_pin, files, receipts)
    original = dict(cold.live)
    try:
        cold.live.update({role: live[role] for role in TRIO})
        cold.accounting_correction = reader
        if feed_schedule is not None:
            require(type(feed_schedule) is dict and set(feed_schedule) == {'folder','approval_pin','terminal_pin'},
                    'foo_feed_reader_scope')
            cold.feed_correction = _schedule(cold, manifest_path, manifest_sha256, **feed_schedule)
        require(reader.verify() and cold.coverage() is True, 'foo_accounting_repair_coverage')
    except BaseException:
        cold.live.clear()
        cold.live.update(original)
        cold.accounting_correction = None
        cold.feed_correction = None
        raise
    return cold


class FeedScheduleRead(AccountingRepairRead):
    def verify(self):
        require(digest(self.approval) == self.pin
                and self.approval['accounting_repair'] == self.cold.accounting_correction.terminal_pin
                and set(os.listdir(self.folder)) == {key+'.json' for key in self.receipts}
                and _record(self.folder / 'terminal.json')['processes'] == self.cold.live
                and all(digest(_record(self.folder / (key+'.json'))) == pin
                        for key, pin in self.receipts.items()), 'foo_feed_reader_drift')
        row = self.files['effect-feed']
        _read(row['target'], row['after'], row['custody'])
        return True


def _schedule(cold, manifest_path, manifest_sha256, *, folder, approval_pin, terminal_pin):
    folder = Path(folder)
    roles = ('feed', 'probe')
    require(folder.parent == cold.folder.parent and folder != cold.accounting_correction.folder
            and set(os.listdir(folder)) == {key+'.json' for key in _RECEIPTS
                                           if key not in ('start-accounting','started-accounting')},
            'foo_feed_reader_scope')
    approval = _record(folder / 'approval.json')
    terminal = _record(folder / 'terminal.json')
    require(digest(approval) == pinned_sha(approval_pin) and digest(terminal) == pinned_sha(terminal_pin)
            and set(approval) == {'schema','authorization','operation','registered','probe_correction',
                                  'accounting_repair','previous','images','order','manifest_sha256'}
            and approval['schema'] == 'uif.foo-feed-schedule-repair/1' and approval['authorization']
            and approval['operation'] == cold.directory.name and approval['manifest_sha256'] == manifest_sha256
            and approval['registered'] == cold.pins['registered']
            and approval['probe_correction'] == cold.correction.receipts['terminal']
            and approval['accounting_repair'] == cold.accounting_correction.terminal_pin
            and approval['order'] == list(roles) and approval['previous'] == cold.live,
            'foo_feed_reader_approval')
    target = cold.directory.parent.parent / cold.directory.name / 'forward/src/uif/stokowski_foo_effect_feed.py'
    files = approval['images']
    image = _json(_read(manifest_path, manifest_sha256))['members'][str(target)]['forward']
    require(set(files) == {'effect-feed'} and files['effect-feed'] == dict(
        target=str(target), before=image['artifact']['sha256'], custody=image['custody'],
        after=pinned_sha(files['effect-feed']['after'])), 'foo_feed_reader_image')
    row = files['effect-feed']
    require(_read(target, row['after'], row['custody']) !=
            _read(image['artifact']['path'], row['before'], row['custody']), 'foo_feed_reader_image')
    receipts, live = _actions(cold, folder, approval_pin, files, roles)
    require(terminal == dict(approval=approval_pin, registered=cold.pins['registered'],
                             probe_correction=cold.correction.receipts['terminal'],
                             accounting_repair=cold.accounting_correction.terminal_pin,
                             processes=live, receipts=digest(receipts), images=digest(files)),
            'foo_feed_reader_terminal')
    receipts['terminal'] = terminal_pin
    cold.live.update(live)
    return FeedScheduleRead(cold, folder, approval, approval_pin, terminal_pin, files, receipts)
