"""Import an independently retained SOURCE metadata approval into its existing inboxes.

The enrolled protected owner supplies the decision and its independently
retained canonical SHA-256, plus the existing SOURCE enrollment pins. The
decision schema is uif.foo-source-metadata-approval/1 and carries metadata_sha256,
the exact plan and stage inbox records, and first_standing_source (null for
refill). Same-scope rotation additionally requires --rotation-sha256 for
the existing protected rotation original. Successors are retained in separate
enrolled inbox directories. A detached metadata proposal is not an input.

This command retains only create-once approval inputs. The existing Native source reader checks
the current canonical ref and streams the retained bundle before new inputs
are written. SOURCE independently validates and consumes the approvals.
"""
import argparse
from contextlib import ExitStack
from dataclasses import asdict
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))

from uif.effect_authority import pinned_sha, wire_seconds
from uif.handoff_store import decode, digest, require, wire
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_control_inputs import _absolute, _plan
from uif.stokowski_cloudflare.ordinary_native_evidence_transport import bind_native_publisher_source_client
from uif.stokowski_cloudflare.ordinary_provisioning import (
    PROVISIONING_LIMIT, _protected_directory, _publish_at, _read_record_at,
)
from uif.stokowski_cloudflare.ordinary_standing_source import SourceAuthority, parse_standing_source
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_control_normal_delivery import NormalDeliveryGrant
from uif.stokowski_foo_checkout_refresh_approval import _retain
from uif.stokowski_foo_expired_plan import _head, _rotation, rotation_successor_leaf
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from uif.stokowski_foo_plan_ready import Selection
from uif.stokowski_foo_writable_policy import _approved_foo_plan_from_envelope
from uif.stokowski_native_author_receipt import _approved_paths

_APPROVAL = 'uif.foo-approved-plan-inbox/1'
_FIRST = 'uif.foo-approved-first-standing-source/1'
_STANDING = 'uif.ordinary-standing-source/1'


def _fields(row, expected, reason):
    require(type(row) is dict and row.keys() == expected, reason)


def _optional_record(path):
    try:
        return protected_record(path)
    except FileNotFoundError:
        return None


def _decision_records(row, *, config, metadata_pin):
    _fields(row, {'schema', 'metadata_sha256', 'plan', 'stage', 'first_standing_source'},
            'foo_metadata_import_decision')
    require((row['schema'], row['metadata_sha256']) ==
            ('uif.foo-source-metadata-approval/1', metadata_pin), 'foo_metadata_import_decision')

    plan, stage, first = row['plan'], row['stage'], row['first_standing_source']
    installation, release = config.installation_sha256, config.release_sha256
    for approval, schema in ((plan, 'uif.foo-writable-author-policy/1'),
                             (stage, 'uif.normal-delivery-policy/1')):
        _fields(approval, {'schema', 'installation_sha256', 'release_sha256', 'subject_sha256',
                          'approved_policy_sha256', 'policy'}, 'foo_metadata_import_approval')
        require((approval['schema'], approval['installation_sha256'], approval['release_sha256']) ==
                (_APPROVAL, installation, release)
                and pinned_sha(approval['approved_policy_sha256']) == digest(approval['policy']),
                'foo_metadata_import_approval')
        policy = approval['policy']
        _fields(policy, {'schema', 'installation_sha256', 'entries'}, 'foo_metadata_import_policy')
        require((policy['schema'], policy['installation_sha256']) == (schema, installation)
                and type(policy['entries']) is list and len(policy['entries']) == 1,
                'foo_metadata_import_policy')

    author = plan['policy']['entries'][0]
    delivery = stage['policy']['entries'][0]
    _fields(author, {'ordinary', 'approved_paths', 'decision_sha256'}, 'foo_metadata_import_author')
    _fields(delivery, {'issue_id', 'scope_sha256', 'author_grant_sha256', 'request_id',
                      'stage_attempts', 'allow_comments', 'allow_uploads'}, 'foo_metadata_import_stage')
    ordinary = _plan(author['ordinary'])
    pinned_sha(author['decision_sha256'])
    attempt = ordinary.plan.attempt
    source = attempt.source
    hint = OrdinaryAdmissionCandidate(ordinary.plan.project, attempt.scope.key.issue_id, attempt.scope_sha256)
    require((hint.project, ordinary.plan.stage, source.repository, source.branch, source.head,
             ordinary.installation_sha256, ordinary.workspace_root) ==
            ('UIF', 'investigate', 'maldous/uif', 'develop', source.base,
             installation, config.workspace_root)
            and attempt.previous is None and attempt.first_intent_sha256 is None
            and (ordinary.grant.attempt_id,) == attempt.attempts
            and attempt.expected_grant_sha256 in (None, digest(ordinary.grant.body()['grant']))
            and type(author['approved_paths']) is list
            and all(type(path) is str for path in author['approved_paths']),
            'foo_metadata_import_author')
    _approved_paths(author['approved_paths'])
    subject = digest(asdict(hint))
    require(plan['subject_sha256'] == stage['subject_sha256'] == subject
            and (delivery['issue_id'], delivery['scope_sha256'], delivery['author_grant_sha256']) ==
                (hint.issue_id, hint.scope_sha256, digest(ordinary.grant.body()['grant']))
            and type(delivery['stage_attempts']) is list
            and all(type(pair) is list for pair in delivery['stage_attempts']), 'foo_metadata_import_pair')
    NormalDeliveryGrant(ordinary.grant, delivery['request_id'], tuple(tuple(pair) for pair in
                        delivery['stage_attempts']), delivery['allow_comments'], delivery['allow_uploads'])

    if first is not None:
        _fields(first, {'schema', 'installation_sha256', 'release_sha256', 'selection',
                        'predecessor_sha256', 'source'}, 'foo_metadata_import_first')
        selection = Selection(installation, hint.project, hint.issue_id, hint.scope_sha256,
                              digest(asdict(source)), plan['approved_policy_sha256'],
                              stage['approved_policy_sha256'])
        require(first == dict(schema=_FIRST, installation_sha256=installation, release_sha256=release,
                    selection=asdict(selection), predecessor_sha256=pinned_sha(first['predecessor_sha256']),
                    source=asdict(source)), 'foo_metadata_import_first')
    return 'approved-' + subject + '.json', hint, source, ordinary.grant.valid_until, plan, stage, first


