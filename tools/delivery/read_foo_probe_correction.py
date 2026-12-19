"""Read a completed Probe correction without another service operation."""
from dataclasses import dataclass
from pathlib import Path
import os

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_isolation_artifacts import _json, _read
from tools.delivery.repair_foo_registered_probe import MODULES, PAIR


_RECEIPTS = ('approval', 'stop', 'stopped', 'placement', 'placed', 'start-feed',
             'started-feed', 'start-probe', 'started-probe', 'terminal')


def _record(path):
    row = protected_record(path)
    require(type(row) is dict, 'foo_probe_correction_receipt')
    return row


def _files(cold, approval, manifest_path, manifest_sha256):
    """Validate original manifest preimages and the completed placed bytes."""
    manifest = _json(_read(manifest_path, manifest_sha256))
    root = cold.directory.parent.parent / cold.directory.name / 'forward' / 'src' / 'uif'
    files = approval['images']
    require(type(files) is dict and set(files) == set(MODULES), 'foo_probe_correction_images')
    for name in MODULES:
        row = files[name]
        target = root / name
        member = manifest['members'].get(str(target))
        require(type(row) is dict and set(row) == {'target', 'before', 'after', 'custody'}
                and type(member) is dict and type(member.get('forward')) is dict
                and row['target'] == str(target)
                and row['before'] == member['forward']['artifact']['sha256']
                and row['custody'] == member['forward']['custody']
                and pinned_sha(row['before']) and pinned_sha(row['after']),
                'foo_probe_correction_images')
        preimage = _read(member['forward']['artifact']['path'], row['before'], row['custody'])
        placed = _read(target, row['after'], row['custody'])
        require(preimage != placed, 'foo_probe_correction_images')
        compile(placed, name, 'exec', dont_inherit=True)
    return files


@dataclass(frozen=True)
class ProbeCorrectionRead:
    """The authenticated, immutable post-correction image projection."""
    cold: object
    folder: Path
    approval: dict
    pin: str
    terminal_pin: str
    files: dict
    receipts: dict

    def verify(self):
        require(set(os.listdir(self.folder)) == {name + '.json' for name in _RECEIPTS}
                and digest(self.approval) == self.pin
                and self.approval['registered'] == self.cold.pins['registered']
                and all(digest(_record(self.folder / (name + '.json'))) == value
                        for name, value in self.receipts.items()), 'foo_probe_correction_receipts')
        for row in self.files.values():
            _read(row['target'], row['after'], row['custody'])
        return True

    def project(self, members):
        self.verify()
        result = dict(members)
        for row in self.files.values():
            require(members[row['target']] == dict(sha256=row['before'], custody=row['custody']),
                    'foo_probe_correction_preimage')
            result[row['target']] = dict(sha256=row['after'], custody=row['custody'])
        return result


