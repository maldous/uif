"""Detached owner exercises using independently paired synthetic approvals."""
import os
from dataclasses import asdict
from contextlib import nullcontext
from types import SimpleNamespace as NS
from unittest.mock import ANY, AsyncMock, Mock, patch

import test_stokowski_foo_plan_adoption as adoption_fixture
from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_metadata_owner import FooMetadataOwner, bind_foo_metadata_owner


class MetadataOwner(adoption_fixture.Adoption):
    def setUp(self):
        super().setUp()
        async def inline(function, *args, **kwargs):
            return function(*args, **kwargs)
        p = patch('asyncio.to_thread', side_effect=inline)
        p.start(); self.addCleanup(p.stop)
        self.source_pin = digest(asdict(self.fixture.approved.checkout.plan.attempt.source))
        self.selected = AsyncMock(return_value=NS(source=self.source_pin))
        self.released = AsyncMock(return_value=self.source_pin)
        self.verify = Mock()
        self.identity = Mock(return_value=ControlProcessIdentity(os.getpid(), 'a'*32))
        self.diagnostic = Mock()
        for name, value in (('_protected_directory', lambda root, uid: nullcontext(root)),
                            ('_read_record_at', lambda root, name, uid:self.files.get(root/name)),
                            ('protected_record', self.read),
                            ('bind_foo_plan_ready_readbacks', lambda **kw:(self.selected,self.released))):
            p = patch('uif.stokowski_foo_metadata_owner.'+name, side_effect=value)
            p.start(); self.addCleanup(p.stop)
        p = patch('uif.stokowski_foo_metadata_owner.os.listdir',
                  return_value=['approved-'+self.subject+'.json'])
        p.start(); self.addCleanup(p.stop)
        p = patch.dict(os.environ, INVOCATION_ID='a'*32)
        p.start(); self.addCleanup(p.stop)
        p = patch('uif.stokowski_foo_metadata_owner.record_diagnostic', self.diagnostic)
        p.start(); self.addCleanup(p.stop)
        self.owner = FooMetadataOwner(self.config, self.plan_root, self.stage_root,
            NS(root=self.config.plan_heads.parent/'outbox'), self.fixture.source,
            NS(remote=NS(clock=lambda:__import__('datetime').datetime.fromtimestamp(
                self.now, __import__('datetime').timezone.utc))), self.identity, self.verify)

    async def test_prelaunch_without_previous_release(self):
        self.assertEqual(1, await self.owner.reconcile())
        self.released.assert_not_awaited()
        self.notify.assert_not_awaited()
        original = dict(self.files)
        self.assertEqual(0, await self.owner.reconcile())
        self.assertEqual(original, self.files)

    async def test_missing_pair_does_not_adopt(self):
        del self.files[self.stage_root/('approved-'+self.subject+'.json')]
        original = dict(self.files)
        self.assertEqual(0, await self.owner.reconcile())
        self.assertEqual(original, self.files)
        self.notify.assert_not_awaited()
        self.assertTrue(any(call.args[3] == 'metadata_inbox_incomplete'
                            for call in self.diagnostic.call_args_list))

    async def test_release_and_refresh_required_before_metadata_effect(self):
        self.released.return_value = None
        original = dict(self.files)
        self.assertEqual(0, await self.owner.reconcile('3'*64))
        self.assertEqual(original, self.files)
        self.notify.assert_not_awaited()
        self.diagnostic.assert_called_with('ordinary', 'reconcile', 'empty', 'metadata_release_pending',
                                           ANY, operation='3'*64)
        self.released.return_value = self.source_pin
        self.assertEqual(1, await self.owner.reconcile('3'*64))
        self.notify.assert_awaited_once_with('3'*64, self.fixture.hint)

    async def test_stale_head_preserved_for_new_scope(self):
        path = self.config.plan_heads/(self.fixture.hint.issue_id+'.json')
        self.files[path] = b'stale-original'
        original = dict(self.files)
        self.assertEqual(0, await self.owner.reconcile())
        self.assertEqual(0, await self.owner.reconcile('3'*64))
        self.assertEqual(original, self.files)
        self.notify.assert_not_awaited()

    async def test_identity_and_changed_configuration_fail_closed(self):
        original = dict(self.files)
        self.identity.return_value = ControlProcessIdentity(os.getpid()+1, 'a'*32)
        with self.assertRaises(Hold):
            await self.owner.reconcile()
        self.identity.return_value = ControlProcessIdentity(os.getpid(), 'a'*32)
        self.verify.side_effect = Hold('changed_configuration')
        with self.assertRaises(Hold):
            await self.owner.reconcile()
        self.assertEqual(original, self.files)

    async def test_bad_profile_never_binds(self):
        with patch('uif.stokowski_foo_metadata_owner.protected_record', return_value={}):
            with self.assertRaises(Hold):
                bind_foo_metadata_owner(profile_path=self.plan_root/'profile.json',
                    profile_sha256='a'*64, observe_source=self.fixture.source, ports=NS())

    async def test_refreshed_source_mismatch_never_writes(self):
        self.released.return_value = 'f'*64
        original = dict(self.files)
        self.assertEqual(0, await self.owner.reconcile('3'*64))
        self.assertEqual(original, self.files)
        self.notify.assert_not_awaited()

    async def test_native_delivered_scan_still_allows_later_metadata_replay(self):
        import asyncio
        from pathlib import Path
        from tempfile import TemporaryDirectory
        stop = asyncio.Event()
        async def check(pin):
            self.assertEqual(pin, 'a'*64)
            stop.set()
        self.owner.reconcile = AsyncMock(side_effect=check)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            with patch('os.listdir', return_value=['a'*64+'.notice', 'a'*64+'.delivered']), \
                    patch('os.fstat', return_value=NS(st_mode=0o40700, st_uid=1000)):
                await asyncio.wait_for(self.owner.run(stop, event_root=root), 1)
        self.owner.reconcile.assert_awaited_once_with('a'*64)

    async def test_first_source_retry_only_before_release_and_while_running(self):
        import asyncio
        from pathlib import Path
        from tempfile import TemporaryDirectory
        for names in ([], ['a'*64+'.notice'], ['a'*64+'.delivered']):
            stop = asyncio.Event()
            first = AsyncMock(side_effect=stop.set)
            async def released(pin):
                stop.set()
            self.owner.reconcile = AsyncMock(side_effect=released)
            with TemporaryDirectory() as temp, patch('os.listdir', return_value=names), \
                    patch('os.fstat', return_value=NS(st_mode=0o40700, st_uid=1000)):
                if names and names[0].endswith('.delivered'):
                    asyncio.get_running_loop().call_soon(stop.set)
                await asyncio.wait_for(self.owner.run(stop, event_root=Path(temp),
                                                       reconcile_first=first), 1)
            self.assertEqual(int(not names), first.await_count)