def _first_current(first, source_root, publication_journal):
    selected = protected_record(source_root / 'UIF.json')
    parse_standing_source(selected, 'UIF', SourceAuthority('maldous/uif'))
    original = _optional_record(publication_journal / 'first-standing-source.original')
    target = dict(schema=_STANDING, project='UIF', source=first['source'])
    require(selected['schema'] == _STANDING and (original is None or original == first)
            and not any(name.endswith(('.publish-intent', '.published'))
                        for name in os.listdir(publication_journal))
            and (digest(selected) == first['predecessor_sha256'] or original == first and selected == target),
            'foo_metadata_import_first_original')


def _rotation_input(*, path, original_pin, config, hint, plan_pin, stage_pin):
    approval = protected_record(path)
    require(digest(approval) == pinned_sha(original_pin), 'foo_metadata_import_rotation')
    rotation, _, pins = _rotation(config, hint, approval)
    require(pins == (plan_pin, stage_pin), 'foo_metadata_import_rotation')
    require(wire_seconds(rotation['prior_valid_until']) < wire_seconds(rotation['valid_until']),
            'foo_metadata_import_rotation_window')
    return rotation, rotation_successor_leaf(rotation)


def _rotation_prior(config, hint, rotation, incumbents):
    require(rotation['prior_valid_until'] <= time.time() < rotation['valid_until'],
            'foo_metadata_import_rotation_window')
    with _protected_directory(config.plan_heads, 0) as plan_head, \
            _protected_directory(config.stage_policies, 0) as stage_head, \
            _protected_directory(config.plan_records, 0) as plan_records:
        bindings = (
                (plan_head, hint.issue_id + '.json', rotation['prior_plan_head_sha256'],
                 rotation['plan_policy_sha256'], config.plan_records, plan_records),
                (stage_head, 'head-' + hint.issue_id + '.json', rotation['prior_stage_head_sha256'],
                 rotation['stage_policy_sha256'], None, stage_head))
        for (fd, name, head_pin, successor_pin, records, record_fd), incumbent in zip(
                bindings, incumbents, strict=True):
            raw = _read_record_at(fd, name, 0)
            require(raw is not None and sha256(raw).hexdigest() == head_pin,
                    'foo_metadata_import_rotation_head')
            old_pin = pinned_sha(decode(raw).get('policy_sha256'))
            require(old_pin != successor_pin
                    and raw == _head(hint, config.installation_sha256, old_pin, plan_records=records),
                    'foo_metadata_import_rotation_head')
            prior = _read_record_at(record_fd, 'policy-' + old_pin + '.json', 0)
            require(prior is not None and sha256(prior).hexdigest() == old_pin,
                    'foo_metadata_import_rotation_policy')
            document = decode(prior, limit=PROVISIONING_LIMIT)
            require(incumbent == wire(dict(schema=_APPROVAL,
                    installation_sha256=config.installation_sha256, release_sha256=config.release_sha256,
                    subject_sha256=rotation['subject_sha256'], approved_policy_sha256=old_pin,
                    policy=document)), 'foo_metadata_import_rotation_incumbent')
            if records is not None:
                require(type(document.get('entries')) is list and len(document['entries']) == 1,
                        'foo_metadata_import_rotation_policy')
                author = document['entries'][0]
                require(type(author) is dict and type(author.get('ordinary')) is dict,
                        'foo_metadata_import_rotation_policy')
                old = _plan(author['ordinary'])
                require(old.grant.valid_until == rotation['prior_valid_until'],
                        'foo_metadata_import_rotation_expiry')


