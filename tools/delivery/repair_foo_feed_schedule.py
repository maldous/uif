"""One-shot repair of the enrolled Feed scheduler and its dependent Probe."""
import os
from hashlib import sha256

from uif.effect_authority import pinned_sha
from uif.handoff_store import digest, require
from uif.stokowski_foo_isolation_artifacts import _json, _read
from tools.delivery.repair_foo_accounting_group import _LinkedRepair
from tools.delivery.read_foo_accounting_repair import AccountingRepairRead


PAIR = ('feed', 'probe')
MODULE = 'stokowski_foo_effect_feed.py'


def images(cold, *, manifest_path, manifest_sha256, payload):
    """Return the sole pinned Feed module image; no filesystem mutation occurs."""
    manifest = _json(_read(manifest_path, manifest_sha256))
    target = cold.directory.parent.parent / cold.directory.name / 'forward' / 'src' / 'uif' / MODULE
    member = manifest['members'].get(str(target))
    require(type(member) is dict and type(member.get('forward')) is dict
            and type(member['forward'].get('artifact')) is dict, 'foo_feed_schedule_image')
    image = member['forward']
    before = image['artifact']['sha256']
    custody = image['custody']
    current = _read(target, before, custody)
    require(type(payload) is bytes and current != payload
            and member.get('role') == 'shared'
            and current == _read(image['artifact']['path'], before, custody),
            'foo_feed_schedule_image')
    compile(payload, MODULE, 'exec', dont_inherit=True)
    return {'effect-feed': dict(target=str(target), before=before,
                                after=sha256(payload).hexdigest(), custody=custody)}


class FeedScheduleRepair(_LinkedRepair):
    """Immutable journal around the existing Feed stop and Feed/Probe starts."""
    roles = PAIR
    attribute = 'feed_correction'
    label = 'feed schedule'

    def earlier(self):
        return dict(accounting_repair=self.cold.accounting_correction.receipts['terminal'])

    def __init__(self, cold, folder, approval, pin, files, *, manifest_path):
        require(cold.phase == 'native' and cold.passed and cold.consumed and not cold.qualified
                and cold.correction is not None and cold.correction.verify() is True
                and type(cold.accounting_correction) is AccountingRepairRead
                and cold.accounting_correction.verify() is True
                and getattr(cold, 'feed_correction', None) is None and not cold.parked
                and folder.parent == cold.folder.parent and not os.path.lexists(folder)
                and digest(approval) == pin and set(approval) == {
                    'schema','authorization','operation','registered','probe_correction','accounting_repair',
                    'previous','images','order','manifest_sha256'}
                and approval['schema'] == 'uif.foo-feed-schedule-repair/1'
                and approval['authorization'] and approval['operation'] == cold.directory.name
                and approval['registered'] == cold.pins['registered']
                and approval['probe_correction'] == cold.correction.receipts['terminal']
                and approval['accounting_repair'] == cold.accounting_correction.receipts['terminal']
                and approval['previous'] == cold.live and approval['images'] == files
                and approval['previous'] is not cold.live
                and all(approval['previous'][key] is not value for key, value in cold.live.items())
                and pinned_sha(approval['manifest_sha256']) == cold.accounting_correction.approval['manifest_sha256']
                and cold.terminal_sha256 == approval['accounting_repair']
                and approval['order'] == list(PAIR) and set(files) == {'effect-feed'},
                'foo_feed_schedule_approval')
        row = files['effect-feed']
        target = cold.directory.parent.parent / cold.directory.name / 'forward' / 'src' / 'uif' / MODULE
        member = _json(_read(manifest_path, approval['manifest_sha256']))['members'][str(target)]
        require(member['role'] == 'shared' and type(row) is dict
                and set(row) == {'target', 'before', 'after', 'custody'}
                and row['before'] == member['forward']['artifact']['sha256']
                and row['custody'] == member['forward']['custody']
                and row['target'] == str(target) and pinned_sha(row['after']) != row['before']
                and _read(target, row['before'], row['custody']), 'foo_feed_schedule_preimage')
        self.cold, self.folder, self.approval, self.pin, self.files = cold, folder, approval, pin, files
        self.placed, self.receipts, self.terminal_processes = set(), {}, None
        self.staging = set()
