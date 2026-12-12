"""Collect current evidence for the independent Foo plan-retirement reviewer."""
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))

from uif.effect_authority import pinned_sha, wire_seconds
from uif.handoff_store import digest, require, wire
from uif.stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from uif.stokowski_cloudflare.ordinary_native_evidence_transport import bind_native_publisher_source_client
from uif.stokowski_cloudflare.ordinary_provisioning import _protected_directory, _read_record_at
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_foo_author_owner_site import bind_retained_author_source_reader
from uif.stokowski_foo_expired_plan import (
    _completion_name, _document, _grant, _head, _heads, _rotation, rotation_successor_leaf,
)
from uif.stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from uif.stokowski_foo_retirement_custody import _retirement_custody_inventory
from uif.stokowski_foo_retirement_fence import SCHEMA, retirement_lock
from uif.stokowski_foo_retirement_readback import _native_state, _paused_holds
from uif.stokowski_foo_retirement_owner import (
    ENROLLMENT_SCHEMA, RetirementOwner, _observe_participant, _path, _pinned,
)
from uif.stokowski_foo_retirement_stores import verify_retirement_stores


@dataclass(frozen=True)
class RotationEvidence:
    rotation_sha256: str
    prior_pins: tuple
    successor_pins: tuple
    grants: tuple
    issue_identifier: str
    head_state: tuple


def _approved_pair(config, subject, roots):
    rows = tuple(protected_record(root / ('approved-' + subject + '.json')) for root in roots)
    require(all(type(row) is dict and set(row) == {'schema', 'installation_sha256', 'release_sha256',
                'subject_sha256', 'approved_policy_sha256', 'policy'}
                and (row['schema'], row['installation_sha256'], row['release_sha256'], row['subject_sha256']) ==
                ('uif.foo-approved-plan-inbox/1', config.installation_sha256, config.release_sha256, subject)
                and type(row['policy']) is dict and digest(row['policy']) == pinned_sha(row['approved_policy_sha256'])
                for row in rows), 'foo_retirement_observer_approval')
    return tuple(row['approved_policy_sha256'] for row in rows), tuple(row['policy'] for row in rows)