def _make_rotation_directories(plan_fd, stage_fd, leaf):
    for fd in (plan_fd, stage_fd):
        try:
            os.mkdir(leaf, mode=0o755, dir_fd=fd)
        except FileExistsError:
            pass
        else:
            # The owner may use a restrictive umask. Change only the
            # directory this operation just created.
            child = os.open(leaf, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                            dir_fd=fd)
            try:
                os.fchmod(child, 0o755)
                os.fsync(child)
            finally:
                os.close(child)
            os.fsync(fd)


def adopt(*, configuration, configuration_sha256, source_profile, source_profile_sha256,
          metadata, metadata_sha256, decision, decision_sha256, rotation_sha256=None):
    """Verify the current protected enrollment and import the same approval on retry."""
    require(os.getresuid() == (0, 0, 0), 'foo_metadata_import_owner')
    config_pin, profile_pin, metadata_pin, decision_pin = (
        pinned_sha(pin) for pin in (configuration_sha256, source_profile_sha256,
                                    metadata_sha256, decision_sha256))
    config = read_foo_normal_owner_configuration(configuration, config_pin)
    source = protected_record(source_profile)
    enrollment = protected_record(metadata)
    approved = protected_record(decision)
    require((digest(source), digest(enrollment), digest(approved)) ==
            (profile_pin, metadata_pin, decision_pin), 'foo_metadata_import_pin')
    _fields(source, {'schema', 'installation_sha256', 'release_sha256', 'socket', 'source_unit',
        'native_unit', 'native_gid', 'source_root', 'approval_root', 'publication_journal',
        'refresh_journal'}, 'foo_metadata_import_source_profile')
    _fields(enrollment, {'schema', 'owner_sha256', 'source_profile_sha256', 'approval_root',
        'stage_approval_root', 'outbox', 'event_root'}, 'foo_metadata_import_metadata_profile')
    require((source['schema'], source['installation_sha256'], source['release_sha256']) ==
            ('uif.foo-normal-source-owner-profile/1', config.installation_sha256, config.release_sha256)
            and (enrollment['schema'], enrollment['owner_sha256'], enrollment['source_profile_sha256']) ==
                ('uif.foo-source-metadata/1', config_pin, profile_pin), 'foo_metadata_import_enrollment')
    plan_root, stage_root, outbox, events = (_absolute(enrollment[key]) for key in
        ('approval_root', 'stage_approval_root', 'outbox', 'event_root'))
    first_root, source_root, publication_journal, refresh_journal = (_absolute(source[key]) for key in
        ('approval_root', 'source_root', 'publication_journal', 'refresh_journal'))
    targets = (plan_root, stage_root, first_root)
    other_roots = (source_root, publication_journal, refresh_journal, outbox, events,
                   config.plan_heads, config.plan_records, config.stage_policies,
                   config.workspace_root, config.admission_leaves, config.publisher_journal)
    roots = targets + other_roots
    require(all(not left.is_relative_to(right) and not right.is_relative_to(left)
                for i, left in enumerate(targets) for right in roots[i+1:])
            and all(not Path(decision).is_relative_to(root) for root in roots),
            'foo_metadata_import_overlap')
    name, hint, checkout_source, valid_until, plan, stage, first = _decision_records(
        approved, config=config, metadata_pin=metadata_pin)
    plan_raw, stage_raw = wire(plan), wire(stage)
    require(max(len(plan_raw), len(stage_raw)) <= PROVISIONING_LIMIT, 'foo_metadata_import_record_size')
    observe_source = bind_native_publisher_source_client(endpoint=config.native_workspace_endpoint,
                                                         release_sha256=config.release_sha256)
    first_name = 'first-standing-source.json'
    first_path = first_root / first_name
    rotation, leaf = None, None
    if rotation_sha256 is not None:
        require(first is None, 'foo_metadata_import_rotation_not_first')
        subject = plan['subject_sha256']
        rotation_path = plan_root / ('rotation-' + subject + '.json')
        rotation, leaf = _rotation_input(path=rotation_path, original_pin=rotation_sha256,
            config=config, hint=hint, plan_pin=plan['approved_policy_sha256'],
            stage_pin=stage['approved_policy_sha256'])

    def verify(*, publishing):
        require(read_foo_normal_owner_configuration(configuration, config_pin) == config
                and protected_record(source_profile) == source and protected_record(metadata) == enrollment
                and protected_record(decision) == approved, 'foo_metadata_import_changed')
        if rotation is not None:
            require(protected_record(rotation_path) == rotation, 'foo_metadata_import_rotation_changed')
            if publishing:
                incumbents = tuple(_read_record_at(fd, name, 0) for fd in (plan_parent, stage_parent))
                _rotation_prior(config, hint, rotation, incumbents)
        if publishing:
            require(time.time() < valid_until, 'foo_metadata_import_expired')
            found = _approved_foo_plan_from_envelope(envelope=plan['policy'], hint=hint,
                policy_pin=plan['approved_policy_sha256'], installation=config.installation_sha256,
                workspace_root=config.workspace_root, observe_source=observe_source)
            require(found is not None and found[0].checkout.plan.attempt.source == checkout_source,
                    'foo_metadata_import_checkout')
        if first is not None:
            prior = _optional_record(first_path)
            require(prior is None or prior == first, 'foo_metadata_import_first_conflict')
            if publishing:
                _first_current(first, source_root, publication_journal)
            return prior == first
        return True

    with ExitStack() as stack:
        plan_parent = stack.enter_context(_protected_directory(plan_root, 0))
        stage_parent = stack.enter_context(_protected_directory(stage_root, 0))
        fcntl.flock(plan_parent, fcntl.LOCK_EX)
        plan_fd, stage_fd = plan_parent, stage_parent
        if leaf is not None:
            try:
                plan_fd = stack.enter_context(_protected_directory(plan_root / leaf, 0))
                stage_fd = stack.enter_context(_protected_directory(stage_root / leaf, 0))
            except FileNotFoundError:
                verify(publishing=True)
                # Use the already locked enrolled roots, even when one
                # successor directory survived an interrupted staging.
                _make_rotation_directories(plan_parent, stage_parent, leaf)
                plan_fd = stack.enter_context(_protected_directory(plan_root / leaf, 0))
                stage_fd = stack.enter_context(_protected_directory(stage_root / leaf, 0))
        current_plan = _read_record_at(plan_fd, name, 0)
        current_stage = _read_record_at(stage_fd, name, 0)
        require(current_plan in (None, plan_raw) and current_stage in (None, stage_raw),
                'foo_metadata_import_inbox_conflict')
        first_ready = verify(publishing=False)
        publishing = current_plan is None or current_stage is None or not first_ready
        if publishing:
            verify(publishing=True)
        if not first_ready:
            _retain(first_root, first_name, wire(first))
            require(protected_record(first_path) == first, 'foo_metadata_import_first_readback')
        # SOURCE enumerates the plan inbox. Retain its counterpart first so
        # the first listing of a new plan can see the complete approved pair.
        stage_created = _publish_at(stage_fd, name, stage_raw, 0)
        verify(publishing=publishing)
        plan_created = _publish_at(plan_fd, name, plan_raw, 0)
        require(_read_record_at(plan_fd, name, 0) == plan_raw
                and _read_record_at(stage_fd, name, 0) == stage_raw and verify(publishing=False),
                'foo_metadata_import_inbox_readback')
    result = {'decision_sha256': decision_pin, 'inbox_name': name, 'plan_created': plan_created,
              'stage_created': stage_created, 'first_standing_source': first is not None}
    if leaf is not None:
        result.update(rotation_sha256=rotation_sha256, rotation_inbox=leaf)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for member in ('configuration', 'source-profile', 'metadata', 'decision'):
        parser.add_argument('--' + member, type=Path, required=True)
        parser.add_argument('--' + member + '-sha256', required=True)
    parser.add_argument('--rotation-sha256')
    sys.stdout.buffer.write(wire(adopt(**vars(parser.parse_args()))) + b'\n')


if __name__ == '__main__':
    main()
