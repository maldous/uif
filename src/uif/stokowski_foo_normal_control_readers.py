"""Wire Foo Control to enrolled read-only inputs for fresh delivery."""
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import decode, require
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
