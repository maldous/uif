"""Metadata composition for the existing enrolled SOURCE service."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import digest, require
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_control_normal_delivery import read_normal_delivery_stage_entry
from .stokowski_foo_plan_adoption import bind_plan_adoption
from dataclasses import asdict
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_foo_metadata_owner import FooMetadataOwner
from .stokowski_foo_normal_control_readers import bind_foo_stage_policy_head
from .stokowski_foo_plan_ready import Selection
from .stokowski_foo_plan_ready_outbox import PlanReadyPublisher, ProtectedOutbox
from .stokowski_foo_refill import ReleasedPublication, RefillSourceReceipt
from .stokowski_foo_writable_policy import WritableIssuePolicyDirectories, select_foo_writable_policy


class FooSourceMetadataSite(FooMetadataOwner):
    """Share SOURCE custody and reconciliation, never Native's event subscription.

    Entrypoint calls prelaunch() before accepting requests. After returning the
    refresh reply (so Native can serve readbacks), call after_release(completion).
    Retrying an observe request can repeat that call with its retained completion.
    No call waits for Native while Native is waiting for a SOURCE reply.
    """
    def __init__(self, config, approval_root, stage_root, outbox, identity, verify, selected, released):
        self.config, self.approval_root, self.stage_root = config, approval_root, stage_root
        self.outbox, self.identity, self.verify = outbox, identity, verify
        self.selected, self.released = selected, released
        self.expected_source = None
        self.lock = asyncio.Lock()

    async def retire_expired(self, hint, *, guard, observe_retained_source):
        """Maintenance only. The authority owner must hold exclusion across retirement.

        Use the same paired inboxes as ordinary adoption. A subject-specific
        rotation original is separate from the two independent approvals.
        A subsequent prelaunch or authenticated release performs adoption.
        """
        from .stokowski_foo_expired_plan import reconcile_foo_expired_plan

        async with self.lock:
            identity = self.guard()
            require(hint in tuple(self.candidates()), 'foo_metadata_rotation_subject')
            subject = digest(dict(project=hint.project, issue_id=hint.issue_id,
                                  scope_sha256=hint.scope_sha256))

            def read_rotation():
                require(self.guard() == identity, 'foo_metadata_owner_changed')
                try:
                    return protected_record(self.approval_root / ('rotation-' + subject + '.json'))
                except FileNotFoundError:
                    return None

            def read_successor():
                return tuple(protected_record(root / ('approved-' + subject + '.json'))
                             for root in (self.approval_root, self.stage_root))

            # Cancellation of the caller cannot stop a running filesystem
            # worker. Keep the sole-writer lock until it returns or fails.
            worker = asyncio.create_task(asyncio.to_thread(
                reconcile_foo_expired_plan, config=self.config,
                hint=hint, read_rotation=read_rotation, read_successor=read_successor,
                observe_source=self.observe_source, observe_retained_source=observe_retained_source,
                guard=guard, clock=lambda: datetime.now(timezone.utc)))
            cancelled = False
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    cancelled = True
            result = worker.result()
            if cancelled:
                raise asyncio.CancelledError
            return result

    async def prelaunch(self):
        count = await self.reconcile()
        if self.bootstrap is not None:
            async with self.lock:
                identity = self.guard()
                for hint in tuple(self.candidates()):
                    try:
                        if self.matched_heads(hint) != 2:
                            continue
                        selection = await self.selected(hint.project, hint.issue_id, hint.scope_sha256)
                        if selection is not None:
                            require(self.guard() == identity, 'foo_metadata_owner_changed')
                            def verify_selection():
                                require(self.guard() == identity and self.matched_heads(hint) == 2
                                        and self.read_selection(hint.project, hint.issue_id,
                                                                hint.scope_sha256) == selection,
                                    'foo_first_source_selection_changed')
                            await asyncio.to_thread(self.bootstrap, selection, verify_selection)
                    except (OSError, ValueError, KeyError, TypeError):
                        continue
        return count

    async def after_release(self, completion):
        return await self.reconcile(pinned_sha(completion))


def bind_foo_source_metadata_site(*, config, approval_root, stage_approval_root,
        outbox_root, observe_source, observe_release, observe_refresh,
        select_standing_source, observe_identity, verify_configuration, bootstrap_first_source=None):
    """Use bind_service's original source/release/refresh/selector and SOURCE identity.

    The parent pins these three new protected roots in its SOURCE profile, checks
    separation from its existing roots, and includes them in configuration rereads.
    No credentials, authority client, source-service socket client or new unit.
    """
    from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
    require(type(config) is FooNormalOwnerConfiguration and all(callable(f) for f in
        (observe_source, observe_release, observe_refresh, select_standing_source,
         observe_identity, verify_configuration)), 'foo_source_metadata_binding')
    roots = (approval_root, stage_approval_root, outbox_root)
    outputs = (config.workspace_root, config.plan_heads, config.plan_records,
               config.stage_policies, config.admission_leaves, config.publisher_journal)
    require(all(isinstance(r, Path) and r.is_absolute() and r != Path('/')
                and '..' not in r.parts for r in roots), 'foo_source_metadata_roots')
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i, a in enumerate(roots) for b in roots[i+1:] + outputs),
            'foo_source_metadata_overlap')
    writable = select_foo_writable_policy(policy_path=None, policy_sha256=None,
        installation_sha256=config.installation_sha256, workspace_root=config.workspace_root,
        observe_source=observe_source,
        issue_policies=WritableIssuePolicyDirectories(config.plan_heads, config.plan_records))
    stage = bind_foo_stage_policy_head(directory=config.stage_policies,
                                      installation_sha256=config.installation_sha256)

    def read_selection(project, issue, scope):
        if project != 'UIF':
            return None
        hint = OrdinaryAdmissionCandidate(project, issue, scope)
        envelope, plan, stage_pin = (writable.read_envelope_pin(hint),
                                    writable.read_plan(hint), stage(hint))
        if envelope is None or plan is None or stage_pin is None:
            return None
        entry = read_normal_delivery_stage_entry(
            policy_path=config.stage_policies/('policy-'+stage_pin+'.json'),
            pin=stage_pin, installation=config.installation_sha256, hint=hint)
        source = plan.checkout.plan.attempt.source
        if (entry is None or entry['author_grant_sha256'] != digest(plan.grant.body()['grant'])
                or plan.grant.valid_until <= datetime.now(timezone.utc).timestamp()
                or source.repository != 'maldous/uif' or source.branch != 'develop'
                or source.base != source.head or writable.read_envelope_pin(hint) != envelope
                or stage(hint) != stage_pin):
            return None
        return Selection(config.installation_sha256, project, issue, scope,
                         digest(asdict(source)), envelope, stage_pin)

    async def selected(project, issue, scope):
        return await asyncio.to_thread(read_selection, project, issue, scope)

    async def released(terminal, installation, project):
        if (installation, project) != (config.installation_sha256, 'UIF'):
            return None
        witness = await observe_release(terminal)
        if witness is None:
            return None
        require(type(witness) is ReleasedPublication and witness.completion_sha256 == terminal
                and witness.project == project and witness.repository == 'maldous/uif'
                and witness.verified_merge is not None, 'foo_source_metadata_release')
        receipt = await observe_refresh(witness.operation)
        current = await select_standing_source(project)
        if (type(receipt) is not RefillSourceReceipt or type(current) is not CurrentOrdinarySource
                or receipt.operation != witness.operation or receipt.release_sha256 != witness.release_sha256
                or receipt.source != current.source or current.current_develop != receipt.source.base
                or receipt.source.repository != 'maldous/uif' or receipt.source.branch != 'develop'
                or receipt.source.base != receipt.source.head
                or await observe_release(terminal) != witness):
            return None
        return digest(asdict(receipt.source))

    site = FooSourceMetadataSite(config, approval_root, stage_approval_root,
        ProtectedOutbox(outbox_root), observe_identity, verify_configuration, selected, released)
    site.observe_source = observe_source
    site.read_selection = read_selection
    site.bootstrap = bootstrap_first_source
    publisher = PlanReadyPublisher(selected, released, site.outbox)

    async def notify(terminal, hint):
        return await publisher.publish(terminal, config.installation_sha256,
                                       hint.project, hint.issue_id, hint.scope_sha256)

    def exact_source(source):
        require(site.expected_source is None or digest(asdict(source)) == site.expected_source,
                'foo_metadata_owner_refresh_source')
        return observe_source(source)

    site.adopt = bind_plan_adoption(clock=lambda: datetime.now(timezone.utc), config=config, approval_root=approval_root,
        stage_approval_root=stage_approval_root, observe_source=exact_source,
        project='UIF', repository='maldous/uif', outbox=site.outbox, notify=notify)
    return site