def _observe_rotation(config, hint, metadata, expected_sha256, observe_source, observe_retained_source, clock):
    subject = digest(asdict(hint))
    roots = _path(metadata['approval_root']), _path(metadata['stage_approval_root'])
    approval = protected_record(roots[0] / ('rotation-' + subject + '.json'))
    rotation, old_hashes, successor_pins = _rotation(config, hint, approval)
    require(digest(rotation) == pinned_sha(expected_sha256), 'foo_retirement_observer_rotation_pin')
    base_pins, base_policies = _approved_pair(config, subject, roots)
    staged = base_pins != successor_pins
    successor_policies = base_policies
    if staged:
        leaf = rotation_successor_leaf(rotation)
        staged_pins, successor_policies = _approved_pair(config, subject, tuple(root / leaf for root in roots))
        require(staged_pins == successor_pins, 'foo_retirement_observer_successor')
    with _protected_directory(config.plan_heads, 0) as plan_fd, \
            _protected_directory(config.stage_policies, 0) as stage_fd, \
            _protected_directory(config.plan_records, 0) as records_fd:
        require(_read_record_at(plan_fd, _completion_name(hint, rotation), 0) is None,
                'foo_retirement_observer_rotation_complete')
        heads = _heads(config, hint, plan_fd, stage_fd, old_hashes, successor_pins)
        observed = [head.observe() for head in heads]
        old_heads = tuple(_document(state[2]) for state in observed)
        prior_hint = OrdinaryAdmissionCandidate(hint.project, hint.issue_id, old_heads[0].get('scope_sha256'))
        prior_pins = tuple(pinned_sha(head.get('policy_sha256')) for head in old_heads)
        require(all(old != new for old, new in zip(prior_pins, successor_pins)), 'foo_retirement_observer_prior')
        prior_policies = []
        for state, pin, records, fd in zip(observed, prior_pins, (config.plan_records, None), (records_fd, stage_fd)):
            raw = _read_record_at(fd, 'policy-' + pin + '.json', 0)
            require(state[2] == _head(prior_hint, config.installation_sha256, pin, plan_records=records)
                    and raw is not None, 'foo_retirement_observer_prior')
            prior_policies.append(_document(raw))
        if staged:
            require(prior_hint == hint and prior_pins == base_pins and tuple(prior_policies) == base_policies,
                    'foo_retirement_observer_incumbent')
        retiring = [current == old for current, _, old in observed]
        if not all(retiring):
            require(all(archived is not None for _, archived, _ in observed)
                    and not any(current == head.successor for (current, _, _), head in zip(observed, heads)),
                    'foo_retirement_observer_partial')
        prior, old_identifier = _grant(config, prior_hint, prior_policies, prior_pins,
                                       observe_retained_source, retained=True)
        successor, identifier = _grant(config, hint, successor_policies, successor_pins, observe_source)
        deadline = min(wire_seconds(rotation['valid_until']), successor.first.valid_until)
        expired = wire_seconds(rotation['prior_valid_until'])
        require(old_identifier == identifier and re.fullmatch(r'UIF-[1-9][0-9]*', identifier)
                and prior.first.valid_until == expired and expired <= clock().timestamp() < deadline,
                'foo_retirement_observer_rotation_window')
        require([head.observe() for head in heads] == observed, 'foo_retirement_observer_head_changed')
    return RotationEvidence(expected_sha256, prior_pins, successor_pins, (prior.first, successor.first),
                            identifier, tuple((current is not None, archive is not None)
                                              for current, archive, _ in observed))


def _source_arguments(identity, references):
    proc = Path('/proc') / str(identity['pid']) / 'cmdline'
    with proc.open('rb') as stream:
        raw = stream.read(65_537)
    require(0 < len(raw) <= 65_536 and raw.endswith(b'\0') and sha256(raw).hexdigest() == identity['argv_sha256'],
            'foo_retirement_observer_source_arguments')
    args = raw[:-1].split(b'\0')
    for name, reference in references.items():
        for suffix, value in (('', reference['path']), ('-sha256', reference['sha256'])):
            flag = ('--' + name + suffix).encode()
            matches = [arg.split(b'=', 1)[1] if arg.startswith(flag + b'=') else args[index + 1]
                       for index, arg in enumerate(args[:-1]) if arg == flag or arg.startswith(flag + b'=')]
            # An equals-form option may occupy the final argument.
            if args[-1].startswith(flag + b'='):
                matches.append(args[-1].split(b'=', 1)[1])
            require(args[-1] != flag and matches == [os.fsencode(value)], 'foo_retirement_observer_source_arguments')


