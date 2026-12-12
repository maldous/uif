"""Compose protected owner events with existing listeners and owner actions."""
from functools import partial
import os
import re
import socket

from ..effect_authority import pinned_sha
from ..handoff_store import require
from .ordinary_admission_evidence import ApprovedOrdinaryAdmission, OrdinaryAdmissionEvidence
from .ordinary_review_evidence import resolve_ordinary_review
from .ordinary_review_journal import ReviewCustody, observe_review_verdict
from .ordinary_owner_dispatch import (
    mount_completion_intake, mount_provisioning_intake, mount_workspace_intake, mount_workspace_observer,
)
from .ordinary_owner_transport import (
    OwnerEndpoint, _ADMISSION, _COMPLETION, _REVIEW, native_owner_ports, owner_ingress,
)


def render_native_client_member(*, unit, stage, release_binding_sha256, admission, completion, reviewer=None,
                                admission_timeout=None, candidate_batch=False, fresh_issue_selection=None):
    """Render the exact pinned client member from the reviewed owner record.

    The binding digest identifies the already approved owner/source/roster
    record, not an archive digest that would include this generated member.
    No private source, credentials or role-side actions enter the launcher.
    """
    require(type(unit) is str and re.fullmatch(r'[A-Za-z0-9_.@-]+\.service', unit)
            and type(stage) is str and re.fullmatch(r'[a-z0-9][a-z0-9.-]{1,90}', stage)
            and type(admission) is type(completion) is OwnerEndpoint
            and admission.path != completion.path, 'ordinary_owner_runtime_release_binding')
    release = pinned_sha(release_binding_sha256)
    require(reviewer is None or (type(reviewer) is OwnerEndpoint
            and reviewer.path not in (admission.path, completion.path)
            and reviewer.uid not in (admission.uid, completion.uid)),
            'ordinary_owner_runtime_review_independence')
    reviewer_arg = (f', reviewer=OwnerEndpoint(Path({str(reviewer.path)!r}), {reviewer.uid!r})'
                    if reviewer is not None else '')
    require(admission_timeout is None or (type(admission_timeout) is int and 1 <= admission_timeout <= 60),
            'ordinary_owner_runtime_admission_timeout')
    require(type(candidate_batch) is bool, 'ordinary_owner_runtime_candidate_batch')
    timeout_arg = f', admission_timeout={admission_timeout!r}' if admission_timeout is not None else ''
    batch_arg = ', candidate_batch=True' if candidate_batch else ''
    selector_import, selector_suffix = '', ''
    if fresh_issue_selection is not None:
        from ..stokowski_foo_issue_selection import FooFreshIssueSelection
        require(type(fresh_issue_selection) is FooFreshIssueSelection, 'ordinary_owner_runtime_fresh_selection')
        selector_import = 'from uif.stokowski_foo_issue_selection import FooFreshIssueSelection\n'
        selector_suffix = (
            f' + (FooFreshIssueSelection(project={fresh_issue_selection.project!r}, '
            f'ready_aliases={fresh_issue_selection.ready_aliases!r}),)'
        )
    rendered = f'''"""Generated from the reviewed standing owner binding."""
from pathlib import Path
from uif.handoff_store import require
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, native_owner_ports
{selector_import}
def build_ports(*, unit, stage):
    require((unit, stage) == ({unit!r}, {stage!r}), "ordinary_owner_runtime_release_binding")
    return native_owner_ports(admission=OwnerEndpoint(Path({str(admission.path)!r}), {admission.uid!r}),
        completion=OwnerEndpoint(Path({str(completion.path)!r}), {completion.uid!r}),
        release_sha256={release!r}{reviewer_arg}{timeout_arg}{batch_arg}){selector_suffix}
'''.encode()
    compile(rendered, 'ordinary_owner_ports.py', 'exec')
    return rendered


def bind_native_workspace(*, release_binding_sha256, requesting_uid, root,
                          workspace_roots, resolve_reviewed_workspace):
    """In the workspace custodian runtime, not the scheduler or Control."""
    action = mount_workspace_intake(root=root, workspace_roots=workspace_roots,
                                   resolve_reviewed=resolve_reviewed_workspace)
    return owner_ingress(kind=_ADMISSION, native_uid=requesting_uid,
                         release_sha256=release_binding_sha256, receive=action)


