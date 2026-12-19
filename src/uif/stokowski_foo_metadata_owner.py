"""Enrolled metadata maintenance; approval custody never supplies dispatch authority."""
import asyncio
import os
import re
from dataclasses import asdict
from pathlib import Path
from uuid import UUID

from .effect_authority import pinned_sha
from .handoff_store import Hold, decode, digest, require, wire
from .stokowski_cloudflare.launcher import OrdinaryAdmissionCandidate
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_foo_admission_publication_transport import (
    ControlProcessIdentity, bind_control_systemd_identity,
)
from .stokowski_foo_normal_owner_configuration import read_foo_normal_owner_configuration
from .stokowski_foo_plan_adoption import bind_foo_enrolled_plan_adoption
from .stokowski_foo_plan_ready_binding import bind_foo_plan_ready_readbacks
from .stokowski_foo_plan_ready_outbox import ProtectedOutbox
from .stokowski_foo_writable_policy import _protected_directory, _read_record_at


class FooMetadataOwner:
    """Run from the enrolled root service, using the existing release event journal.

    Prelaunch passes None, never a fabricated release. Later ticks require the
    original authenticated release AND completed canonical source refresh before
    touching metadata. A scheduled initial pass is restricted to the independently
    verified established standing source and excluded once release history exists. Conflicting heads remain for their existing refresh owner.
    The Native event journal supplies locators only. It keeps its original consumer.
    """
    def __init__(self, config, approval_root, stage_root, outbox, observe_source,
                 ports, observe_identity, verify_configuration):
        self.config, self.approval_root, self.stage_root = config, approval_root, stage_root
        self.outbox, self.ports = outbox, ports
        self.identity, self.verify = observe_identity, verify_configuration
        self.selected, self.released = bind_foo_plan_ready_readbacks(config=config,
            observe_source=observe_source, ports=ports, project='UIF', repository='maldous/uif')
        self.expected_source = None
        def exact_source(source):
            require(self.expected_source is None or digest(asdict(source)) == self.expected_source,
                    'foo_metadata_owner_refresh_source')
            return observe_source(source)
        self.adopt = bind_foo_enrolled_plan_adoption(config=config, approval_root=approval_root,
            stage_approval_root=stage_root, outbox=outbox, observe_source=exact_source,
            ports=ports, project='UIF', repository='maldous/uif')
        self.lock = asyncio.Lock()

    def guard(self):
        require(os.getresuid() == (0, 0, 0), 'foo_metadata_owner_uid')
        self.verify()
        identity = self.identity()
        require(type(identity) is ControlProcessIdentity and identity.pid == os.getpid()
                and identity.invocation == os.environ.get('INVOCATION_ID'),
                'foo_metadata_owner_identity')
        return identity

    def candidates(self):
        # Enumerate fixed protected inboxes; filenames and policy entries must
        # identify the same subject. Never accept a caller-supplied hint/body.
        with _protected_directory(self.approval_root, 0) as plans, \
                _protected_directory(self.stage_root, 0) as stages:
            for name in sorted(os.listdir(plans)):
                if not re.fullmatch(r'approved-[0-9a-f]{64}\.json', name):
                    continue
                try:
                    raw = _read_record_at(plans, name, 0)
                    stage = _read_record_at(stages, name, 0)
                    if raw is None or stage is None:
                        continue
                    row, paired = decode(raw), decode(stage)
                    entry = paired['policy']['entries']
                    require(type(entry) is list and len(entry) == 1, 'foo_metadata_owner_pair')
                    hint = OrdinaryAdmissionCandidate('UIF', entry[0]['issue_id'], entry[0]['scope_sha256'])
                    subject = digest(dict(project=hint.project, issue_id=hint.issue_id,
                                          scope_sha256=hint.scope_sha256))
                    require(name == 'approved-' + subject + '.json'
                            and row['subject_sha256'] == paired['subject_sha256'] == subject,
                            'foo_metadata_owner_subject')
                    require(type(hint.issue_id) is str and str(UUID(hint.issue_id)) == hint.issue_id
                            and pinned_sha(hint.scope_sha256) == hint.scope_sha256,
                            'foo_metadata_owner_locator')
                except (OSError, ValueError, KeyError, TypeError):
                    # A held subject cannot bring down the shared SOURCE listener.
                    continue
                yield hint

    def matched_heads(self, hint):
        """Hold any differing bytes, including extra fields or a different record path."""
        subject = digest(dict(project=hint.project, issue_id=hint.issue_id,
                              scope_sha256=hint.scope_sha256))
        matched = 0
        for root, name, inbox, schema in (
                (self.config.plan_heads, hint.issue_id + '.json', self.approval_root,
                 'uif.foo-control-writable-plan-head/1'),
                (self.config.stage_policies, 'head-' + hint.issue_id + '.json', self.stage_root,
                 'uif.foo-normal-stage-policy-head/1')):
            approved = protected_record(inbox / ('approved-' + subject + '.json'))
            pin = pinned_sha(approved['approved_policy_sha256'])
            require(set(approved) == {'schema', 'installation_sha256', 'release_sha256',
                    'subject_sha256', 'approved_policy_sha256', 'policy'}
                    and (approved['schema'], approved['installation_sha256'],
                         approved['release_sha256'], approved['subject_sha256'],
                         digest(approved['policy'])) == ('uif.foo-approved-plan-inbox/1',
                    self.config.installation_sha256, self.config.release_sha256, subject, pin),
                    'foo_metadata_owner_approval')
            expected = dict(schema=schema, installation_sha256=self.config.installation_sha256,
                            issue_id=hint.issue_id, scope_sha256=hint.scope_sha256, policy_sha256=pin)
            leaf = 'policy-' + pin + '.json'
            records = self.config.stage_policies
            if root == self.config.plan_heads:
                records = self.config.plan_records
                expected['policy_path'] = str(records / leaf)
            with _protected_directory(root, 0) as fd:
                retained = _read_record_at(fd, name, 0)
            if retained is not None:
                require(retained == wire(expected), 'foo_metadata_owner_stale_head')
                with _protected_directory(records, 0) as fd:
                    require(_read_record_at(fd, leaf, 0) == wire(approved['policy']),
                            'foo_metadata_owner_stale_policy')
                matched += 1
        return matched

    async def reconcile(self, terminal=None, *, initial_source=None, verify_initial=None):
        async with self.lock:
            identity = self.guard()
            require((initial_source is None) == (verify_initial is None)
                    and (verify_initial is None or callable(verify_initial) and terminal is None),
                    'foo_metadata_owner_initial')
            source = None if initial_source is None else pinned_sha(initial_source)
            if verify_initial is not None:
                verify_initial()
            if terminal is not None:
                pinned_sha(terminal)
                source = await self.released(terminal, self.config.installation_sha256, 'UIF')
                if source is None:
                    return 0
            self.expected_source = source
            count = 0
            for hint in tuple(self.candidates()):
                try:
                    require(self.guard() == identity, 'foo_metadata_owner_changed')
                    if terminal is not None and await self.released(
                            terminal, self.config.installation_sha256, 'UIF') != source:
                        continue
                    if verify_initial is not None:
                        verify_initial()
                    existing = self.matched_heads(hint)
                    if terminal is None and existing == 2:
                        continue
                    from .stokowski_foo_writer_barrier import guard_send
                    with guard_send():
                        await self.adopt(terminal, hint)
                    if verify_initial is not None:
                        verify_initial()
                    selected = await self.selected('UIF', hint.issue_id, hint.scope_sha256)
                    if selected is not None and (source is None or selected.source == source):
                        count += 1
                except (OSError, ValueError, KeyError, TypeError):
                    # Keep originals and uncertain partial adoption for retry.
                    continue
            return count

    async def run(self, stop, *, event_root, interval=5, reconcile_first=None,
                  reconcile_retirement=None, reconcile_initial=None):
        """Read durable release locators, even after Native marked its scan delivered.

        Native owns the only release subscription. A notice cannot authorize
        adoption. The release, refreshed source and policy are independently
        read again on every reconciliation. The optional first-source reconciler
        is bound to the independently approved first transition only.
        Initial queue maintenance is separately bounded to the established
        standing source and is excluded by any retained release locator.
        Retirement has its own callback on every tick, including when retained
        release notices permanently exclude the first transition. Its owner
        bounds attempted rotations; a timeout here cannot stop a mutation thread.
        """
        require(reconcile_first is None or callable(reconcile_first), 'foo_metadata_owner_first')
        require(reconcile_initial is None or callable(reconcile_initial), 'foo_metadata_owner_initial')
        require(reconcile_retirement is None or callable(reconcile_retirement),
                'foo_metadata_owner_retirement')
        require(type(interval) in (int, float) and 0 < interval <= 60
                and isinstance(event_root, Path) and event_root.is_absolute()
                and event_root != Path('/') and '..' not in event_root.parts,
                'foo_metadata_owner_interval')
        while not stop.is_set():
            self.guard()
            fd = os.open(event_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                require(info.st_uid == self.config.native_workspace_endpoint.uid
                        and info.st_mode & 0o777 == 0o700 and event_root.resolve() == event_root,
                        'foo_metadata_owner_event_root')
                names = sorted(os.listdir(fd))
            finally:
                os.close(fd)
            if reconcile_retirement is not None:
                try:
                    await reconcile_retirement()
                except (OSError, ValueError, KeyError, TypeError):
                    # Preserve pending originals; a held retirement does not
                    # suppress the independent release-notice path.
                    pass
            if not any(re.fullmatch(r'[a-f0-9]{64}\.(notice|delivered)', name) for name in names):
                for callback in (reconcile_first, reconcile_initial):
                    if callback is None:
                        continue
                    try:
                        await callback()
                    except (OSError, ValueError, KeyError, TypeError):
                        # Initial maintenance never replaces a release notice.
                        pass
            for name in names:
                if stop.is_set():
                    return
                if re.fullmatch(r'[a-f0-9]{64}\.notice', name):
                    try:
                        await self.reconcile(name[:-7])
                    except (Hold, OSError, ValueError):
                        continue
            try:
                await asyncio.wait_for(stop.wait(), interval)
            except TimeoutError:
                pass


def bind_foo_metadata_owner(*, profile_path, profile_sha256, observe_source, ports):
    """Startup supplies pinned protected profile, enrolled source and release ports.

    Profile pins owner configuration (and its authenticated installation/release),
    dedicated root service identity, paired inboxes and the existing ready outbox.
    run reads existing Native release notices without dispatching work.
    """
    profile = protected_record(profile_path)
    require(type(profile) is dict and set(profile) == {'schema', 'owner_path', 'owner_sha256',
        'installation_sha256', 'release_sha256', 'unit', 'approval_root', 'stage_approval_root', 'outbox'}
        and profile['schema'] == 'uif.foo-metadata-owner/1'
        and digest(profile) == pinned_sha(profile_sha256), 'foo_metadata_owner_profile')
    def path(key):
        value = Path(profile[key])
        require(value.is_absolute() and value != Path('/') and '..' not in value.parts,
                'foo_metadata_owner_path')
        return value
    config = read_foo_normal_owner_configuration(path('owner_path'), profile['owner_sha256'])
    require((config.installation_sha256, config.release_sha256) ==
            (profile['installation_sha256'], profile['release_sha256'])
            and profile['unit'] != config.control_unit, 'foo_metadata_owner_enrollment')
    roots = tuple(path(k) for k in ('approval_root', 'stage_approval_root', 'outbox'))
    outputs = (config.workspace_root, config.plan_heads, config.plan_records, config.stage_policies,
               config.admission_leaves, config.publisher_journal)
    require(all(not a.is_relative_to(b) and not b.is_relative_to(a)
                for i, a in enumerate(roots) for b in roots[i+1:] + outputs),
            'foo_metadata_owner_overlap')
    def verify():
        require(protected_record(profile_path) == profile
                and read_foo_normal_owner_configuration(path('owner_path'), profile['owner_sha256']) == config,
                'foo_metadata_owner_configuration_changed')
    return FooMetadataOwner(config, roots[0], roots[1], ProtectedOutbox(roots[2]), observe_source,
                            ports, bind_control_systemd_identity(profile['unit']), verify)
