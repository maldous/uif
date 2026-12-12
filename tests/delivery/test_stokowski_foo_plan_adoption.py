from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import test_stokowski_foo_writable_policy as writable_fixture
from uif.handoff_store import Hold, decode, digest, require, wire
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_foo_normal_owner_configuration import FooNormalOwnerConfiguration
from uif.stokowski_foo_plan_adoption import bind_foo_enrolled_plan_adoption


class Adoption(IsolatedAsyncioTestCase):
    def setUp(self):
        self.fixture = writable_fixture.FooWritablePolicyTest()
        self.fixture.setUp()
        f = self.fixture
        self.config = FooNormalOwnerConfiguration(f.installation, '2'*64, f.root,
            *(Path('/synthetic')/x for x in ('heads', 'plans', 'stages', 'admissions', 'journal')),
            OwnerEndpoint(Path('/p.sock'), 0), OwnerEndpoint(Path('/c.sock'), 983),
            OwnerEndpoint(Path('/n.sock'), 1000), 'control.service')
        self.plan_root, self.stage_root = Path('/independent-plan'), Path('/independent-stage')
        self.subject = digest(dict(project='UIF', issue_id=f.hint.issue_id, scope_sha256=f.hint.scope_sha256))
        self.stage = dict(schema='uif.normal-delivery-policy/1', installation_sha256=f.installation,
            entries=[dict(issue_id=f.hint.issue_id, scope_sha256=f.hint.scope_sha256,
                author_grant_sha256=digest(f.approved.grant.body()['grant']), request_id='delivery-original',
                stage_attempts=[['investigate', 'native-attempt'], ['independent-review', 'review-attempt'],
                                ['publish', 'publish-attempt']], allow_comments=True, allow_uploads=False)])
        self.files = {}
        self.put_approval(self.plan_root, f.envelope)
        self.put_approval(self.stage_root, self.stage)
        self.now = 1000
        self.notify = AsyncMock(return_value='notice')
        self.fail_leaf = None
        modules = ('uif.stokowski_foo_plan_adoption', 'uif.stokowski_foo_writable_policy')
        for module in modules:
            for name, value in (('_protected_directory', lambda root, uid:nullcontext(root)),
                                ('_read_record_at', lambda fd, name, uid:self.files.get(fd/name)),
                                ('_publish_at', self.publish), ('protected_record', self.read)):
                p = patch(module+'.'+name, side_effect=value)
                p.start(); self.addCleanup(p.stop)
        for module in ('uif.stokowski_foo_production_readbacks', 'uif.stokowski_cloudflare.remote_authority'):
            p = patch(module+'.protected_record', side_effect=self.read)
            p.start(); self.addCleanup(p.stop)
        p = patch('uif.stokowski_foo_plan_adoption.os.getresuid', return_value=(0,0,0))
        p.start(); self.addCleanup(p.stop)
        p = patch('uif.stokowski_foo_plan_ready_binding.bind_foo_enrolled_plan_ready_callback',
                  return_value=self.notify)
        p.start(); self.addCleanup(p.stop)
        self.adopt = bind_foo_enrolled_plan_adoption(config=self.config, approval_root=self.plan_root,
            stage_approval_root=self.stage_root, observe_source=f.source,
            ports=NS(remote=NS(clock=lambda:datetime.fromtimestamp(self.now, timezone.utc))),
            project='UIF', repository='maldous/uif', outbox=NS(root=Path('/outbox')))

    def put_approval(self, root, policy, **overrides):
        row = dict(schema='uif.foo-approved-plan-inbox/1', installation_sha256=self.config.installation_sha256,
            release_sha256=self.config.release_sha256, subject_sha256=self.subject,
            approved_policy_sha256=digest(policy), policy=policy)
        self.files[root/('approved-'+self.subject+'.json')] = wire(row | overrides)

    def read(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return decode(self.files[path])

    def publish(self, fd, name, raw, uid):
        if name == self.fail_leaf:
            self.fail_leaf = None
            raise OSError('synthetic interruption')
        path = fd/name
        require(path not in self.files or self.files[path] == raw, 'synthetic_original_conflict')
        created = path not in self.files
        self.files[path] = raw
        return created

    async def test_partial_adoption_retries_exact_original_then_notifies(self):
        head = 'head-'+self.fixture.hint.issue_id+'.json'
        self.fail_leaf = head
        with self.assertRaises(OSError):
            await self.adopt('3'*64, self.fixture.hint)
        self.notify.assert_not_awaited()
        self.assertIn(self.config.plan_heads/(self.fixture.hint.issue_id+'.json'), self.files)
        self.assertNotIn(self.config.stage_policies/head, self.files)
        self.assertEqual('notice', await self.adopt('3'*64, self.fixture.hint))
        originals = dict(self.files)
        self.assertEqual('notice', await self.adopt('3'*64, self.fixture.hint))
        self.assertEqual(originals, self.files)
        self.assertEqual(2, self.notify.await_count)

    async def test_expired_source_and_unapproved_records_write_nothing(self):
        original = dict(self.files)
        self.now = 2000
        with self.assertRaisesRegex(Hold, 'source_grant'):
            await self.adopt('3'*64, self.fixture.hint)
        self.assertEqual(original, self.files)
        self.now = 1000
        self.fixture.source.return_value = None
        with self.assertRaisesRegex(Hold, 'policy_source'):
            await self.adopt('3'*64, self.fixture.hint)
        self.assertEqual(original, self.files)
        self.notify.assert_not_awaited()

    async def test_wrong_approval_pin_release_or_grant_never_adopts(self):
        for changes in ({'approved_policy_sha256':'f'*64}, {'release_sha256':'f'*64},
                        {'subject_sha256':'f'*64}):
            self.put_approval(self.stage_root, self.stage, **changes)
            original = dict(self.files)
            with self.assertRaises(Hold):
                await self.adopt('3'*64, self.fixture.hint)
            self.assertEqual(original, self.files)
        self.stage['entries'][0]['author_grant_sha256'] = 'f'*64
        self.put_approval(self.stage_root, self.stage)
        with self.assertRaisesRegex(Hold, 'stage_binding'):
            await self.adopt('3'*64, self.fixture.hint)
        self.notify.assert_not_awaited()

    async def test_differing_stage_or_plan_heads_are_preserved(self):
        for root, name in ((self.config.stage_policies, 'head-'+self.fixture.hint.issue_id+'.json'),
                           (self.config.plan_heads, self.fixture.hint.issue_id+'.json')):
            path = root/name
            self.files[path] = b'other-original'
            with self.assertRaises(Hold):
                await self.adopt('3'*64, self.fixture.hint)
            self.assertEqual(b'other-original', self.files[path])
            del self.files[path]
        self.notify.assert_not_awaited()

    async def test_absent_approval_defers_without_writing_or_notifying(self):
        del self.files[self.stage_root/('approved-'+self.subject+'.json')]
        original = dict(self.files)
        self.assertIsNone(await self.adopt('3'*64, self.fixture.hint))
        self.assertEqual(original, self.files)
        self.notify.assert_not_awaited()

    async def test_adopted_originals_survive_deferred_notice_and_retry(self):
        self.notify.side_effect = [None, 'notice']
        self.assertIsNone(await self.adopt('3'*64, self.fixture.hint))
        originals = dict(self.files)
        self.assertEqual('notice', await self.adopt('3'*64, self.fixture.hint))
        self.assertEqual(originals, self.files)
