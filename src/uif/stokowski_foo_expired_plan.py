"""Retire one independently approved expired Foo plan/stage pair."""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import os
from uuid import UUID

from .effect_authority import pinned_sha, wire_seconds
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_provisioning import (
    PROVISIONING_LIMIT, _protected_directory, _publish_at, _read_record_at,
)
from .stokowski_control_normal_delivery import NormalDeliveryGrant
from .stokowski_foo_writable_policy import _CONTROL_HEAD, _approved_foo_plan_from_envelope

_SCHEMA = 'uif.foo-approved-expired-plan-rotation/1'
_STAGE_HEAD = 'uif.foo-normal-stage-policy-head/1'


def _document(raw):
    return decode(raw, limit=PROVISIONING_LIMIT)


def _head(hint, installation, policy_pin, *, plan_records=None):
    fields = dict(schema=_STAGE_HEAD, installation_sha256=installation,
        issue_id=hint.issue_id, scope_sha256=hint.scope_sha256, policy_sha256=policy_pin)
    if plan_records is not None:
        fields.update(schema=_CONTROL_HEAD,
            policy_path=str(plan_records / f'policy-{policy_pin}.json'))
    return wire(fields)


def _grant(config, hint, documents, pins, observe_source, *, retained=False):
    require(type(documents[0].get('entries')) is list and len(documents[0]['entries']) == 1,
            'foo_expired_plan_policy')
    found = _approved_foo_plan_from_envelope(envelope=documents[0], hint=hint,
        policy_pin=pins[0], installation=config.installation_sha256,
        workspace_root=config.workspace_root, observe_source=observe_source, retained=retained)
    require(found is not None, 'foo_expired_plan_policy')
    plan = found[0]
    source = plan.checkout.plan.attempt.source
    require(source.base == source.head, 'foo_expired_plan_source')
    stage = documents[1]
    require(stage.keys() == {'schema', 'installation_sha256', 'entries'}
            and stage['schema'] == 'uif.normal-delivery-policy/1'
            and stage['installation_sha256'] == config.installation_sha256
            and digest(stage) == pins[1] and type(stage['entries']) is list
            and len(stage['entries']) == 1, 'foo_expired_stage_policy')
    entry = stage['entries'][0]
    require(type(entry) is dict and entry.keys() == {'issue_id', 'scope_sha256',
            'author_grant_sha256', 'request_id', 'stage_attempts', 'allow_comments', 'allow_uploads'}
            and (entry['issue_id'], entry['scope_sha256'], entry['author_grant_sha256'])
                == (hint.issue_id, hint.scope_sha256, digest(plan.grant.body()['grant']))
            and type(entry['stage_attempts']) is list
            and all(type(row) is list for row in entry['stage_attempts']), 'foo_expired_stage_binding')
    return NormalDeliveryGrant(plan.grant, entry['request_id'],
        tuple(tuple(row) for row in entry['stage_attempts']), entry['allow_comments'],
        entry['allow_uploads']), plan.checkout.plan.issue_identifier


@dataclass(frozen=True)
class _Head:
    fd: int
    name: str
    archive: str
    old_sha256: str
    successor: bytes

    def observe(self):
        current = _read_record_at(self.fd, self.name, 0)
        archived = _read_record_at(self.fd, self.archive, 0)
        old = current if archived is None else archived
        require(old is not None and sha256(old).hexdigest() == self.old_sha256
                and current in (None, old, self.successor), 'foo_expired_plan_head_changed')
        return current, archived, old


def rotation_successor_leaf(rotation):
    """Content-bound subdirectory shared by the immutable successor inboxes."""
    require(type(rotation) is dict and {'subject_sha256', 'plan_policy_sha256',
        'stage_policy_sha256'} <= rotation.keys(), 'foo_expired_plan_rotation_successor')
    return 'rotation-' + digest({key: pinned_sha(rotation[key]) for key in
        ('subject_sha256', 'plan_policy_sha256', 'stage_policy_sha256')})


def _rotation(config, hint, approval):
    installation, release = pinned_sha(config.installation_sha256), pinned_sha(config.release_sha256)
    subject = digest(dict(project=hint.project, issue_id=hint.issue_id, scope_sha256=hint.scope_sha256))
    rotation = _document(wire(approval))
    require(rotation.keys() == {'schema', 'installation_sha256', 'release_sha256', 'subject_sha256',
            'prior_plan_head_sha256', 'prior_stage_head_sha256', 'prior_valid_until',
            'plan_policy_sha256', 'stage_policy_sha256', 'valid_until'}
            and (rotation['schema'], rotation['installation_sha256'], rotation['release_sha256'],
                 rotation['subject_sha256']) == (_SCHEMA, installation, release, subject),
            'foo_expired_plan_rotation')
    old_hashes = tuple(pinned_sha(rotation[k]) for k in
        ('prior_plan_head_sha256', 'prior_stage_head_sha256'))
    successor_pins = tuple(pinned_sha(rotation[k]) for k in ('plan_policy_sha256', 'stage_policy_sha256'))
    return rotation, old_hashes, successor_pins