def observe(*, references, issue_id, scope_sha256, rotation_sha256, clock=lambda: datetime.now(timezone.utc)):
    """Observe guarded absence and custody twice. Emit evidence, never an approval."""
    require(os.getresuid() == (0, 0, 0), 'foo_retirement_observer_uid')
    hint = OrdinaryAdmissionCandidate('UIF', issue_id, scope_sha256)
    configuration_ref = references['configuration']
    config = read_foo_normal_owner_configuration(_path(configuration_ref['path']), configuration_ref['sha256'])
    profile, metadata = (_pinned(references[name]) for name in ('profile', 'metadata'))
    require((profile.get('schema'), profile.get('installation_sha256'), profile.get('release_sha256')) ==
            ('uif.foo-normal-source-owner-profile/1', config.installation_sha256, config.release_sha256)
            and metadata.get('schema') == 'uif.foo-source-metadata/1'
            and metadata.get('owner_sha256') == configuration_ref['sha256']
            and metadata.get('source_profile_sha256') == references['profile']['sha256'],
            'foo_retirement_observer_source_profile')
    reference = references['retirement-enrollment']
    owner = RetirementOwner(config, profile, reference['path'], reference['sha256'])
    current_source = bind_native_publisher_source_client(endpoint=config.native_workspace_endpoint,
                                                         release_sha256=config.release_sha256)
    retained_source = bind_retained_author_source_reader(owner.records)
    enrolled = owner.enrollment
    uids = dict(native=config.native_workspace_endpoint.uid, control=config.control_endpoint.uid)
    expected_fence = dict(schema=SCHEMA, installation_sha256=config.installation_sha256,
                          release_sha256=config.release_sha256)

    def snapshot():
        require(_pinned(reference, schema=ENROLLMENT_SCHEMA) == enrolled
                and _pinned(enrolled['control_material']) == owner.control
                and _pinned(enrolled['native_material']) == owner.native and _pinned(references['metadata']) == metadata
                and _pinned(references['profile']) == profile
                and read_foo_normal_owner_configuration(_path(configuration_ref['path']), configuration_ref['sha256']) == config,
                'foo_retirement_observer_drift')
        participants = {role: _observe_participant(role, unit, uids.get(role, 0), owner.fence,
                        owner.databases.get(role), enrolled) for role, unit in enrolled['units'].items()}
        require(len({row['pid'] for row in participants.values()}) == len(participants)
                and len({row['invocation'] for row in participants.values()}) == len(participants),
                'foo_retirement_observer_participants')
        _source_arguments(participants['source'], references)
        rotation = _observe_rotation(config, hint, metadata, rotation_sha256, current_source, retained_source, clock)
        identifier = rotation.issue_identifier
        holds = _paused_holds(_native_state(participants['native']['pid']), issue_id, identifier)
        require(verify_retirement_stores(databases=owner.databases, issue_id=issue_id,
                installation=config.installation_sha256, epoch=owner.control['coordinator_epoch']) is True,
                'foo_retirement_observer_stores')
        inventory = _retirement_custody_inventory(config=config, hint=hint, control=owner.control,
            native=owner.native, issue_identifier=identifier, grants=rotation.grants)
        return participants, rotation, holds, inventory

    with retirement_lock(exclusive=False) as current:
        require(current() == expected_fence, 'foo_retirement_observer_fence')
        participants, rotation, holds, inventory = first = snapshot()
        require(snapshot() == first and current() == expected_fence, 'foo_retirement_observer_changed')
    return dict(schema='uif.foo-retirement-clearance-evidence/1', status='observed', effects=False,
                subject_sha256=digest(asdict(hint)), rotation_sha256=rotation.rotation_sha256,
                enrollment_sha256=reference['sha256'], issue_identifier=rotation.issue_identifier,
                participants=participants, holds_sha256=digest(holds), inventory_sha256=digest(inventory),
                paused_project_count=len(holds['projects']), held_settlement_count=len(holds['settling']),
                held_retry_count=len(holds['retries']), opaque_native_count=len(inventory['opaque_native_directories']),
                opaque_source_bundle_count=len(inventory['opaque_source_bundles']),
                prior_policy_sha256=list(rotation.prior_pins), successor_policy_sha256=list(rotation.successor_pins))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    names = ('configuration', 'profile', 'metadata', 'retirement-enrollment')
    for name in names:
        parser.add_argument('--' + name, type=Path, required=True)
        parser.add_argument('--' + name + '-sha256', required=True)
    for name in ('issue-id', 'scope-sha256', 'rotation-sha256'):
        parser.add_argument('--' + name, required=True)
    args = vars(parser.parse_args(argv))
    references = {}
    for name in names:
        key = name.replace('-', '_')
        references[name] = dict(path=str(args.pop(key)), sha256=args.pop(key + '_sha256'))
    print(wire(observe(references=references, **args)).decode())


if __name__ == '__main__':
    main()