def bind_control_admission(*, release_binding_sha256, native_uid, root, workspace_roots,
                           workspace_uid, identity, transport, control_identity,
                           installation_sha256, resolve_reviewed_provisioning):
    """In Control, consume authenticated workspace evidence and the approved source."""
    action = mount_provisioning_intake(root=root, workspace_roots=workspace_roots,
        workspace_uid=workspace_uid, identity=identity, transport=transport,
        control_identity=control_identity, installation_sha256=installation_sha256,
        resolve_reviewed=resolve_reviewed_provisioning)
    return owner_ingress(kind=_ADMISSION, native_uid=native_uid,
                         release_sha256=release_binding_sha256, receive=action)


def bind_control_completion(*, release_binding_sha256, native_uid, root, projects, transport,
                            control_identity, installation_sha256, resolve_reviewed_result):
    """In Control, accept an independently reviewed exact result, not a native verdict."""
    action = mount_completion_intake(root=root, transport=transport, control_identity=control_identity,
        installation_sha256=installation_sha256, projects=projects, resolve_reviewed=resolve_reviewed_result)
    return owner_ingress(kind=_COMPLETION, native_uid=native_uid,
                         release_sha256=release_binding_sha256, receive=action)


def bind_independent_review_ingress(*, release_binding_sha256, native_uid, custody, review):
    """Receive one native hint under the separately enrolled reviewer identity."""
    require(type(custody) is ReviewCustody and custody.native_uid == native_uid
            and callable(review), 'ordinary_owner_runtime_review_independence')

    def receive(signal):
        require(os.geteuid() == custody.reviewer_uid, 'ordinary_owner_runtime_review_role')
        review(signal)

    return owner_ingress(kind=_REVIEW, native_uid=native_uid,
                         release_sha256=release_binding_sha256, receive=receive)


def bind_commissioned_independent_review(*, release_binding_sha256, native_uid, control_uid, custody,
                                          profile_sha256, evaluator_uid, resolve_reserved,
                                          host_runner, prepare_guarded, resolve_current,
                                          stop, resource_check):
    """Compose the review role's separate native notice and evaluator receipt inlets."""
    from .ordinary_evaluator_receipts import bind_guarded_evaluator_receipts
    from .ordinary_guarded_evaluator import bind_registered_guarded_review_worker

    require(type(custody) is ReviewCustody and custody.native_uid == native_uid
            and type(control_uid) is int and 0 <= control_uid < 2**32-1
            and control_uid not in (custody.reviewer_uid, evaluator_uid),
            'ordinary_owner_runtime_review_independence')
    receipt_ingress, observe = bind_guarded_evaluator_receipts(
        custody=custody, profile_sha256=profile_sha256, binding_sha256=release_binding_sha256,
        evaluator_uid=evaluator_uid, resolve_reserved=resolve_reserved)
    review = bind_registered_guarded_review_worker(custody=custody, profile_sha256=profile_sha256,
        host_runner=host_runner, prepare_guarded=prepare_guarded, observe_guarded=observe,
        resolve_current=resolve_current, stop=stop, resource_check=resource_check)
    return bind_independent_review_ingress(release_binding_sha256=release_binding_sha256,
        native_uid=native_uid, custody=custody, review=review), receipt_ingress


def bind_split_reviewer_ports(*, recovery_tick, **binding):
    """Assemble the three independently served interfaces of the enrolled reviewer."""
    from .ordinary_review_read_transport import bind_reviewer_verdict_read_ingress

    require(callable(recovery_tick), 'ordinary_owner_runtime_evidence_binding')
    review, terminal = bind_commissioned_independent_review(**binding)
    read = bind_reviewer_verdict_read_ingress(custody=binding['custody'],
        control_uid=binding['control_uid'], release_sha256=binding['release_binding_sha256'])
    return {'review':review,'terminal-receipt':terminal,'verdict-read':read}, recovery_tick


def bind_evidenced_workspace(*, evidence, **binding):
    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_owner_runtime_evidence_binding')
    roots = dict(binding.pop('workspace_roots'))
    return bind_native_workspace(resolve_reviewed_workspace=lambda hint: evidence.workspace_for_mount(hint, roots),
                                 workspace_roots=roots, **binding)


