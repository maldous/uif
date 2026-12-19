"""Exact pre-claim originals of independently approved normal UIF intake.

Source publishes before Native placement, Control grant, Publisher receipt and
the Authority claim. None of those intermediate files is itself a reservation.
"""
from dataclasses import asdict, dataclass, replace
import os
from pathlib import Path
import re

from .effect_authority import pinned_sha
from .handoff_store import digest, require, wire
from .stokowski_cloudflare.ordinary_owner_dispatch import _plan_key
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_author_owner_site import bind_retained_author_source_reader
from .stokowski_foo_isolation_artifacts import _path
from .stokowski_foo_successor_plans import bind_foo_successor_plans, SuccessorPlan
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission, _placement


@dataclass(frozen=True)
class PendingFiles:
    plan: SuccessorPlan
    files: tuple
    workspace: str | None


def _prefix(plan, roots, workspace, control, installation):
    from .stokowski_foo_successor_declarations import _private
    files = list(plan.files)
    if len(files) != 4:
        return PendingFiles(plan, tuple(files), None)
    approved = plan.approved_plan
    checkout = approved.checkout
    key = _plan_key('workspace',checkout.plan)
    segment = digest(key)
    dispatch = roots['native']/segment
    if not os.path.lexists(dispatch):
        return PendingFiles(plan, tuple(files), None)
    preimage = checkout.preimage()
    uid = control['native_uid']
    # A partial dispatch or placement is uncertain. Do not authorize any
    # later step from an empty folder or an attempted workspace original.
    first = _private(dispatch,'ordinary-dispatch.original',uid)
    original = _private(dispatch,'ordinary-workspace.original',uid)
    prepared = _private(dispatch,'ordinary-workspace.prepared',uid)
    stage = prepared['stage']
    row = prepared['observation']
    require(wire(first) == wire(dict(key=key,preimage_sha256=digest(preimage)))
            and wire(original) == wire(dict(preimage,workspace_root=str(workspace)))
            and set(prepared) == {'stage','observation'} and re.fullmatch(r'\.uif-workspace-[a-z0-9_]{8}',stage)
            and row['path'] == str(workspace/stage) and not os.path.lexists(workspace/stage),
            'foo_pending_native')
    name = checkout.plan.issue_identifier
    require(re.fullmatch(r'UIF-[1-9][0-9]*',name), 'foo_pending_issue')
    target = workspace/name
    placement = dict(row,path=str(target))
    admission = WritableNativeAuthorAdmission('UIF',name,
        replace(checkout.plan.attempt,expected_grant_sha256=plan.grant_sha256),
        target,(row['device'],row['inode']),approved.approved_paths,digest(placement))
    _placement(admission,workspace,uid,dict(workspace=placement,workspace_receipt_sha256=digest(placement)))
    for leaf,record in (('ordinary-dispatch.original',first),('ordinary-workspace.original',original),
                        ('ordinary-workspace.prepared',prepared)):
        files.append(('native',segment+'/'+leaf,digest(record)))

    grant = approved.grant.body()
    folder = 'author-grant-'+digest(dict(installation=installation,body=grant))
    mount = roots['control-decisions']/folder
    if not os.path.lexists(mount):
        return PendingFiles(plan,tuple(files),name)
    retained = _private(mount,'ordinary-grant.original',control['control_uid'])
    require(wire(retained) == wire(dict(body=grant,control=control['control_identity'],
                installation_sha256=installation)), 'foo_pending_control')
    files.append(('control-decisions',folder+'/ordinary-grant.original',digest(retained)))

    request = dict(schema='uif.foo-admission-publisher-inbox/1',
                   release_sha256=control['release_binding_sha256'],hint=asdict(plan.hint))
    operation = digest(request)
    doc = asdict(admission) | dict(workspace=str(target))
    leaf = dict(schema='uif.foo-writable-native-admission/2',admission=doc,
        installation_sha256=installation,policy_sha256=plan.policy_sha256,decision_sha256=plan.decision_sha256)
    for loc,path,value in (('publisher',operation+'.request',request),
            ('admissions',plan.issue_id+'.json',leaf),
            ('publisher',operation+'.published',dict(operation=operation,admission=digest(doc)))):
        try:
            retained = protected_record(roots[loc]/path)
        except FileNotFoundError:
            break
        require(wire(retained) == wire(value), 'foo_pending_publisher')
        files.append((loc,path,digest(value)))
    return PendingFiles(plan,tuple(files),name)


def bind_pending_files(*, roots, workspace, control, metadata_path, metadata_sha256,
                       owner_path, owner_sha256, intent, original_issue_ids=None):
    """Use staged forward role inputs pinned in the coupled manifest."""
    installation = intent.installation_sha256
    release = control['release_binding_sha256']

    def owner():
        config = protected_record(owner_path)
        meta = protected_record(metadata_path)
        require(digest(config) == pinned_sha(owner_sha256) == meta['owner_sha256']
                and digest(meta) == pinned_sha(metadata_sha256)
                and meta['schema'] == 'uif.foo-source-metadata/1'
                and config['schema'] == 'uif.foo-normal-owner-configuration/3'
                and config['installation_sha256'] == installation == control['installation_sha256']
                and config['physical_release_sha256'] == intent.successor_release_sha256
                and config['writer_barrier']['operation_sha256'] == intent.operation_sha256
                and config['release_sha256'] == release and _path(config['workspace_root']) == workspace
                and all(_path(config[k]) == roots[loc] for k,loc in (
                    ('plan_records','plans'),('plan_heads','heads'),('admission_leaves','admissions'),
                    ('stage_policies','stage'),('publisher_journal','publisher'))), 'foo_pending_owner')
        return meta

    meta = owner()
    plans = bind_foo_successor_plans(installation_sha256=installation, release_sha256=release,
        roots=roots,workspace_root=workspace,observe_source=bind_retained_author_source_reader(roots['native-source']),
        approval_root=_path(meta['approval_root']),stage_approval_root=_path(meta['stage_approval_root']))

    # The installer binds before admission, under exact bootstrap custody.
    # Exclude pre-existing admissions entirely. Their paths remain protected
    # by the original inventory and can never authorize a pending operation.
    frozen = (frozenset(original_issue_ids) if original_issue_ids is not None else
              frozenset(p.issue_id for p in plans() if os.path.lexists(roots['admissions']/(p.issue_id+'.json'))))

    def read(claims):
        require(owner() == meta, 'foo_pending_owner')
        active = {claim.issue_id:claim for claim in claims}
        pending = []
        for plan in plans():
            if plan.issue_id in frozen:
                require(plan.issue_id not in active, 'foo_pending_predecessor')
                continue
            if plan.issue_id in active:
                claim = active[plan.issue_id]
                require((plan.operation_id,plan.grant_sha256) == (claim.operation_id,claim.grant_sha256),
                        'foo_pending_successor')
            else:
                pending.append(_prefix(plan,roots,workspace,control,installation))
        require(owner() == meta, 'foo_pending_owner')
        return tuple(pending)
    return read