def _heads(config, hint, plan_fd, stage_fd, old_hashes, successor_pins):
    return tuple(_Head(
        fd, name, f'expired-{hint.issue_id}-{old_pin}.json', old_pin,
        _head(hint, config.installation_sha256, new_pin, plan_records=records))
        for fd, name, old_pin, new_pin, records in zip(
            (plan_fd, stage_fd), (f'{hint.issue_id}.json', f'head-{hint.issue_id}.json'),
            old_hashes, successor_pins, (config.plan_records, None)))


def _completion_name(hint, rotation):
    return f'rotated-{hint.issue_id}-{digest(rotation)}.json'


def observe_foo_expired_plan_completion(config, hint, approval):
    """Recognize the exact durable guarded retirement before staged adoption."""
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF'
            and str(UUID(hint.issue_id)) == hint.issue_id, 'foo_expired_plan_owner')
    rotation, old_hashes, successor_pins = _rotation(config, hint, approval)
    with _protected_directory(config.plan_heads, 0) as plan_fd:
        receipt = _read_record_at(plan_fd, _completion_name(hint, rotation), 0)
        if receipt is None:
            return False
        require(receipt == wire(rotation), 'foo_expired_plan_completion')
        with _protected_directory(config.stage_policies, 0) as stage_fd:
            for head in _heads(config, hint, plan_fd, stage_fd, old_hashes, successor_pins):
                current, archive, _ = head.observe()
                require(archive is not None and current in (None, head.successor),
                        'foo_expired_plan_completion')
    return True


