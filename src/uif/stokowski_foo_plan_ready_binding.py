"""Explicit enrollment for plan-ready wake; no admission or deployment effect."""
import asyncio
from dataclasses import asdict
from pathlib import Path

from .handoff_store import Hold, digest, require
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_control_normal_delivery import read_normal_delivery_stage_entry
from .stokowski_foo_normal_control_readers import bind_foo_stage_policy_head
from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from .stokowski_foo_plan_ready import NativeAckJournal, Selection
from .stokowski_foo_plan_ready_outbox import PlanReadyPublisher, ProtectedOutbox
from .stokowski_foo_refill import (
    FooReleaseRefill, RefillSourceReceipt, ReleasedPublication, ReleasedTerminal,
    bind_normal_release_observer, bind_publication_release_observer, refill_witness_scope,
)
from .stokowski_foo_writable_policy import WritableIssuePolicyDirectories, select_foo_writable_policy


def bind_foo_plan_ready_readbacks(*, config, observe_source, ports, project, repository):
    """Build read-only callbacks from the enrolled normal owner inputs."""
    require(type(config) is FooNormalOwnerConfiguration and type(ports) is FooReleaseRefill
            and callable(getattr(ports.remote, "clock", None)),
            "foo_plan_ready_owner_inputs")
    writable = select_foo_writable_policy(
        policy_path=None, policy_sha256=None, installation_sha256=config.installation_sha256,
        workspace_root=config.workspace_root, observe_source=observe_source,
        issue_policies=WritableIssuePolicyDirectories(config.plan_heads, config.plan_records),
    )
    stage = bind_foo_stage_policy_head(directory=config.stage_policies,
                                      installation_sha256=config.installation_sha256)
    async def retained(terminal):
        row = await ports.read_retained(terminal)
        if (type(row) is tuple and len(row) == 2
                and getattr(row[1], "installation_sha256", None) == config.installation_sha256):
            return row
        return None

    release = (bind_publication_release_observer if ports.publication_completion
               else bind_normal_release_observer)(
        remote=ports.remote, repository=repository, read_retained=retained,
    )

    def read_heads(project_name, issue, scope):
        if project_name != project:
            return None
        hint = OrdinaryAdmissionCandidate(project, issue, scope)
        envelope = writable.read_envelope_pin(hint)
        plan = writable.read_plan(hint)
        stage_pin = stage(hint)
        if (envelope is None or plan is None or stage_pin is None
                or writable.read_envelope_pin(hint) != envelope or stage(hint) != stage_pin):
            return None
        entry = read_normal_delivery_stage_entry(
            policy_path=config.stage_policies / ("policy-" + stage_pin + ".json"),
            pin=stage_pin, installation=config.installation_sha256, hint=hint,
        )
        if (entry is None or entry["author_grant_sha256"] != digest(plan.grant.body()["grant"])
                or plan.grant.valid_until <= ports.remote.clock().timestamp()
                or stage(hint) != stage_pin or writable.read_envelope_pin(hint) != envelope):
            return None
        source = plan.checkout.plan.attempt.source
        if source.repository != repository or source.branch != "develop" or source.base != source.head:
            return None
        return Selection(config.installation_sha256, project, issue, scope,
                         digest(asdict(source)), envelope, stage_pin)

    async def selected(project_name, issue, scope):
        return await asyncio.to_thread(read_heads, project_name, issue, scope)

    async def released_source(terminal, installation, project_name):
        if (installation, project_name) != (config.installation_sha256, project):
            return None
        witness = await release(terminal)
        if (type(witness) not in (ReleasedPublication, ReleasedTerminal)
                or refill_witness_scope(witness) != (project, repository)
               ):
            return None
        receipt = await ports.observe_refresh(witness.operation)
        current = await ports.select_standing_source(project)
        if (type(receipt) is not RefillSourceReceipt or type(current) is not CurrentOrdinarySource
                or (receipt.operation, receipt.release_sha256) != (witness.operation, witness.release_sha256)
                or receipt.source != current.source or current.current_develop != receipt.source.base
                or receipt.source.repository != repository or receipt.source.branch != "develop"
                or receipt.source.base != receipt.source.head or await release(terminal) != witness):
            return None
        return digest(asdict(receipt.source))

    return selected, released_source


def bind_foo_enrolled_plan_ready_callback(*, config, observe_source, ports, project, repository,
                                         outbox: ProtectedOutbox):
    """Return an after-adoption callback for the explicitly enrolled metadata owner.

    Call again on durable owner reconciliation if either original has not arrived.
    This remains a sibling of policy adoption, never its success condition.
    """
    selected, released_source = bind_foo_plan_ready_readbacks(
        config=config, observe_source=observe_source, ports=ports, project=project, repository=repository,
    )
    publisher = PlanReadyPublisher(selected, released_source, outbox)

    async def on_metadata_adopted(terminal, hint):
        if type(hint) is not OrdinaryAdmissionCandidate or hint.project != project:
            return None
        try:
            return await publisher.publish(terminal, config.installation_sha256,
                                           project, hint.issue_id, hint.scope_sha256)
        except (Hold, OSError, ValueError):
            return None

    return on_metadata_adopted


def bind_foo_enrolled_plan_ready_native(*, composition, config, observe_source, ports, project,
                                       repository, outbox: ProtectedOutbox, ack_root: Path):
    """Install only when an enrolled Native entry supplies all protected ports."""
    selected, released_source = bind_foo_plan_ready_readbacks(
        config=config, observe_source=observe_source, ports=ports, project=project, repository=repository,
    )
    return composition.install_normal_plan_ready_replay(
        project, selected, released_source, outbox, NativeAckJournal(ack_root),
    )