def bind_evidenced_workspace_observer(*, evidence, root, workspace_roots, classify_absence=False):
    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_owner_runtime_evidence_binding')
    roots = dict(workspace_roots)
    return mount_workspace_observer(root=root, workspace_roots=roots, classify_absence=classify_absence,
                                    resolve_reviewed=lambda hint: evidence.workspace_for_mount(hint, roots))


def bind_evidenced_admission(*, evidence, **binding):
    require(type(evidence) is OrdinaryAdmissionEvidence, 'ordinary_owner_runtime_evidence_binding')
    return bind_control_admission(resolve_reviewed_provisioning=evidence.provisioning, **binding)


def bind_evidenced_completion(*, resolve_current, resolve_approval, reviewer_identity, **binding):
    require(callable(resolve_current) and callable(resolve_approval),
            'ordinary_owner_runtime_evidence_binding')
    resolve = partial(resolve_ordinary_review, resolve_current=resolve_current,
                      resolve_approval=resolve_approval, reviewer_identity=reviewer_identity)
    return bind_control_completion(resolve_reviewed_result=resolve, **binding)


def bind_custodied_completion(*, custody, resolve_current, **binding):
    """Standing Control ingress with distinct, private reviewer proof."""
    require(type(custody) is ReviewCustody and custody.native_uid == binding.get('native_uid'),
            'ordinary_owner_runtime_evidence_binding')
    return bind_evidenced_completion(resolve_current=resolve_current,
        resolve_approval=lambda signal: observe_review_verdict(custody, signal),
        reviewer_identity=custody.reviewer, **binding)


def bind_custodied_completion_reconcile(*, custody, resolve_current, **binding):
    """Same bound proof can advance late verdicts from the existing owner loop."""
    from .ordinary_completion_reconcile import bind_completion_reconciliation
    require(type(custody) is ReviewCustody and callable(resolve_current),
            'ordinary_owner_runtime_evidence_binding')

    def resolve(signal):
        approval = observe_review_verdict(custody, signal)
        if approval is None:
            return None
        return resolve_ordinary_review(signal, resolve_current=resolve_current,
            resolve_approval=lambda _: approval, reviewer_identity=custody.reviewer)

    return bind_completion_reconciliation(resolve_reviewed=resolve, **binding)


