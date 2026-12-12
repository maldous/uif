"""Adopt independently approved plan/stage originals before a plan-ready notice."""
import asyncio
import os
from pathlib import Path
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_control_normal_delivery import NormalDeliveryGrant, read_normal_delivery_stage_entry
from .stokowski_foo_production_readbacks import bind_foo_approved_plan_inbox
from .stokowski_foo_writable_policy import (
    _approved_foo_plan_from_envelope, _protected_directory, _publish_at, _read_record_at,
)


def bind_foo_enrolled_plan_adoption(*, config, approval_root, stage_approval_root,
                                    observe_source, ports, project, repository, outbox):
    """Retry the same protected originals, including a lost outbox acknowledgment.

    Neither refresh nor readiness creates approval. Stage approvals use the same
    protected inbox envelope as plans, with their own independently retained pin.
    Only the enrolled metadata owner writes; Native consumes the separate outbox.
    """
    from .stokowski_foo_plan_ready_binding import bind_foo_enrolled_plan_ready_callback

    notify = bind_foo_enrolled_plan_ready_callback(config=config, observe_source=observe_source,
        ports=ports, project=project, repository=repository, outbox=outbox)

    return bind_plan_adoption(config=config, approval_root=approval_root,
        stage_approval_root=stage_approval_root, observe_source=observe_source,
        project=project, repository=repository, outbox=outbox, notify=notify, clock=ports.remote.clock)


def bind_plan_adoption(*, config, approval_root, stage_approval_root, observe_source,
                       project, repository, outbox, notify, clock):
    """Shared protected adoption for Native and the independently bound SOURCE service."""
    require(callable(clock) and callable(notify), "foo_plan_adoption_readers")
    require(project == "UIF" and repository == "maldous/uif"
            and isinstance(stage_approval_root, Path) and stage_approval_root.is_absolute()
            and stage_approval_root != Path("/") and ".." not in stage_approval_root.parts,
            "foo_plan_adoption_binding")
    for output in (approval_root, config.plan_heads, config.plan_records, config.workspace_root,
                   config.stage_policies, config.admission_leaves, config.publisher_journal, outbox.root):
        require(not stage_approval_root.is_relative_to(output)
                and not output.is_relative_to(stage_approval_root), "foo_plan_adoption_overlap")
    def adopt(hint):
        require(os.getresuid() == (0, 0, 0) and type(hint) is OrdinaryAdmissionCandidate
                and hint.project == project and str(UUID(hint.issue_id)) == hint.issue_id,
                "foo_plan_adoption_owner")
        subject = digest(dict(project=project, issue_id=hint.issue_id, scope_sha256=hint.scope_sha256))
        def approval(root):
            row = protected_record(root / ("approved-" + subject + ".json"))
            require(type(row) is dict and set(row) == {"schema", "installation_sha256",
                "release_sha256", "subject_sha256", "approved_policy_sha256", "policy"}
                and (row["schema"], row["installation_sha256"], row["release_sha256"], row["subject_sha256"])
                == ("uif.foo-approved-plan-inbox/1", config.installation_sha256,
                    config.release_sha256, subject)
                and pinned_sha(row["approved_policy_sha256"]) == digest(row["policy"]),
                "foo_plan_adoption_approval")
            return row
        try:
            plan_row, stage_row = approval(approval_root), approval(stage_approval_root)
        except FileNotFoundError:
            return False
        # Validate both originals before publishing either head.
        found = _approved_foo_plan_from_envelope(envelope=plan_row["policy"], hint=hint,
            policy_pin=plan_row["approved_policy_sha256"], installation=config.installation_sha256,
            workspace_root=config.workspace_root, observe_source=observe_source)
        require(found is not None and len(plan_row["policy"]["entries"]) == 1, "foo_plan_adoption_plan")
        plan = found[0]
        source = plan.checkout.plan.attempt.source
        require(source.repository == repository and source.branch == "develop" and source.base == source.head
                and plan.grant.valid_until > clock().timestamp(), "foo_plan_adoption_source_grant")
        document = decode(wire(stage_row["policy"]))
        require(type(document) is dict and set(document) == {"schema", "installation_sha256", "entries"}
                and document["schema"] == "uif.normal-delivery-policy/1"
                and document["installation_sha256"] == config.installation_sha256
                and type(document["entries"]) is list and len(document["entries"]) == 1,
                "foo_plan_adoption_stage")
        entry = document["entries"][0]
        require(type(entry) is dict and set(entry) == {"issue_id", "scope_sha256", "author_grant_sha256",
                    "request_id", "stage_attempts", "allow_comments", "allow_uploads"}
                and (entry["issue_id"], entry["scope_sha256"], entry["author_grant_sha256"])
                == (hint.issue_id, hint.scope_sha256, digest(plan.grant.body()["grant"]))
                and type(entry["stage_attempts"]) is list, "foo_plan_adoption_stage_binding")
        NormalDeliveryGrant(plan.grant, entry["request_id"], tuple(tuple(r) for r in entry["stage_attempts"]),
                            entry["allow_comments"], entry["allow_uploads"])
        pin = stage_row["approved_policy_sha256"]
        head = wire(dict(schema="uif.foo-normal-stage-policy-head/1",
            installation_sha256=config.installation_sha256, issue_id=hint.issue_id,
            scope_sha256=hint.scope_sha256, policy_sha256=pin))
        with _protected_directory(config.stage_policies, 0) as fd:
            name = "head-" + hint.issue_id + ".json"
            retained = _read_record_at(fd, name, 0)
            require(retained is None or retained == head, "foo_plan_adoption_stage_head_conflict")
            require(approval(approval_root) == plan_row and approval(stage_approval_root) == stage_row,
                    "foo_plan_adoption_changed")
            def exact_source(source):
                require(approval(approval_root) == plan_row and approval(stage_approval_root) == stage_row
                        and plan.grant.valid_until > clock().timestamp(),
                        "foo_plan_adoption_changed")
                return observe_source(source)
            adopt_plan = bind_foo_approved_plan_inbox(config=config, approval_root=approval_root,
                                                     observe_source=exact_source)
            result = adopt_plan(hint)
            require(result is not None and result["policy_sha256"] == plan_row["approved_policy_sha256"],
                    "foo_plan_adoption_plan_readback")
            _publish_at(fd, "policy-" + pin + ".json", wire(document), 0)
            require(read_normal_delivery_stage_entry(policy_path=config.stage_policies / ("policy-" + pin + ".json"),
                pin=pin, installation=config.installation_sha256, hint=hint) == entry,
                "foo_plan_adoption_stage_readback")
            require(approval(approval_root) == plan_row and approval(stage_approval_root) == stage_row
                    and plan.grant.valid_until > clock().timestamp(),
                    "foo_plan_adoption_changed")
            _publish_at(fd, name, head, 0)
            require(_read_record_at(fd, name, 0) == head, "foo_plan_adoption_head_readback")
        return True

    async def reconcile(terminal, hint):
        if not await asyncio.to_thread(adopt, hint) or terminal is None:
            return None
        # Notice absence/failure never undoes adopted originals. Reconcile the
        # same terminal/hint again after release arrival or a lost response.
        return await notify(terminal, hint)

    return reconcile
