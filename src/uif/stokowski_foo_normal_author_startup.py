"""Wire ordinary Native Author to the same plan and grants as Foo Control."""
from dataclasses import dataclass

from .effect_authority import AuthorityIdentity
from .handoff_store import require
from .stokowski_control_normal_delivery import bind_per_issue_normal_delivery_plan_reader
from .stokowski_foo_author_enrollment import bind_pinned_foo_author_site
from .stokowski_foo_author_owner_site import bind_foo_author_attempt_readers
from .stokowski_foo_author_roster_site import compose_foo_author_sender_ports
from .stokowski_foo_normal_candidate_reader import (
    bind_existing_foo_author_receipt, bind_foo_normal_candidate_observer,
)
from .stokowski_foo_normal_control_readers import bind_foo_stage_policy_head
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from .stokowski_foo_normal_stock_owner import bind_foo_normal_stock_owner
from .stokowski_foo_ordinary_stock_policy import OrdinaryStockHost
from .stokowski_foo_writable_policy import WritableIssuePolicyDirectories, select_foo_writable_policy
from .stokowski_normal_candidate_checkpoint import (
    install_normal_checkpoint_reuse, install_stock_author_original_retention,
)
from .stokowski_normal_delivery_runtime import bind_normal_delivery_runtime
from .stokowski_normal_delivery_transport import bind_native_normal_delivery_client


@dataclass(frozen=True)
class FooNormalAuthorStartup:
    author_ports: object
    observe_delivery_candidate: object
    read_author: object
    read_author_original: object
    enrollment: object


def bind_foo_normal_author_startup(*, config, composition, orchestration, publication,
        manifest, manifest_sha256, host, metadata_path, class_policy_path, class_policy_sha256,
        journal_root, observe_source, observe_retained_source, control_identity,
        review_owner_ready, publisher_owner_ready, additional_author_owners=()):
    """Give the launcher exact owner callbacks, without starting any work.

    Added provider readers must be supplied by their enrolled owner and their
    sender must also appear in the independently pinned Author manifest.
    """
    require(type(config) is FooNormalOwnerConfiguration and type(host) is OrdinaryStockHost
            and (host.workspace_root, host.uid) == (config.workspace_root, config.native_workspace_endpoint.uid)
            and type(control_identity) is AuthorityIdentity
            and all(callable(fn) for fn in (observe_source, observe_retained_source,
                                           review_owner_ready, publisher_owner_ready)),
            "foo_normal_author_startup_binding")
    policies = WritableIssuePolicyDirectories(config.plan_heads, config.plan_records)
    readers = bind_foo_author_attempt_readers(policy_path=None, policy_sha256=None,
        installation_sha256=config.installation_sha256, admission_root=config.admission_leaves,
        workspace_root=config.workspace_root, journal_root=journal_root,
        native_uid=config.native_workspace_endpoint.uid, observe_source=observe_source,
        observe_retained_source=observe_retained_source, issue_policies=policies)
    fresh = readers["read_control_decision"]
    retained = readers["read_retained_control_decision"]
    def observe_retained_placement(project, issue_id, scope, assignment):
        decision = retained(project, issue_id, scope)
        require(decision is not None and decision.assignment == assignment,
                "foo_normal_author_retained_assignment_changed")
        receipt = readers["observe_retained_workspace"](decision)
        require(retained(project, issue_id, scope) == decision,
                "foo_normal_author_retained_assignment_changed")
        return decision, receipt

    install_workspace = getattr(composition, "install_normal_delivery_retained_workspace", None)
    require(callable(install_workspace), "foo_normal_author_retained_workspace_unavailable")
    install_workspace(observe_retained_placement)
    stock = bind_foo_normal_stock_owner(composition=composition, host=host,
        metadata_path=metadata_path, class_policy_path=class_policy_path,
        class_policy_sha256=class_policy_sha256, read_control_decision=fresh,
        observe_workspace=readers["observe_retained_workspace"])
    from .stokowski_foo_normal_author_owners import compose_normal_author_owners

    senders, read_author, read_author_original, prepare_candidate, verify_provider = compose_normal_author_owners(
        stock=stock, additional=additional_author_owners, publication=publication,
        read_retained_admission=retained)
    policy = select_foo_writable_policy(policy_path=None, policy_sha256=None,
        installation_sha256=config.installation_sha256, workspace_root=config.workspace_root,
        observe_source=observe_source, issue_policies=policies)
    read_approved_plan, _ = bind_per_issue_normal_delivery_plan_reader(
        policy_root=config.stage_policies,
        resolve_policy_pin=bind_foo_stage_policy_head(directory=config.stage_policies,
            installation_sha256=config.installation_sha256),
        installation_sha256=config.installation_sha256, read_writable_plan=policy.read_plan,
        read_admission=fresh)
    read_control = bind_native_normal_delivery_client(endpoint=config.control_endpoint,
        native_uid=config.native_workspace_endpoint.uid, release_sha256=config.release_sha256, timeout=50)
    # Close over the exact continuation for Author, Review and restart.
    callbacks = bind_normal_delivery_runtime(composition=composition,
        installation_sha256=config.installation_sha256, control_identity=control_identity,
        read_approved_plan=read_approved_plan, review_owner_ready=review_owner_ready,
        publisher_owner_ready=publisher_owner_ready, read_control=read_control,
        read_admission=fresh, read_retained_admission=retained, scope_for=publication.scope,
        prepare_author_candidate=prepare_candidate)
    build = bind_pinned_foo_author_site(manifest=manifest, manifest_sha256=manifest_sha256,
        installation_sha256=config.installation_sha256, release_sha256=config.release_sha256,
        read_control_decision=fresh, read_retained_control_decision=retained,
        observe_workspace=readers["observe_workspace"], senders=senders,
        continue_dispatch=callbacks.continue_dispatch, normal_delivery_ready=callbacks.normal_delivery_ready,
        normal_delivery_restore=callbacks.restore)
    ports = build(composition=composition, orchestration=orchestration, publication=publication)
    _, route_for = compose_foo_author_sender_ports(senders)
    observe = bind_foo_normal_candidate_observer(publication=publication,
        read_current_admission=fresh, read_retained_admission=retained,
        read_author_receipt=bind_existing_foo_author_receipt(publication),
        resolve_terminal_route=route_for, verify_provider=verify_provider)
    install_stock_author_original_retention(orchestration, publication, composition,
                                            sender_ports=stock.sender_ports, read_admission=retained)
    install_normal_checkpoint_reuse(publication, composition)
    return FooNormalAuthorStartup(ports, observe, read_author,
                                  read_author_original, stock.sender_ports.enrollment)