def reconcile_foo_expired_plan(*, config, hint, read_rotation, read_successor, observe_source,
                               observe_retained_source, guard, clock, retained_inbox_pins=None):
    """Archive exact expired heads before removing them for create-only adoption.

    Both readers are enrolled protected readers. The rotation reader returns the
    independently approved original or None. The successor reader returns the
    normal (plan, stage) approval envelopes. The owner holds sole metadata write
    custody. guard(hint, rotation, grants, identifiers) must hold the authority's exclusion for both
    old and new work throughout retirement and yield a callable which rechecks
    absence of claims, placements and in-flight steps. A missing capability
    cannot authorize retirement. This step only retires heads.
    """
    require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF'
            and str(UUID(hint.issue_id)) == hint.issue_id and callable(read_rotation),
            'foo_expired_plan_owner')
    approval = read_rotation()
    if approval is None:
        return False
    require(os.getresuid() == (0, 0, 0) and (retained_inbox_pins is None or type(retained_inbox_pins) is tuple
                 and len(retained_inbox_pins) == 2
                 and all(pinned_sha(pin) for pin in retained_inbox_pins))
            and all(callable(port) for port in
                (read_successor, observe_source, observe_retained_source, guard, clock)),
            'foo_expired_plan_dependencies')
    installation = config.installation_sha256
    rotation, old_hashes, successor_pins = _rotation(config, hint, approval)
    subject, release = rotation['subject_sha256'], rotation['release_sha256']
    expired_at, deadline = wire_seconds(rotation['prior_valid_until']), wire_seconds(rotation['valid_until'])

    def successor_approvals():
        rows = read_successor()
        require(type(rows) in (tuple, list) and len(rows) == 2, 'foo_expired_plan_successor')
        return tuple(_document(wire(row)) for row in rows)

    approvals = successor_approvals()
    for row, pin in zip(approvals, successor_pins):
        require(row.keys() == {'schema', 'installation_sha256', 'release_sha256', 'subject_sha256',
                               'approved_policy_sha256', 'policy'}
                and (row['schema'], row['installation_sha256'], row['release_sha256'],
                     row['subject_sha256'], row['approved_policy_sha256']) ==
                    ('uif.foo-approved-plan-inbox/1', installation, release, subject, pin)
                and type(row['policy']) is dict and digest(row['policy']) == pin,
                'foo_expired_plan_successor')
    successor_grant, new_identifier = _grant(config, hint, tuple(row['policy'] for row in approvals),
                             successor_pins, observe_source)

    def valid_window():
        now = clock()
        require(type(now) is datetime and now.utcoffset() is not None
                and expired_at <= now.timestamp() < min(deadline, successor_grant.first.valid_until),
                'foo_expired_plan_window')

    valid_window()
    with _protected_directory(config.plan_heads, 0) as plan_fd, \
            _protected_directory(config.stage_policies, 0) as stage_fd, \
            _protected_directory(config.plan_records, 0) as policy_fd:
        plan_head, stage_head = heads = _heads(config, hint, plan_fd, stage_fd,
                                                old_hashes, successor_pins)
        selected = [head.observe() for head in heads]
        old_plan, old_stage = (_document(selected[i][2]) for i in range(2))
        prior_hint = OrdinaryAdmissionCandidate(hint.project, hint.issue_id,
                                               pinned_sha(old_plan.get('scope_sha256')))
        prior_pins = tuple(pinned_sha(row.get('policy_sha256')) for row in (old_plan, old_stage))
        require((retained_inbox_pins is None
                    or prior_hint == hint and prior_pins == retained_inbox_pins)
                and all(prior != successor for prior, successor in zip(prior_pins, successor_pins))
                and selected[0][2] == _head(prior_hint, installation, prior_pins[0],
                                           plan_records=config.plan_records)
                and selected[1][2] == _head(prior_hint, installation, prior_pins[1]),
                'foo_expired_plan_prior_head')
        old_locations = ((policy_fd, f'policy-{prior_pins[0]}.json'),
                         (stage_fd, f'policy-{prior_pins[1]}.json'))
        old_raws = tuple(_read_record_at(fd, name, 0) for fd, name in old_locations)
        require(all(raw is not None for raw in old_raws), 'foo_expired_plan_prior_policy')
        prior_grant, old_identifier = _grant(config, prior_hint, tuple(_document(raw) for raw in old_raws),
                             prior_pins, observe_retained_source, retained=True)
        require(prior_grant.first.valid_until == expired_at, 'foo_expired_plan_prior_expiry')
        retiring = [current == old for current, _, old in selected]
        if not all(retiring):
            require(all(archived is not None for _, archived, _ in selected)
                    and not (retiring[0] and selected[1][0] == stage_head.successor)
                    and not (retiring[1] and selected[0][0] == plan_head.successor),
                    'foo_expired_plan_incomplete_archive')

        def current(check):
            require(callable(check) and check() is True and read_rotation() == rotation
                    and successor_approvals() == approvals
                    and tuple(_read_record_at(fd, name, 0) for fd, name in old_locations) == old_raws,
                    'foo_expired_plan_changed_or_busy')
            valid_window()

        require(old_identifier == new_identifier, 'foo_expired_plan_identifier')
        exclusion = guard(hint, _document(wire(rotation)),
                          (prior_grant.first, successor_grant.first), (old_identifier, new_identifier))
        require(hasattr(exclusion, '__enter__') and hasattr(exclusion, '__exit__'),
                'foo_expired_plan_exclusion')
        with exclusion as check:
            current(check)
            # Reauthenticate the two sources after acquiring the fence.
            require(_grant(config, hint, tuple(row['policy'] for row in approvals),
                           successor_pins, observe_source) == (successor_grant, new_identifier)
                    and _grant(config, prior_hint, tuple(_document(raw) for raw in old_raws),
                               prior_pins, observe_retained_source, retained=True)
                        == (prior_grant, old_identifier), 'foo_expired_plan_source_changed')
            require([head.observe() for head in heads] == selected, 'foo_expired_plan_head_changed')
            for head, (_, archived, old) in zip(heads, selected):
                if archived is None:
                    current(check)
                    require(_read_record_at(head.fd, head.name, 0) == old, 'foo_expired_plan_head_changed')
                    _publish_at(head.fd, head.archive, old, 0)
                os.fsync(head.fd)
            require([head.observe() for head in heads] ==
                    [(live, old, old) for live, _, old in selected], 'foo_expired_plan_archive')
            for head, (live, _, old), remove in zip(heads, selected, retiring):
                if remove:
                    current(check)
                    require(head.observe() == (live, old, old), 'foo_expired_plan_head_changed')
                    os.unlink(head.name, dir_fd=head.fd)
                    os.fsync(head.fd)
            current(check)
            require([head.observe() for head in heads] ==
                    [(None if remove else live, old, old)
                        for (live, _, old), remove in zip(selected, retiring)],
                    'foo_expired_plan_head_readback')
            if retained_inbox_pins is not None:
                _publish_at(plan_fd, _completion_name(hint, rotation), wire(rotation), 0)
    return True
