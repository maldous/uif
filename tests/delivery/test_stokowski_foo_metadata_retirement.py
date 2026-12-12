"""Offline SOURCE retirement with enrolled historical records and real archive/adoption code."""
import asyncio
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_writable_policy as writable_fixture
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import (
    ApprovedOrdinaryAdmission, CurrentOrdinarySource,
)
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_provisioning import _publish_at, _read_record_at
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_expired_plan import _head, rotation_successor_leaf
from uif.stokowski_foo_metadata_site import bind_foo_source_metadata_site
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration

MODULE = 'uif.stokowski_foo_metadata_site'
WRITABLE = 'uif.stokowski_foo_writable_policy'
ADOPTION = 'uif.stokowski_foo_plan_adoption'
OWNER = 'uif.stokowski_foo_metadata_owner'
RETIREMENT = 'uif.stokowski_foo_expired_plan'


class SourceMetadataRetirement(IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.plan_inbox, self.stage_inbox, self.retained_records, self.outbox = (
            self.root / leaf for leaf in ('plan-approval', 'stage-approval', 'retained', 'outbox'))
        fixture = writable_fixture.FooWritablePolicyTest()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.hint = fixture.hint
        self.config = FooNormalOwnerConfiguration(fixture.installation, 'a' * 64,
            self.root / 'workspace',
            *(self.root / sub for sub in ('heads', 'plans', 'stage', 'admissions', 'journal')),
            OwnerEndpoint(self.root / 'publish.sock', 0),
            OwnerEndpoint(self.root / 'control.sock', 983),
            OwnerEndpoint(self.root / 'native.sock', 1000), 'control.service')
        self.old_source = fixture.assignment.source
        self.new_source = replace(self.old_source, base='e' * 40, head='e' * 40, tree='f' * 40)
        self.bundle = self.root / 'prior.bundle'
        self.write(self.bundle, b'synthetic retained source bundle')
        self.old_checkout = self.checkout(self.old_source, self.bundle)
        current_bundle = self.root / 'next.bundle'
        self.write(current_bundle, b'synthetic successor source bundle')
        self.new_checkout = self.checkout(self.new_source, current_bundle)
        self.old_record_path = self.retained_records / (digest(asdict(self.old_source)) + '.json')
        self.old_record = dict(source=asdict(self.old_source), current_develop=self.old_source.base,
            bundle=str(self.bundle), bundle_sha256=self.old_checkout.bundle_sha256,
            project_root=str(self.root / 'historical-project'))
        self.write(self.old_record_path, wire(self.old_record))

        def policies(checkout, expiry, label, hint=self.hint):
            source = checkout.source
            attempt = replace(fixture.assignment, source=source, scope_sha256=hint.scope_sha256,
                              attempts=(label + '-investigate',))
            plan = replace(fixture.approved.checkout.plan, attempt=attempt)
            reviewed = replace(fixture.approved.checkout, plan=plan,
                bundle=checkout.bundle, bundle_sha256=checkout.bundle_sha256)
            reviewed = replace(reviewed, approved_workspace_sha256=digest(reviewed.preimage()))
            grant = replace(fixture.approved.grant, source=source, valid_until=expiry,
                request_id=label + '-original', attempt_id=attempt.attempts[0])
            approved = replace(fixture.approved, checkout=reviewed, grant=grant)
            ordinary = ApprovedOrdinaryAdmission(plan, grant, self.config.workspace_root,
                reviewed.approved_workspace_sha256, self.config.installation_sha256)
            author_policy = dict(schema='uif.foo-writable-author-policy/1',
                installation_sha256=self.config.installation_sha256, entries=[dict(
                    ordinary=asdict(ordinary) | {'workspace_root': str(ordinary.workspace_root)},
                    approved_paths=list(approved.approved_paths), decision_sha256=digest(approved.proof()))])
            stage_policy = dict(schema='uif.normal-delivery-policy/1',
                installation_sha256=self.config.installation_sha256, entries=[dict(
                    issue_id=hint.issue_id, scope_sha256=hint.scope_sha256,
                    author_grant_sha256=digest(grant.body()['grant']), request_id=label + '-deliver',
                    stage_attempts=[[step, label + '-' + step]
                        for step in ('investigate', 'independent-review', 'publish')],
                    allow_comments=True, allow_uploads=False)])
            return author_policy, stage_policy

        self.policies = policies
        prior = policies(self.old_checkout, 2000, 'prior')
        successor = policies(self.new_checkout, 4000, 'next')
        self.approval_files = []
        self.subject = digest(dict(project=self.hint.project, issue_id=self.hint.issue_id,
                                   scope_sha256=self.hint.scope_sha256))
        for root, policy in zip((self.plan_inbox, self.stage_inbox), successor):
            path = root / f'approved-{self.subject}.json'
            self.approval_files.append(path)
            self.write(path, wire(dict(schema='uif.foo-approved-plan-inbox/1', subject_sha256=self.subject,
                installation_sha256=self.config.installation_sha256, release_sha256=self.config.release_sha256,
                approved_policy_sha256=digest(policy), policy=policy)))
        self.heads = (self.config.plan_heads / (self.hint.issue_id + '.json'),
                      self.config.stage_policies / ('head-' + self.hint.issue_id + '.json'))
        self.prior_policies = tuple(root / ('policy-' + digest(policy) + '.json')
            for root, policy in zip((self.config.plan_records, self.config.stage_policies), prior))
        self.old_heads = self.render_heads(prior)
        self.new_heads = self.render_heads(successor)
        for path, raw in zip((*self.heads, *self.prior_policies), (*self.old_heads, *map(wire, prior))):
            self.write(path, raw)
        old_pins = tuple(sha256(raw).hexdigest() for raw in self.old_heads)
        self.archives = tuple(path.with_name(f'expired-{self.hint.issue_id}-{pin}.json')
            for path, pin in zip(self.heads, old_pins))
        self.rotation_path = self.plan_inbox / f'rotation-{self.subject}.json'
        self.approval = dict(schema='uif.foo-approved-expired-plan-rotation/1',
            installation_sha256=self.config.installation_sha256, release_sha256=self.config.release_sha256,
            subject_sha256=self.subject, prior_plan_head_sha256=old_pins[0], prior_stage_head_sha256=old_pins[1],
            prior_valid_until=2000, plan_policy_sha256=digest(successor[0]),
            stage_policy_sha256=digest(successor[1]), valid_until=3500)
        self.write(self.rotation_path, wire(self.approval))
        self.guard_calls = []
        self.protected_reads = []
        self.observe_current = Mock(side_effect=self.current_source)
        self.bind_fixture()
        self.site = self.bind_site()

    def render_heads(self, policies, hint=None):
        hint = self.hint if hint is None else hint
        return tuple(_head(hint, self.config.installation_sha256, digest(policy), plan_records=records)
            for policy, records in zip(policies, (self.config.plan_records, None)))

    @staticmethod
    def write(path, contents):
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            path.chmod(0o600)
        path.write_bytes(contents)
        path.chmod(0o444)

    @staticmethod
    def checkout(source, bundle):
        return CurrentOrdinarySource(source, source.base, bundle, sha256(bundle.read_bytes()).hexdigest())

    def current_source(self, source):
        # The real current-source port refuses use after develop has moved.
        if source != self.new_source:
            raise Hold('fixture_current_develop_changed')
        return self.new_checkout

    @contextmanager
    def authority_fixture(self, hint, approval, grants, identifiers):
        self.assertEqual(identifiers[0], identifiers[1])
        self.assertEqual([g.scope.key.issue_id for g in grants], [hint.issue_id] * 2)
        self.assertEqual((hint, approval), (self.hint, self.approval))
        self.guard_calls.append(approval)
        yield lambda: True  # Synthetic external authority, only for this filesystem test.

    def bind_site(self, **overrides):
        bindings = dict(config=self.config, approval_root=self.plan_inbox,
            stage_approval_root=self.stage_inbox, outbox_root=self.outbox,
            retained_source_records=self.retained_records, observe_source=self.observe_current,
            observe_release=AsyncMock(return_value=None), observe_refresh=AsyncMock(return_value=None),
            select_standing_source=AsyncMock(return_value=self.new_checkout),
            observe_identity=lambda: ControlProcessIdentity(os.getpid(), 'a' * 32),
            verify_configuration=Mock())
        return bind_foo_source_metadata_site(**(bindings | overrides))

    def bind_fixture(self):
        @contextmanager
        def protected_fixture(path, _owner):
            self.assertTrue(path.is_relative_to(self.root))
            fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                yield fd
            finally:
                os.close(fd)

        def protected_record(path):
            self.protected_reads.append(path)
            with protected_fixture(path.parent, 0) as fd:
                raw = _read_record_at(fd, path.name, os.getuid())
            if raw is None:
                raise FileNotFoundError(path)
            return decode(raw)

        async def threaded_fixture(fn, *args, **kwargs):
            return fn(*args, **kwargs)

        self.enterContext(patch.dict(os.environ, INVOCATION_ID='a' * 32))
        self.enterContext(patch.object(os, 'getresuid', return_value=(0, 0, 0)))
        # Execute synchronously in the fixture to avoid sandbox executor teardown.
        self.enterContext(patch.object(asyncio, 'to_thread', threaded_fixture))
        clock = self.enterContext(patch(MODULE + '.datetime'))
        clock.now.return_value = datetime.fromtimestamp(2000, timezone.utc)
        for module in (MODULE, OWNER, ADOPTION, WRITABLE, RETIREMENT, 'uif.stokowski_foo_normal_control_readers'):
            self.enterContext(patch(module + '._protected_directory', protected_fixture))
            self.enterContext(patch(module + '._read_record_at',
                side_effect=lambda fd, name, uid: _read_record_at(fd, name, os.getuid())))
        for module in (ADOPTION, WRITABLE, RETIREMENT):
            self.enterContext(patch(module + '._publish_at',
                side_effect=lambda fd, name, raw, uid: _publish_at(fd, name, raw, os.getuid())))
        for module in (MODULE, OWNER, ADOPTION, WRITABLE,
                'uif.stokowski_foo_production_readbacks', 'uif.stokowski_cloudflare.remote_authority'):
            self.enterContext(patch(module + '.protected_record', protected_record))

    async def test_changed_scope_ordinary_inbox_and_same_original_partial_retirement(self):
        old_hint = replace(self.hint, scope_sha256='7' * 64)
        policies = self.policies(self.old_checkout, 2000, 'prior', old_hint)
        self.old_heads = self.render_heads(policies, old_hint)
        self.prior_policies = tuple(root / ('policy-' + digest(policy) + '.json')
            for root, policy in zip((self.config.plan_records, self.config.stage_policies), policies))
        for path, raw in zip((*self.heads, *self.prior_policies), (*self.old_heads, *map(wire, policies))):
            self.write(path, raw)
        pins = tuple(sha256(raw).hexdigest() for raw in self.old_heads)
        self.approval.update(prior_plan_head_sha256=pins[0], prior_stage_head_sha256=pins[1])
        self.write(self.rotation_path, wire(self.approval))
        self.archives = tuple(path.with_name(f'expired-{self.hint.issue_id}-{pin}.json')
            for path, pin in zip(self.heads, pins))
        protected = {path: path.read_bytes() for path in
            (*self.approval_files, *self.prior_policies, self.rotation_path, self.old_record_path)}
        self.assertEqual(0, await self.site.prelaunch())  # Existing heads conflict with create-only adoption.
        unlink = os.unlink

        def lose_ack_after_first_unlink(name, *args, **kwargs):
            unlink(name, *args, **kwargs)
            if name == self.heads[0].name:
                raise OSError('interrupted retirement')

        with patch.object(os, 'unlink', lose_ack_after_first_unlink), self.assertRaises(OSError):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.assertFalse(self.heads[0].exists())
        self.assertEqual(self.old_heads[1], self.heads[1].read_bytes())
        self.assertEqual(self.old_heads, tuple(path.read_bytes() for path in self.archives))
        self.assertTrue(await self.site.retire_expired(self.hint, guard=self.authority_fixture))
        self.assertFalse(any(path.exists() for path in self.heads))
        self.assertEqual(1, await self.site.prelaunch())
        self.assertFalse(any(self.config.plan_heads.glob('rotated-*.json')))
        self.assertEqual(self.new_heads, tuple(path.read_bytes() for path in self.heads))
        self.assertEqual(protected, {path: path.read_bytes() for path in protected})
        self.assertEqual([self.approval, self.approval], self.guard_calls)
        self.assertGreaterEqual(self.protected_reads.count(self.old_record_path), 2)
        self.assertTrue(all(call.args == (self.new_source,) for call in self.observe_current.call_args_list))

    def stage_same_scope(self):
        leaf = rotation_successor_leaf(self.approval)
        prior = self.policies(self.old_checkout, 2000, 'prior')
        staged = []
        for incumbent, prior_policy in zip(self.approval_files, prior):
            staged_path = incumbent.parent / leaf / incumbent.name
            old = decode(incumbent.read_bytes())
            self.write(staged_path, wire(old))
            self.write(incumbent, wire(old | {'approved_policy_sha256': digest(prior_policy),
                                              'policy': prior_policy}))
            staged.append(staged_path)
        return tuple(staged)

    async def test_same_scope_staged_pair_requires_durable_guarded_completion(self):
        staged = self.stage_same_scope()
        custody = (*staged, *self.approval_files, *self.prior_policies,
                   self.rotation_path, self.old_record_path)
        originals = {path: path.read_bytes() for path in custody}
        self.assertEqual(0, await self.site.prelaunch())
        self.assertEqual(self.old_heads, tuple(path.read_bytes() for path in self.heads))
        self.assertFalse(any(path.exists() for path in self.archives))
        from uif import stokowski_foo_expired_plan as rotation
        publish = rotation._publish_at

        def lose_completion(fd, name, raw, uid):
            if name.startswith('rotated-'):
                raise OSError('lost guarded completion')
            return publish(fd, name, raw, uid)

        with patch.object(rotation, '_publish_at', lose_completion), self.assertRaises(OSError):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.assertFalse(any(path.exists() for path in self.heads))
        self.assertEqual(self.old_heads, tuple(path.read_bytes() for path in self.archives))
        self.assertEqual(0, await self.site.prelaunch())
        self.assertFalse(any(path.exists() for path in self.heads))
        self.assertTrue(await self.site.retire_expired(self.hint, guard=self.authority_fixture))
        completion, = self.config.plan_heads.glob('rotated-*.json')
        self.assertEqual(wire(self.approval), completion.read_bytes())
        self.assertEqual(1, await self.site.prelaunch())
        self.assertEqual(self.new_heads, tuple(path.read_bytes() for path in self.heads))
        self.assertEqual(0, await self.site.prelaunch())
        self.assertEqual(originals, {path: path.read_bytes() for path in custody})

    async def test_same_scope_malformed_stage_or_missing_incumbent_cannot_retire(self):
        staged = self.stage_same_scope()
        raw = staged[1].read_bytes()
        self.write(staged[1], b'[]')
        with self.assertRaises(Hold):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.write(staged[1], raw)
        self.approval_files[0].unlink()
        with self.assertRaisesRegex(Hold, 'incumbent_approval'):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.assertEqual(self.old_heads, tuple(path.read_bytes() for path in self.heads))
        self.assertFalse(any(path.exists() for path in self.archives))
        self.assertFalse(self.guard_calls)

    async def test_exact_subject_protected_rotation_is_required_before_prior_read(self):
        wrong = self.plan_inbox / ('rotation-' + '0' * 64 + '.json')
        self.rotation_path.rename(wrong)
        self.assertFalse(await self.site.retire_expired(self.hint, guard=self.authority_fixture))
        self.assertNotIn(wrong, self.protected_reads)
        self.assertNotIn(self.old_record_path, self.protected_reads)
        self.assertFalse(self.guard_calls)
        wrong.rename(self.rotation_path)
        self.write(self.rotation_path, wire(self.approval | {'subject_sha256': '0' * 64}))
        with self.assertRaisesRegex(Hold, 'foo_expired_plan_rotation'):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.assertEqual(self.old_heads, tuple(path.read_bytes() for path in self.heads))

    async def test_missing_retained_record_or_bundle_drift_holds_before_effect(self):
        self.old_record_path.unlink()
        with self.assertRaises(FileNotFoundError):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.write(self.old_record_path, wire(self.old_record | {'source': asdict(self.new_source)}))
        with self.assertRaisesRegex(Hold, 'retained_source_record'):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.write(self.old_record_path, wire(self.old_record))
        self.write(self.bundle, b'foreign bundle with a valid pathname')
        with self.assertRaisesRegex(Hold, 'bundle_digest'):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture)
        self.assertFalse(any(path.exists() for path in self.archives))
        self.assertFalse(self.guard_calls)
        self.assertEqual(self.old_heads, tuple(path.read_bytes() for path in self.heads))

    async def test_enrolled_retained_reader_cannot_be_overridden_and_guard_is_required(self):
        with self.assertRaisesRegex(Hold, 'retained_override'):
            await self.site.retire_expired(self.hint, guard=self.authority_fixture,
                                           observe_retained_source=lambda _: self.old_checkout)
        with self.assertRaisesRegex(Hold, 'dependencies'):
            await self.site.retire_expired(self.hint, guard=None)
        with self.assertRaisesRegex(Hold, 'overlap'):
            self.bind_site(retained_source_records=self.plan_inbox)
        self.assertFalse(any(path.exists() for path in self.archives))
        self.assertFalse(self.guard_calls)
