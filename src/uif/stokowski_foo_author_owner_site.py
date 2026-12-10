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
    bind_foo_writable_admission_reader, bind_foo_writable_policy_reader,
)
from .stokowski_writable_native_admission import WritableNativeAuthorAdmission


def build_foo_author_attempt_inputs(*, policy_path, policy_sha256, installation_sha256,
                                   admission_root, workspace_root, journal_root,
                                   native_uid, observe_source, senders, prepared_author=None):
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
    policy = bind_foo_writable_policy_reader(
        policy_path=policy_path, policy_sha256=policy_sha256,
        installation_sha256=installation_sha256, workspace_root=workspace_root,
        observe_source=observe_source,
    )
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

    inputs = {"read_control_decision": read, "observe_workspace": observe_workspace,
              "senders": senders}
    if prepared_author is not None:
        inputs["prepared_author"] = prepared_author
    return inputs
