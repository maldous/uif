"""Build real Author attempt readers from the enrolled Foo owners' originals.

The protected site supplies independently selected policy/leaf locations and
already enrolled sender objects. No callback is selected by a policy record;
no grant, claim, workspace or provider operation occurs while building ports.
"""

from dataclasses import replace

from .handoff_store import require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_owner_dispatch import mount_workspace_observer
from .stokowski_control_writable_provision import ReviewedWritableControlPlan
from .stokowski_foo_author_roster_site import compose_foo_author_sender_ports
from .stokowski_foo_writable_policy import (
    bind_foo_writable_admission_reader, select_foo_writable_policy,
    validate_foo_writable_output_root,
)
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


def bind_foo_author_attempt_readers(*, policy_path, policy_sha256, installation_sha256,
                                    admission_root, workspace_root, journal_root, native_uid,
                                    observe_source, observe_retained_source=None, issue_policies=None):
    """Bind policy and workspace readers before constructing the enrolled senders."""
    policy = select_foo_writable_policy(
        policy_path=policy_path, policy_sha256=policy_sha256,
        installation_sha256=installation_sha256, workspace_root=workspace_root,
        observe_source=observe_source, issue_policies=issue_policies,
    )
    validate_foo_writable_output_root(issue_policies, admission_root)
    read = bind_foo_writable_admission_reader(
        root=admission_root, installation_sha256=installation_sha256,
        workspace_root=workspace_root, native_uid=native_uid, policy=policy,
    )

    def reviewed(hint):
        approved = policy.read_plan(hint)
        require(type(approved) is ReviewedWritableControlPlan,
                "foo_author_attempt_plan_absent")
        return approved.checkout

    observe = mount_workspace_observer(
        root=journal_root, workspace_roots={"UIF": workspace_root},
        resolve_reviewed=reviewed,
    )

    def observe_workspace(admission):
        require(type(admission) is WritableNativeAuthorAdmission,
                "foo_author_attempt_admission")
        assignment = admission.assignment
        hint = OrdinaryAdmissionCandidate(admission.project, assignment.scope.key.issue_id,
                                           assignment.scope_sha256)
        require(read(hint.project, hint.issue_id, hint.scope_sha256) == admission,
                "foo_author_attempt_decision_changed")
        checkout = reviewed(hint)
        require(replace(checkout.plan.attempt,
                        expected_grant_sha256=assignment.expected_grant_sha256) == assignment
                and checkout.plan.issue_identifier == admission.issue_identifier,
                "foo_author_attempt_original_changed")
        receipt = observe(hint, expected_workspace_sha256=checkout.approved_workspace_sha256)
        require(read(hint.project, hint.issue_id, hint.scope_sha256) == admission,
                "foo_author_attempt_decision_changed")
        return receipt

    inputs = {"read_control_decision": read, "observe_workspace": observe_workspace}
    if observe_retained_source is not None:
        from .stokowski_foo_writable_policy import (
            bind_retained_foo_writable_policy_reader, bind_retained_foo_writable_admission_reader,
            bind_retained_foo_issue_policy_reader,
        )
        if issue_policies is None:
            retained_policy = bind_retained_foo_writable_policy_reader(
                policy_path=policy_path, policy_sha256=policy_sha256,
                installation_sha256=installation_sha256, workspace_root=workspace_root,
                observe_retained_source=observe_retained_source)
        else:
            retained_policy = bind_retained_foo_issue_policy_reader(
                admission_root=admission_root, issue_policies=issue_policies,
                installation_sha256=installation_sha256, workspace_root=workspace_root,
                observe_retained_source=observe_retained_source)
        def retained_reviewed(hint):
            plan = retained_policy.read_plan(hint)
            require(type(plan) is ReviewedWritableControlPlan, "foo_author_retained_plan_absent")
            return plan.checkout
        retained_observer = mount_workspace_observer(root=journal_root,
            workspace_roots={"UIF":workspace_root}, resolve_reviewed=retained_reviewed, metadata_only=True)
        def retained_workspace(admission):
            require(type(admission) is WritableNativeAuthorAdmission, "foo_author_retained_admission")
            assignment=admission.assignment
            hint=OrdinaryAdmissionCandidate(admission.project,assignment.scope.key.issue_id,assignment.scope_sha256)
            checkout=retained_reviewed(hint)
            require(replace(checkout.plan.attempt,expected_grant_sha256=assignment.expected_grant_sha256)==assignment,
                    "foo_author_retained_original_changed")
            return retained_observer(hint,expected_workspace_sha256=checkout.approved_workspace_sha256)
        inputs["observe_retained_workspace"] = retained_workspace
        inputs["read_retained_control_decision"] = bind_retained_foo_writable_admission_reader(
            root=admission_root,installation_sha256=installation_sha256,workspace_root=workspace_root,
            native_uid=native_uid,policy=retained_policy,observe_retained_workspace=retained_workspace)
    return inputs


