"""Exact, replayable normal-to-normal disk selection; no manager mutation."""
from dataclasses import asdict, dataclass, fields

import commit_commissioned_normal_selection as first
import commissioned_normal_service as normal
import guarded_service_upgrade as guard
import read_normal_effective_state as effective
from stage_commissioned_normal_runtime import NormalRuntimeStageApproval


@dataclass(frozen=True)
class UpgradeOriginal:
    operation_id: str
    prior_original_sha256: str
    prior_selector_sha256: str
    prior_normal_dropin_sha256: str
    staged: NormalRuntimeStageApproval
    approved_normal_selector_sha256: str
    approved_normal_dropin_sha256: str
    prior_effective: effective.NormalEffectiveOriginal
    effective_original: effective.NormalEffectiveOriginal


def encode_upgrade_original(original):
    guard.require(type(original) is UpgradeOriginal, 'expected typed normal upgrade original')
    return guard.encode({'schema': 'uif.foo-normal-upgrade-original/1', 'original': asdict(original)})


def decode_upgrade_original(raw, expected_sha256):
    guard.require(type(raw) is bytes and 0 < len(raw) <= guard.MAX_RECORD
                  and guard.hash_pin(expected_sha256) and guard.digest(raw) == expected_sha256,
                  'upgrade original pin differs')
    wire = guard.record(raw, ('schema', 'original'))
    guard.require(wire['schema'] == 'uif.foo-normal-upgrade-original/1', 'upgrade schema differs')

    def values(node, cls):
        guard.require(type(node) is dict and node.keys() == {f.name for f in fields(cls)},
                      'upgrade original fields differ')
        return node.copy()

    data = values(wire['original'], UpgradeOriginal)
    data['staged'] = NormalRuntimeStageApproval(**values(data['staged'], NormalRuntimeStageApproval))
    for key in ('prior_effective', 'effective_original'):
        item = values(data[key], effective.NormalEffectiveOriginal)
        for name in ('conditions', 'asserts'):
            guard.require(type(item[name]) is list and all(type(row) is list for row in item[name]),
                          'upgrade predicate encoding differs')
            item[name] = tuple(map(tuple, item[name]))
        data[key] = effective.NormalEffectiveOriginal(**item)
    result = UpgradeOriginal(**data)
    guard.require(encode_upgrade_original(result) == raw, 'upgrade original not canonical')
    return result


def _target(original, selector, dropin):
    guard.require(type(original) is UpgradeOriginal and type(original.staged) is NormalRuntimeStageApproval
                  and all(guard.hash_pin(x) for x in (
                      original.operation_id, original.prior_original_sha256,
                      original.prior_selector_sha256, original.prior_normal_dropin_sha256,
                      original.approved_normal_selector_sha256, original.approved_normal_dropin_sha256,
                      original.staged.operation_id, original.staged.archive_sha256,
                      original.staged.members_sha256, original.staged.prior_dropin_sha256,
                      original.staged.prior_selection_sha256)),
                  'upgrade original pins differ')
    for value in (original.prior_effective, original.effective_original):
        effective.validate_observation_original(value)
    old, new = original.prior_effective, original.effective_original
    guard.require(normal.check_normal_stage(old.stage) != normal.check_normal_stage(new.stage)
                  and new.stage == str(guard.STAGES / original.staged.stage_leaf)
                  and (old.expected_dropin_sha256, old.observed_disk_dropin_sha256) ==
                      (original.prior_normal_dropin_sha256,) * 2
                  and (new.expected_dropin_sha256, new.observed_disk_dropin_sha256) ==
                      (original.approved_normal_dropin_sha256,) * 2
                  and (old.before_start_monotonic, old.before_restarts, old.conditions, old.asserts) ==
                      (new.before_start_monotonic, new.before_restarts, new.conditions, new.asserts)
                  and guard.digest(selector) == original.approved_normal_selector_sha256
                  and guard.digest(dropin) == original.approved_normal_dropin_sha256
                  and dropin == normal.render_normal_dropin(new.stage), 'upgrade target/history differs')
    keys = ('schema', 'mode', 'unit', 'stage', 'source_head', 'source_tree', 'release_sha256',
            'launcher_sha256', 'interpreter_sha256', 'authority_config_sha256')
    selected = guard.record(selector, keys)
    guard.require(selector == normal.render_normal_selection(new.stage, **{k: selected[k] for k in keys[4:]})
                  and selected['release_sha256'] == original.staged.members_sha256,
                  'upgrade selector differs from accepted closure')
    return selected