def bind_probe_correction(cold, *, folder, approval_pin, terminal_pin, manifest_path, manifest_sha256,
                          accounting_repair=None):
    """Attach a completed correction before the first post-registration coverage.

    This has no manager or start dependency.  It authenticates every receipt
    and both sides of each changed source image before it updates the Cold
    projection, avoiding a stale Feed/Probe comparison in a fresh observer.
    """
    approval_pin, terminal_pin, manifest_sha256 = (pinned_sha(value) for value in
                                                    (approval_pin, terminal_pin, manifest_sha256))
    folder, manifest_path = Path(folder), Path(manifest_path)
    require(cold.phase == 'native' and cold.passed and cold.consumed and not cold.qualified
            and cold.correction is None and not cold.parked and 'registered' in cold.pins
            and folder.parent == cold.folder.parent and set(os.listdir(folder))
            == {name + '.json' for name in _RECEIPTS}, 'foo_probe_correction_replay')
    approval = _record(folder / 'approval.json')
    terminal = _record(folder / 'terminal.json')
    require(digest(approval) == approval_pin and digest(terminal) == terminal_pin
            and approval['schema'] == 'uif.foo-probe-correction/1'
            and approval['authorization'] and approval['operation'] == cold.directory.name
            and approval['registered'] == cold.pins['registered']
            and approval['repair'] == cold.approval['repair_sha256']
            and approval['previous'] == cold.live and approval['order'] == list(PAIR),
            'foo_probe_correction_approval')
    files = _files(cold, approval, manifest_path, manifest_sha256)

    receipts = {'approval': approval_pin}
    previous = {role: list(cold.live[role]) for role in PAIR}
    units = {role: cold.group.units[role] for role in PAIR}
    stop = _record(folder / 'stop.json')
    require(stop == dict(approval=approval_pin, units=units, previous=previous),
            'foo_probe_correction_stop')
    receipts['stop'] = digest(stop)
    stopped = _record(folder / 'stopped.json')
    exits = stopped.get('exits')
    require(set(stopped) == {'action', 'exits'} and stopped['action'] == receipts['stop']
            and type(exits) is dict and set(exits) == set(PAIR)
            and all(type(exits[role]) is list and len(exits[role]) == 3
                    and exits[role][0] == previous[role][1]
                    and (exits[role][1], exits[role][2]) in (
                        ('inactive', 'dead'), ('failed', 'failed') if role == 'feed' else ('inactive', 'dead'))
                    for role in PAIR), 'foo_probe_correction_stopped')
    receipts['stopped'] = digest(stopped)
    placement = _record(folder / 'placement.json')
    require(placement == dict(approval=approval_pin, images=files), 'foo_probe_correction_placement')
    receipts['placement'] = digest(placement)
    placed = _record(folder / 'placed.json')
    require(placed == dict(action=receipts['placement'], images=digest(files)),
            'foo_probe_correction_placed')
    receipts['placed'] = digest(placed)

    live = dict(cold.live)
    for role in PAIR:
        start = _record(folder / ('start-' + role + '.json'))
        require(start == dict(approval=approval_pin, role=role, unit=units[role],
                              previous=previous[role], receipts=digest(receipts)),
                'foo_probe_correction_start')
        receipts['start-' + role] = digest(start)
        started = _record(folder / ('started-' + role + '.json'))
        owner = started.get('owner')
        require(set(started) == {'action', 'owner'} and started['action'] == receipts['start-' + role]
                and type(owner) is list and len(owner) == 2 and type(owner[0]) is int and owner[0] > 0
                and type(owner[1]) is str and len(owner[1]) == 32
                and all(ch in '0123456789abcdef' for ch in owner[1])
                and owner[0] != previous[role][0] and owner[1] != previous[role][1],
                'foo_probe_correction_started')
        live[role] = owner
        receipts['started-' + role] = digest(started)
    require(live['accounting'] == approval['previous']['accounting']
            and live['native'] == approval['previous']['native'], 'foo_probe_correction_scope')
    require(terminal == dict(approval=approval_pin, registered=cold.pins['registered'], processes=live,
                             receipts=digest(receipts), images=digest(files)),
            'foo_probe_correction_terminal')
    receipts['terminal'] = terminal_pin
    correction = ProbeCorrectionRead(cold, folder, approval, approval_pin, terminal_pin, files, receipts)

    # Observe the live cohort only after authenticating the complete chain.
    # A completed linked repair supersedes both members of this historical pair.
    require(getattr(cold, 'accounting_correction', None) is None, 'foo_probe_correction_replay')
    original = dict(cold.live)
    try:
        cold.live.update({role: live[role] for role in PAIR})
        cold.correction = correction
        require(correction.verify() is True, 'foo_probe_correction_coverage')
        if accounting_repair is not None:
            require(type(accounting_repair) is dict
                    and set(accounting_repair) in ({'folder', 'approval_pin', 'terminal_pin'},
                        {'folder', 'approval_pin', 'terminal_pin', 'feed_schedule'}),
                    'foo_cold_accounting_scope')
            from tools.delivery.read_foo_accounting_repair import bind_accounting_repair
            require(bind_accounting_repair(cold, manifest_path=manifest_path,
                    manifest_sha256=manifest_sha256, **accounting_repair) is cold
                    and cold.accounting_correction is not None
                    and cold.accounting_correction.receipts['terminal'] == accounting_repair['terminal_pin']
                    and cold.accounting_correction.verify() is True, 'foo_cold_accounting_repair')
        require(cold.coverage() is True, 'foo_probe_correction_coverage')
    except BaseException:
        cold.live.clear()
        cold.live.update(original)
        cold.correction = None
        cold.accounting_correction = None
        cold.feed_correction = None
        raise
    return cold