def bind_reconciling_admission(*, release_binding_sha256, native_uid, evidence,
                               observe_workspace, prepare_workspace, workspace_roots,
                               identity, transport, control_identity, installation_sha256,
                               root=None, workspace_uid=None, publish_owner=None,
                               prepare_candidate=None, prepare_candidates=None,
                               assess_scope=None):
    """Standing Control action; its native custodian ports stay authenticated and distinct."""
    from .ordinary_admission_reconcile import reconcile_ordinary_admission
    require(type(evidence) is OrdinaryAdmissionEvidence and callable(observe_workspace)
            and callable(prepare_workspace), 'ordinary_owner_runtime_evidence_binding')
    roots = dict(workspace_roots)

    def publish(hint, reviewed):
        return mount_provisioning_intake(root=root, workspace_roots=roots,
            workspace_uid=workspace_uid, identity=identity, transport=transport,
            control_identity=control_identity, installation_sha256=installation_sha256,
            resolve_reviewed=lambda _: reviewed)(hint)

    require(callable(publish_owner)
            or (publish_owner is None and root is not None and type(workspace_uid) is int),
            'ordinary_owner_runtime_evidence_binding')
    reconcile = partial(reconcile_ordinary_admission,
        verify_workspace=lambda hint: evidence.workspace_for_mount(hint, roots),
        observe_workspace=observe_workspace, prepare_workspace=prepare_workspace,
        resolve_provisioning=evidence.provisioning_from_observation,
        publish_provisioning=publish if publish_owner is None else publish_owner)
    require(prepare_candidate is None or callable(prepare_candidate), 'ordinary_standing_prepare')
    require(prepare_candidates is None or callable(prepare_candidates), 'ordinary_standing_prepare')

    def receive(hint):
        if prepare_candidate is not None:
            prepared = prepare_candidate(hint)
            if prepared is not None:
                from ..stokowski_writable_native_admission import WritableNativeAuthorAdmission
                from .launcher import OrdinaryAdmissionCandidate
                if type(prepared) is WritableNativeAuthorAdmission:
                    require(type(hint) is OrdinaryAdmissionCandidate
                            and prepared.project == hint.project
                            and prepared.assignment.scope.key.issue_id == hint.issue_id
                            and prepared.assignment.scope_sha256 == hint.scope_sha256
                            and prepared.workspace.parent == roots.get(hint.project)
                            and prepared.workspace.name == prepared.issue_identifier,
                            'ordinary_standing_writable_original_scope')
                    pinned_sha(prepared.assignment.expected_grant_sha256)
                    # The enrolled Control owner already observed its exact
                    # standing grant and Native placement. Do not enter the
                    # independent legacy provisioning/grant path afterwards.
                    return prepared
        return reconcile(hint)

    def batch_consume(hints):
        require(callable(prepare_candidates) and type(hints) is tuple and 1 <= len(hints) <= 16,
                'ordinary_standing_prepare')
        prepared = prepare_candidates(hints)
        require(type(prepared) is tuple and len(prepared) == len(hints)
                and all(item is None or type(item) is ApprovedOrdinaryAdmission for item in prepared),
                'ordinary_standing_prepare')
        # A typed Native hold has no Control effect.  Accepted entries still
        # take the existing reconciliation path, including its effect-boundary
        # authorization and claim checks.
        return tuple(None if item is None else reconcile(hint)
                     for hint, item in zip(hints, prepared))

    require(assess_scope is None or callable(assess_scope), 'ordinary_admin_assess_scope')

    def consume_assess(hint):
        with assess_scope(hint) as candidate:
            return reconcile(candidate)

    return owner_ingress(kind=_ADMISSION, native_uid=native_uid,
                         release_sha256=release_binding_sha256, receive=receive,
                         batch_consume=batch_consume if prepare_candidates is not None else None,
                         assess_consume=consume_assess if assess_scope is not None else None)


def bind_enrolled_reconciling_admission(*, evidence, observe_native, read_policy_approval,
                                        prepare_workspace, **binding):
    """Compose the enrolled Control receiver from separately authenticated reads."""
    from .ordinary_workspace_approval import bind_workspace_approval

    require(type(evidence) is OrdinaryAdmissionEvidence,
            'ordinary_owner_runtime_evidence_binding')
    observer = bind_workspace_approval(resolve_authorized_plan=evidence.authorized_plan,
        observe_native=observe_native, read_policy_approval=read_policy_approval)
    return bind_reconciling_admission(evidence=evidence, observe_workspace=observer,
        prepare_workspace=prepare_workspace, **binding)


def bind_commissioned_control_admission(*, evidence, observe_native, prepare_workspace,
                                       decision_root, control_uid, **binding):
    """Connect the enrolled Control decision producer to ordinary reconciliation."""
    from .ordinary_workspace_approval import bind_control_workspace_decision

    require(type(evidence) is OrdinaryAdmissionEvidence,
            'ordinary_owner_runtime_evidence_binding')
    observer = bind_control_workspace_decision(resolve_authorized_plan=evidence.authorized_plan,
        observe_native=observe_native, root=decision_root, control_uid=control_uid,
        native_uid=binding['native_uid'], control_identity=binding['control_identity'],
        transport=binding['transport'], installation_sha256=binding['installation_sha256'])
    return bind_reconciling_admission(evidence=evidence, observe_workspace=observer,
        prepare_workspace=prepare_workspace, **binding)