def predecessor(original, raw, selector, dropin):
    """Check the exact immutable previous selection, not a mutable disk assertion."""
    guard.require(type(raw) is bytes and guard.digest(raw) == original.prior_original_sha256,
                  'prior selection original differs')
    schema = guard.record(raw, ('schema', 'original'))['schema']
    if schema == 'uif.foo-normal-selection-original/2':
        previous = first.decode_selection_original(raw, original.prior_original_sha256)
        selected = first._validated_target(previous, selector, dropin)
        receipt_schema, suffix = 'uif.foo-normal-selection-disk-commit/1', '.normal-select'
    else:
        previous = decode_upgrade_original(raw, original.prior_original_sha256)
        selected = _target(previous, selector, dropin)
        receipt_schema, suffix = 'uif.foo-normal-upgrade-disk-commit/1', '.normal-upgrade'
    guard.require(previous.operation_id != original.operation_id
                  and guard.digest(selector) == original.prior_selector_sha256
                  and guard.digest(dropin) == original.prior_normal_dropin_sha256
                  and selected['stage'] == original.prior_effective.stage,
                  'prior accepted normal pair differs')
    receipt = guard.encode({'schema': receipt_schema, 'operation_id': previous.operation_id,
                           'intent_sha256': guard.digest(raw)})
    return previous, selected, receipt, suffix


def commit_normal_upgrade(original, selector, dropin, owner):
    selected = _target(original, selector, dropin)
    intent = encode_upgrade_original(original)
    receipt = guard.encode({'schema': 'uif.foo-normal-upgrade-disk-commit/1',
                           'operation_id': original.operation_id, 'intent_sha256': guard.digest(intent)})
    prior = original.prior_selector_sha256, original.prior_normal_dropin_sha256
    target = guard.digest(selector), guard.digest(dropin)
    intermediate = target[0], prior[1]
    with owner.selector_lock():
        def pair():
            return first._pin(owner.read_selector()), first._pin(owner.read_normal_dropin())

        def anchors():
            guard.require(owner.verify_predecessor() is True and owner.verify_staged(
                guard.encode({'schema': 'uif.foo-normal-runtime-staged/1', **vars(original.staged)}),
                selected) is True, 'upgrade immutable release provenance differs')

        def before(expected):
            anchors()
            guard.require(owner.verify_prior_effective(original.prior_effective) is True,
                          'prior normal manager is not exact stopped original')
            guard.require(pair() == expected, 'upgrade pair changed during prior observation')

        anchors()
        observed = pair()
        guard.require(observed in (prior, intermediate, target), 'foreign upgrade pair')
        retained = owner.read_intent(original.operation_id)
        retained_receipt = owner.read_disk_receipt(original.operation_id)
        guard.require(retained_receipt is None or (retained == intent and retained_receipt == receipt),
                      'upgrade receipt lacks matching original')
        if retained is None:
            guard.require(observed == prior, 'changed upgrade pair lacks original intent')
            before(prior)
            owner.persist_intent_once(original.operation_id, intent)
        guard.require(owner.read_intent(original.operation_id) == intent, 'different upgrade original')
        owner.sync_intent_parent(original.operation_id)
        guard.require(owner.read_intent(original.operation_id) == intent, 'upgrade intent changed')
        if observed == prior:
            before(prior)
            owner.publish_selector(prior[0], selector)
            observed = pair()
        if observed == intermediate:
            owner.sync_selector_parent()
            before(intermediate)
            owner.publish_normal_dropin(prior[1], dropin)
            observed = pair()
        guard.require(observed == target and pair() == target, 'upgrade target differs')
        anchors()
        owner.sync_target_parents()
        if owner.read_disk_receipt(original.operation_id) is None:
            owner.persist_disk_receipt_once(original.operation_id, receipt)
        guard.require(owner.read_disk_receipt(original.operation_id) == receipt, 'upgrade receipt differs')
        owner.sync_disk_receipt_parent(original.operation_id)
        manager = owner.observe_effective_normal(original.effective_original)
        anchors()
        guard.require(pair() == target and owner.read_intent(original.operation_id) == intent
                      and owner.read_disk_receipt(original.operation_id) == receipt,
                      'upgrade changed during manager observation')
        return {'status': 'normal_pair_committed_on_disk', 'operation_id': original.operation_id,
                'receipt_sha256': guard.digest(receipt), 'manager': manager,
                'installation_accepted': False, 'native_startup_verified': False}
