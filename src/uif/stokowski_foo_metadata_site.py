"""Metadata composition for the existing enrolled SOURCE service."""
import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .effect_authority import pinned_sha
from .handoff_store import Hold, digest, require, wire
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.ordinary_provisioning import _protected_directory, _read_record_at
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_control_normal_delivery import read_normal_delivery_stage_entry
from .stokowski_foo_plan_adoption import bind_plan_adoption
from .stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from .stokowski_foo_metadata_owner import FooMetadataOwner
from .stokowski_foo_expired_plan import (
    _head, _rotation, observe_foo_expired_plan_completion, reconcile_foo_expired_plan, rotation_successor_leaf,
)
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
    def __init__(self, config, approval_root, stage_root, outbox, identity, verify, selected, released,
                 observe_retained_source=None):
        self.config, self.approval_root, self.stage_root = config, approval_root, stage_root
        self.outbox, self.identity, self.verify = outbox, identity, verify
        self.selected, self.released = selected, released
        self.observe_retained_source = observe_retained_source
        self.expected_source = None
        self.lock = asyncio.Lock()

    def _rotation_original(self, subject):
        try:
            return protected_record(self.approval_root / ('rotation-' + subject + '.json'))
        except FileNotFoundError:
            return None

    def _paired_approvals(self, hint, *, roots):
        subject = digest(asdict(hint))
        approvals = tuple(protected_record(root / ('approved-' + subject + '.json')) for root in roots)
        require(all(type(row) is dict and row.keys() == {'schema', 'installation_sha256',
                    'release_sha256', 'subject_sha256', 'approved_policy_sha256', 'policy'}
                    and (row['schema'], row['installation_sha256'], row['release_sha256'],
                         row['subject_sha256']) ==
                        ('uif.foo-approved-plan-inbox/1', self.config.installation_sha256,
                         self.config.release_sha256, subject)
                    and type(row['policy']) is dict
                    and digest(row['policy']) == pinned_sha(row['approved_policy_sha256'])
                    for row in approvals), 'foo_metadata_rotation_successor')
        return approvals

    def _successor_approvals(self, hint, rotation, *, roots):
        approvals = self._paired_approvals(hint, roots=roots)
        require(tuple(row['approved_policy_sha256'] for row in approvals) ==
                (rotation['plan_policy_sha256'], rotation['stage_policy_sha256']),
                'foo_metadata_rotation_successor')
        return approvals

    def _staged_inboxes(self, rotation):
        leaf = rotation_successor_leaf(rotation)
        return self.approval_root / leaf, self.stage_root / leaf

    def _completed_rotation(self, hint):
        rotation = self._rotation_original(digest(asdict(hint)))
        if rotation is None or not observe_foo_expired_plan_completion(self.config, hint, rotation):
            return None
        roots = self._staged_inboxes(rotation)
        return roots, self._successor_approvals(hint, rotation, roots=roots)

    def matched_heads(self, hint):
        selected = self._completed_rotation(hint)
        if selected is None:
            return super().matched_heads(hint)
        _, (plan, stage) = selected
        matched = 0
        for root, name, records, policy in (
                (self.config.plan_heads, hint.issue_id + '.json', self.config.plan_records, plan),
                (self.config.stage_policies, 'head-' + hint.issue_id + '.json', None, stage)):
            pin = policy['approved_policy_sha256']
            with _protected_directory(root, 0) as fd:
                retained = _read_record_at(fd, name, 0)
            if retained is not None:
                require(retained == _head(hint, self.config.installation_sha256, pin, plan_records=records),
                        'foo_metadata_owner_stale_head')
                with _protected_directory(records or root, 0) as fd:
                    require(_read_record_at(fd, 'policy-' + pin + '.json', 0) == wire(policy['policy']),
                            'foo_metadata_owner_stale_policy')
                matched += 1
        return matched

    async def retire_expired(self, hint, *, guard, observe_retained_source=None):
        """Maintenance only. The authority owner must hold exclusion across retirement.

        Use the same paired inboxes as ordinary adoption. A subject-specific
        rotation original is separate from the two independent approvals.
        When retained records are enrolled, their reader owns historical
        evidence. A subsequent prelaunch or authenticated release performs adoption.
        """
        async with self.lock:
            identity = self.guard()
            require(type(hint) is OrdinaryAdmissionCandidate and hint.project == 'UIF',
                    'foo_metadata_rotation_subject')
            retained = self.observe_retained_source
            if retained is not None:
                require(observe_retained_source is None, 'foo_metadata_rotation_retained_override')
            else:
                retained = observe_retained_source
            subject = digest(asdict(hint))

            def read_rotation():
                require(self.guard() == identity, 'foo_metadata_owner_changed')
                return self._rotation_original(subject)

            def retire():
                from .stokowski_foo_writer_barrier import guard_send
                with guard_send():
                    return retire_guarded()

            def retire_guarded():
                rotation = read_rotation()
                if rotation is None:
                    return False
                rotation, _, successor_pins = _rotation(self.config, hint, rotation)
                incumbent_roots = (self.approval_root, self.stage_root)
                try:
                    incumbent = self._paired_approvals(hint, roots=incumbent_roots)
                except FileNotFoundError as exc:
                    raise Hold('foo_metadata_rotation_incumbent_approval') from exc
                incumbent_pins = tuple(row['approved_policy_sha256'] for row in incumbent)
                staged = incumbent_pins != successor_pins
                if staged:
                    require(hint in self.candidates(), 'foo_metadata_rotation_incumbent_approval')
                inboxes = self._staged_inboxes(rotation) if staged else incumbent_roots

                def read_successor():
                    require(read_rotation() == rotation
                            and self._paired_approvals(hint, roots=incumbent_roots) == incumbent,
                            'foo_metadata_rotation_changed')
                    return self._successor_approvals(hint, rotation, roots=inboxes)

                return reconcile_foo_expired_plan(config=self.config, hint=hint,
                    read_rotation=read_rotation, read_successor=read_successor,
                    observe_source=self.observe_source, observe_retained_source=retained,
                    guard=guard, clock=lambda: datetime.now(timezone.utc),
                    retained_inbox_pins=incumbent_pins if staged else None)

            # Cancellation of the caller cannot stop a running filesystem
            # worker. Keep the sole-writer lock until it returns or fails.
            worker = asyncio.create_task(asyncio.to_thread(retire))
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
        select_standing_source, observe_identity, verify_configuration, bootstrap_first_source=None,
        retained_source_records=None):
    """Use bind_service's original source/release/refresh/selector and SOURCE identity.

    The parent pins these three new protected roots in its SOURCE profile, checks
    separation from its existing roots, and includes them in configuration rereads.
    The optional retained directory is the Native enrollment's existing source
    record root. It is only used by approved retirement, alongside independent
    authority exclusion.
    """
    from .stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
    require(type(config) is FooNormalOwnerConfiguration and all(callable(f) for f in
        (observe_source, observe_release, observe_refresh, select_standing_source,
         observe_identity, verify_configuration)), 'foo_source_metadata_binding')
    roots = (approval_root, stage_approval_root, outbox_root)
    if retained_source_records is not None:
        roots += (retained_source_records,)
    outputs = (config.workspace_root, config.plan_heads, config.plan_records,
               config.stage_policies, config.admission_leaves, config.publisher_journal)
    require(all(isinstance(r, Path) and r.is_absolute() and r != Path('/')
                and '..' not in r.parts for r in roots), 'foo_source_metadata_roots')
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i, a in enumerate(roots) for b in roots[i+1:] + outputs),
            'foo_source_metadata_overlap')
    retained = None
    if retained_source_records is not None:
        from .stokowski_foo_author_owner_site import bind_retained_author_source_reader
        retained = bind_retained_author_source_reader(retained_source_records)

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
        ProtectedOutbox(outbox_root), observe_identity, verify_configuration, selected, released,
        observe_retained_source=retained)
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

    def adoption(plan_root, stage_root, verify=None):
        def observed(source):
            if verify is not None:
                verify()
            return exact_source(source)

        return bind_plan_adoption(clock=lambda: datetime.now(timezone.utc), config=config,
            approval_root=plan_root, stage_approval_root=stage_root, observe_source=observed,
            project='UIF', repository='maldous/uif', outbox=site.outbox, notify=notify)

    ordinary = adoption(approval_root, stage_approval_root)

    async def adopt(terminal, hint):
        completed = site._completed_rotation(hint)
        if completed is None:
            return await ordinary(terminal, hint)
        roots, _ = completed
        def verify():
            require(site._completed_rotation(hint) == completed, 'foo_metadata_rotation_changed')
        return await adoption(*roots, verify=verify)(terminal, hint)

    site.adopt = adopt
    return site
