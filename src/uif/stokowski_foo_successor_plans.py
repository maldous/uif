"""Read the installed Source owner's two pre-grant approvals and exact outputs.

This is an inventory reader only. A historical approval never grants a send,
extends expiry, creates a claim or appoints a replacement issue.
"""
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_control_inputs import _plan
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_control_normal_delivery import NormalDeliveryGrant
from .stokowski_foo_bootstrap_inventory import _root
from .stokowski_foo_writable_policy import _approved_foo_plan_from_envelope


@dataclass(frozen=True)
class SuccessorPlan:
    issue_id: str
    operation_id: str
    grant_sha256: str
    hint: OrdinaryAdmissionCandidate
    approved_plan: object
    decision_sha256: str
    policy_sha256: str
    files: tuple


def _paired_names(plan_root, stage_root):
    def names(path):
        with _root(path) as (fd, info):
            require(info.st_uid == 0 and not info.st_mode & 0o022, 'foo_successor_plans_parent')
            return {name for name in os.listdir(fd) if re.fullmatch('approved-[0-9a-f]{64}[.]json', name)}
    return tuple(sorted(names(plan_root) & names(stage_root)))


def _approval(path, installation, release):
    row = protected_record(path)
    require(type(row) is dict and set(row) == {'schema','installation_sha256','release_sha256',
                'subject_sha256','approved_policy_sha256','policy'}
            and row['schema'] == 'uif.foo-approved-plan-inbox/1'
            and row['installation_sha256'] == installation and row['release_sha256'] == release
            and path.name == 'approved-'+pinned_sha(row['subject_sha256'])+'.json'
            and pinned_sha(row['approved_policy_sha256']) == digest(row['policy'])
            and type(row['policy']) is dict and type(row['policy']['entries']) is list
            and len(row['policy']['entries']) == 1, 'foo_successor_plans_approval')
    return row


def _published(roots, installation, hint, plan_row, stage_row):
    """Only the exact create-only prefix in Source publication order may exist."""
    name = hint.issue_id+'.json'
    base = dict(installation_sha256=installation, issue_id=hint.issue_id, scope_sha256=hint.scope_sha256)
    pin, stage = (r['approved_policy_sha256'] for r in (plan_row, stage_row))
    policy = 'policy-'+pin+'.json'
    head = dict(base, schema='uif.foo-control-writable-plan-head/1',
                policy_path=str(roots['plans']/policy), policy_sha256=pin)
    stage_head = dict(base, schema='uif.foo-normal-stage-policy-head/1', policy_sha256=stage)
    result = []
    for i,(location, leaf, expected) in enumerate((
            ('plans',policy,plan_row['policy']), ('heads',name,head),
            ('stage','policy-'+stage+'.json',stage_row['policy']), ('stage','head-'+name,stage_head))):
        try:
            found = protected_record(roots[location]/leaf)
        except FileNotFoundError:
            continue
        require(i == len(result) and wire(found) == wire(expected), 'foo_successor_plans_output')
        result.append((location,leaf,digest(expected)))
    return tuple(result)


def bind_foo_successor_plans(*, installation_sha256, release_sha256, roots, workspace_root,
                             approval_root, stage_approval_root, observe_source):
    installation, release = pinned_sha(installation_sha256), pinned_sha(release_sha256)
    require(callable(observe_source) and all(isinstance(p,Path) and p.is_absolute() and p != Path('/')
                and '..' not in p.parts for p in (approval_root,stage_approval_root,workspace_root))
            and approval_root != stage_approval_root, 'foo_successor_plans_binding')
    roots = dict(roots)

    def sample():
        result = []
        for name in _paired_names(approval_root, stage_approval_root):
            plan_row = _approval(approval_root/name, installation, release)
            stage_row = _approval(stage_approval_root/name, installation, release)
            raw = _plan(plan_row['policy']['entries'][0]['ordinary'])
            attempt = raw.plan.attempt
            hint = OrdinaryAdmissionCandidate('UIF',attempt.scope.key.issue_id,attempt.scope_sha256)
            require(str(UUID(hint.issue_id)) == hint.issue_id
                    and digest(asdict(hint)) == plan_row['subject_sha256'] == stage_row['subject_sha256']
                    and attempt.source.head == attempt.source.base and attempt.previous is None
                    and attempt.first_intent_sha256 is None, 'foo_successor_plans_subject')
            pin = plan_row['approved_policy_sha256']
            found = _approved_foo_plan_from_envelope(envelope=plan_row['policy'], hint=hint,
                policy_pin=pin, installation=installation, workspace_root=workspace_root,
                observe_source=observe_source, retained=True)
            require(found is not None, 'foo_successor_plans_plan')
            plan, decision = found
            grant = digest(plan.grant.body()['grant'])
            doc = stage_row['policy']
            entry = doc['entries'][0]
            require(set(doc) == {'schema','installation_sha256','entries'}
                    and doc['schema'] == 'uif.normal-delivery-policy/1'
                    and doc['installation_sha256'] == installation
                    and set(entry) == {'issue_id','scope_sha256','author_grant_sha256','request_id',
                                       'stage_attempts','allow_comments','allow_uploads'}
                    and (entry['issue_id'],entry['scope_sha256'],entry['author_grant_sha256'])
                        == (hint.issue_id,hint.scope_sha256,grant)
                    and type(entry['stage_attempts']) is list, 'foo_successor_plans_stage')
            NormalDeliveryGrant(plan.grant,entry['request_id'],tuple(tuple(x) for x in entry['stage_attempts']),
                                entry['allow_comments'],entry['allow_uploads'])
            files = _published(roots,installation,hint,plan_row,stage_row)
            if files:
                result.append(SuccessorPlan(hint.issue_id,plan.grant.attempt_id,grant,hint,plan,decision,pin,files))
        require(len(result) == len({p.issue_id for p in result}) == len({p.operation_id for p in result}),
                'foo_successor_plans_duplicate')
        return tuple(result)

    def read():
        try:
            result = sample()
            require(result == sample(), 'foo_successor_plans_changed')
            return result
        except Hold:
            raise
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
            raise Hold('foo_successor_plans_unavailable') from exc

    return read