def build_foo_author_attempt_inputs(*, policy_path, policy_sha256, installation_sha256,
                                   admission_root, workspace_root, journal_root,
                                   native_uid, observe_source, senders, prepared_author=None,
                                   continue_dispatch=None, normal_delivery_ready=None, normal_delivery_restore=None,
                                   observe_retained_source=None, issue_policies=None):
    """Return the actual inputs expected by render_foo_author_site.

    Control first provisions the exact reviewed writable plan through its
    existing owner port. Its authorized installer publishes the admission
    leaf from authenticated Control and Native readback. Native reads that
    leaf and its own same-original workspace journal here. A missing leaf or
    changed decision never falls back to ordinary Assess approval.

    Sender ports must come from their credential-owning enrolled site; they
    cannot be reconstructed from Assess metadata or a public catalogue.
    """
    # Validate complete sender ownership before creating any runtime readers.
    compose_foo_author_sender_ports(senders)
    inputs = bind_foo_author_attempt_readers(
        policy_path=policy_path, policy_sha256=policy_sha256,
        installation_sha256=installation_sha256, admission_root=admission_root,
        workspace_root=workspace_root, journal_root=journal_root, native_uid=native_uid,
        observe_source=observe_source, observe_retained_source=observe_retained_source,
        issue_policies=issue_policies)
    inputs.pop("observe_retained_workspace", None)
    inputs["senders"] = senders
    if prepared_author is not None:
        inputs["prepared_author"] = prepared_author
    if continue_dispatch is not None:
        inputs["continue_dispatch"] = continue_dispatch
    if normal_delivery_ready is not None:
        inputs["normal_delivery_ready"] = normal_delivery_ready
    if normal_delivery_restore is not None:
        inputs["normal_delivery_restore"] = normal_delivery_restore
    return inputs


def bind_retained_author_source_reader(directory):
    """Read original protected source/bundle custody; no current-ref assertion."""
    from dataclasses import asdict
    from .handoff_store import wire
    from .stokowski_cloudflare.ordinary_foo_native_host_binding import _record_name, _path
    from .stokowski_cloudflare.remote_authority import protected_record
    from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
    from .stokowski_cloudflare.native_workspace_preparation import verify_pinned_bundle
    def read(source):
        record=protected_record(directory/_record_name(source))
        require(type(record) is dict and set(record)=={
            'source','current_develop','bundle','bundle_sha256','project_root'}
            and wire(record['source'])==wire(asdict(source)), 'foo_author_retained_source_record')
        bundle=_path(record['bundle'])
        verify_pinned_bundle(bundle,record['bundle_sha256'])
        return CurrentOrdinarySource(source,None,bundle,record['bundle_sha256'])
    return read


def bind_foo_stock_author_attempt_grant(*, composition, route, read_control_decision,
                                       observe_workspace, native_uid=1000):
    """Capture approved paths only inside the registered Native owner's turn."""
    import asyncio
    import os
    from .stokowski_control_author_original import _record_identity
    from .stokowski_stock_author_grant import StockAuthorGrant
    from .stokowski_native_author_receipt import AuthorCaptureAuthority
    from .stokowski_writable_native_admission import _placement
    from .stokowski_cloudflare.shared_admission import NativeClaim

    require(callable(read_control_decision) and callable(observe_workspace), "foo_stock_attempt_readers")
    async def read(stage, turn):
        _record_identity(stage, turn, route)
        require(os.geteuid() == native_uid, "foo_stock_attempt_native_uid")
        owner, loop = composition.ordinary_native_broker()._owner("UIF")
        attempt = owner.running.get(stage.issue_id)
        require(asyncio.get_running_loop() is loop and owner._tasks.get(stage.issue_id) is asyncio.current_task()
                and attempt is not None and attempt.state_name == stage.stage
                and owner._issue_state_runs.get(stage.issue_id, 1) == stage.run
                and (attempt.attempt or 0) == stage.attempt, "foo_stock_attempt_native_turn")
        admission = read_control_decision("UIF", stage.issue_id, stage.scope_sha256)
        require(type(admission) is WritableNativeAuthorAdmission
                and admission.workspace == stage.workspace
                and admission.issue_identifier == stage.issue_identifier, "foo_stock_attempt_control_original")
        grant, claim = composition._running.get()
        require(grant == admission.assignment and type(claim) is NativeClaim
                and claim.attempt_id == grant.attempts[0], "foo_stock_attempt_inherited_claim")
        remote = composition.remote
        current = remote.read_claim("UIF", claim.attempt_id, True)
        require(type(current) is NativeClaim and remote.verify_claim(remote.identity, current) is True
                and current.lease.fence == claim.lease.fence
                and current.lease.expires_at > remote.clock().timestamp(), "foo_stock_attempt_claim_current")
        _placement(admission, admission.workspace.parent, native_uid, observe_workspace(admission))
        require(read_control_decision("UIF", stage.issue_id, stage.scope_sha256) == admission,
                "foo_stock_attempt_decision_changed")
        return StockAuthorGrant(stage, turn, route, AuthorCaptureAuthority(
            grant.source.head, admission.approved_paths, turn.invocation, True, True,
            admission.workspace_directory))
    return read
