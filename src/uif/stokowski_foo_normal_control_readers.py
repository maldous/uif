"""Wire Foo Control to enrolled read-only inputs for fresh delivery."""
import os
from pathlib import Path
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_native_evidence_transport import bind_native_raw_candidate_client
from .stokowski_foo_writable_policy import _protected_directory, _read_record_at


def bind_fresh_control_issue_reader(*, material, read_writable_plan):
    """Observe the exact approved source through Native, not the ordinary fallback."""
    read = bind_native_raw_candidate_client(endpoint=material.native_workspace_endpoint,
        control_uid=material.control_uid, release_sha256=material.release_binding_sha256, timeout=25)

    def observe(hint):
        plan = read_writable_plan(hint)
        require(plan is not None, 'foo_normal_fresh_plan_absent')
        return read(hint, plan.checkout.plan.attempt.source)

    return observe


def bind_foo_stage_policy_head(*, directory, installation_sha256):
    """Read the enrolled per-issue stage-policy selection, not Publisher leaves."""
    installation = pinned_sha(installation_sha256)

    def resolve(hint):
        require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
                'foo_normal_stage_policy_locator')
        try:
            canonical = str(UUID(hint.issue_id))
        except ValueError:
            canonical = None
        require(canonical == hint.issue_id, 'foo_normal_stage_policy_locator')
        with _protected_directory(directory, 0) as fd:
            raw = _read_record_at(fd, f'head-{canonical}.json', 0)
        if raw is None:
            return None
        row = decode(raw)
        require(type(row) is dict and set(row) == {'schema', 'installation_sha256',
                    'issue_id', 'scope_sha256', 'policy_sha256'}
                and row['schema'] == 'uif.foo-normal-stage-policy-head/1'
                and (row['installation_sha256'], row['issue_id'], row['scope_sha256'])
                == (installation, canonical, hint.scope_sha256), 'foo_normal_stage_policy_head')
        return pinned_sha(row['policy_sha256'])

    return resolve


def bind_foo_normal_control_retained_ports(*, material, source_records):
    """Read only the enrolled owner's retained plan and immutable reservation.

    No live policy head is consulted on this path. An absent saved original
    cannot acquire a replacement plan or produce a new grant.
    """
    from .stokowski_cloudflare.ordinary_foo_control_site import FooControlMaterial
    from .stokowski_cloudflare.ordinary_grant_caller import _LIMIT, _NAME
    from .stokowski_control_normal_delivery import _read_plan_original
    from .stokowski_foo_author_owner_site import bind_retained_author_source_reader
    from .stokowski_foo_writable_policy import _absolute
    from .stokowski_cloudflare.native_composition import _handoff_directory, _retained_handoff_bytes

    require(type(material) is FooControlMaterial and isinstance(source_records, Path),
            'foo_normal_retained_control_binding')
    _absolute(str(source_records))
    require(not source_records.is_relative_to(material.decision_root)
            and not material.decision_root.is_relative_to(source_records),
            'foo_normal_retained_control_source_root')

    def original(hint):
        require(os.geteuid() == material.control_uid
                and type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
                'foo_normal_retained_control_role')
        try:
            canonical = str(UUID(hint.issue_id))
        except ValueError:
            canonical = None
        require(canonical == hint.issue_id, 'foo_normal_retained_control_issue')
        directory = material.decision_root / ('normal-delivery-' + canonical)
        plan = _read_plan_original(directory, hint, material.control_identity,
                                   material.installation_sha256)
        if plan is None:
            return None, None
        pin = digest(plan.proof())
        with _handoff_directory(directory) as fd:
            row = decode(_retained_handoff_bytes(fd, _NAME, _LIMIT), limit=_LIMIT)
        require(type(row) is dict and type(row.get('body')) is dict
                and row['body'].get('approval_sha256') == pin,
                'foo_normal_retained_control_reservation')
        return plan, pin

    return {'read_retained_plan': lambda hint: original(hint)[0],
            'pin_retained_plan': lambda hint: original(hint)[1],
            'observe_retained_source': bind_retained_author_source_reader(source_records)}