def bind_protected_control_admission(*, policy_path, policy_sha256, native_endpoint,
                                      observe_native_scope, observe_authority_issue, observe_source,
                                      prepare_workspace, decision_root, control_uid,
                                      coalesce_native_scope=False, **binding):
    """Compose the Control receiver from its pinned plan and enrolled Native endpoint."""
    from .ordinary_control_inputs import bind_control_inputs
    from .ordinary_workspace_transport import bind_native_workspace_read_client

    require(type(native_endpoint) is OwnerEndpoint and native_endpoint.uid == binding['native_uid'],
            'ordinary_owner_runtime_evidence_binding')
    native = bind_native_workspace_read_client(endpoint=native_endpoint, control_uid=control_uid,
        release_sha256=binding['release_binding_sha256'])
    evidence, observe = bind_control_inputs(policy_path=policy_path, policy_sha256=policy_sha256,
        installation_sha256=binding['installation_sha256'], observe_native=native,
        observe_native_scope=observe_native_scope, observe_authority_issue=observe_authority_issue,
        observe_source=observe_source, coalesce_native_scope=coalesce_native_scope)
    return bind_commissioned_control_admission(evidence=evidence, observe_native=observe,
        prepare_workspace=prepare_workspace, decision_root=decision_root,
        control_uid=control_uid, **binding)


def bind_refreshing_protected_control_admission(*, policy_path, baseline, projects,
                                                  observe_approved_head, native_endpoint,
                                                  observe_native_scope, observe_authority_issue,
                                                  observe_source, prepare_workspace, decision_root,
                                                  control_uid, standing_policy_snapshot=None,
                                                  resolve_approved=None, coalesce_native_scope=False,
                                                  **binding):
    """Use the enrolled authority's current policy head, preserving exact scope."""
    from .ordinary_control_inputs import (ApprovedPolicyHead, bind_refreshing_control_inputs,
                                          bind_snapshot_control_inputs)
    from .ordinary_workspace_transport import bind_native_workspace_read_client

    require(type(baseline) is ApprovedPolicyHead
            and baseline.installation_sha256 == binding['installation_sha256']
            and type(native_endpoint) is OwnerEndpoint and native_endpoint.uid == binding['native_uid'],
            'ordinary_owner_runtime_evidence_binding')
    native = bind_native_workspace_read_client(endpoint=native_endpoint, control_uid=control_uid,
        release_sha256=binding['release_binding_sha256'], timeout=50 if resolve_approved else 5)
    common = dict(baseline=baseline, projects=projects, observe_native=native,
        observe_native_scope=observe_native_scope, observe_authority_issue=observe_authority_issue,
        observe_source=observe_source, coalesce_native_scope=coalesce_native_scope)
    if standing_policy_snapshot is None:
        require(resolve_approved is None, 'ordinary_owner_runtime_policy_source_conflict')
        evidence, observe = bind_refreshing_control_inputs(policy_path=policy_path,
            observe_approved_head=observe_approved_head, **common)
    else:
        require(policy_path is None and observe_approved_head is None,
                'ordinary_owner_runtime_policy_source_conflict')
        evidence, observe = bind_snapshot_control_inputs(
            snapshot_path=standing_policy_snapshot, resolve_approved=resolve_approved, **common)
    return bind_commissioned_control_admission(evidence=evidence, observe_native=observe,
        prepare_workspace=prepare_workspace, decision_root=decision_root,
        control_uid=control_uid, **binding)


def bind_split_control_admission(*, writer_endpoint, writer_journal_root, control_uid, **binding):
    """Mount standing non-root Control with refresh and the separate assignment writer."""
    from .ordinary_assignment_writer import bind_assignment_publication_hint, bind_split_assignment_publication

    notify = bind_assignment_publication_hint(endpoint=writer_endpoint, control_uid=control_uid,
        release_sha256=binding['release_binding_sha256'])
    publish = bind_split_assignment_publication(control_uid=control_uid, journal_root=writer_journal_root,
        workspace_roots=binding['workspace_roots'], identity=binding['identity'],
        control_identity=binding['control_identity'], installation_sha256=binding['installation_sha256'],
        transport=binding['transport'], notify_writer=notify)
    return bind_refreshing_protected_control_admission(control_uid=control_uid, publish_owner=publish,
                                                      **binding)


def serve_inherited_connection(ingress, fd=0):
    """Use one already accepted Unix socket supplied by the owner runtime."""
    require(callable(ingress) and type(fd) is int and fd >= 0, 'ordinary_owner_runtime_ingress')
    duplicate = os.dup(fd)
    try:
        connection = socket.socket(fileno=duplicate)
    except BaseException:
        os.close(duplicate)
        raise
    with connection:
        return ingress(connection)
