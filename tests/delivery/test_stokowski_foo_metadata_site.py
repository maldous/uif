"""SOURCE composition with synthetic protected originals and authenticated-port doubles."""
import os
from datetime import datetime, timezone
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace as NS
from contextlib import nullcontext
from unittest.mock import AsyncMock, Mock, patch

import test_stokowski_foo_plan_adoption as fixture
from uif.handoff_store import digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_metadata_site import bind_foo_source_metadata_site
from uif.stokowski_foo_refill import ReleasedPublication, RefillSourceReceipt


from unittest import IsolatedAsyncioTestCase


class SourceMetadataComposition(IsolatedAsyncioTestCase):
    put_approval = fixture.Adoption.put_approval
    read = fixture.Adoption.read
    publish = fixture.Adoption.publish
    def setUp(self):
        fixture.Adoption.setUp(self)
        async def inline(fn, *args, **kwargs):
            return fn(*args, **kwargs)
        for target, value in (
            ('asyncio.to_thread', inline),
            ('uif.stokowski_foo_normal_control_readers._protected_directory', lambda root,uid:nullcontext(root)),
            ('uif.stokowski_foo_normal_control_readers._read_record_at', lambda fd,name,uid:self.files.get(fd/name)),
            ('uif.stokowski_foo_metadata_owner._protected_directory', lambda root,uid:nullcontext(root)),
            ('uif.stokowski_foo_metadata_owner._read_record_at', lambda fd,name,uid:self.files.get(fd/name)),
            ('uif.stokowski_foo_metadata_owner.protected_record', self.read),
        ):
            p = patch(target, side_effect=value); p.start(); self.addCleanup(p.stop)
        p=patch('uif.stokowski_foo_metadata_site.datetime')
        clock=p.start(); self.addCleanup(p.stop)
        clock.now.return_value=datetime.fromtimestamp(1000, timezone.utc)
        p=patch.dict(os.environ, INVOCATION_ID='a'*32); p.start(); self.addCleanup(p.stop)
        p=patch('os.listdir', return_value=['approved-'+self.subject+'.json'])
        p.start(); self.addCleanup(p.stop)
        source=self.fixture.approved.checkout.plan.attempt.source
        self.release=ReleasedPublication('UIF','maldous/uif','3'*64,'4'*64,'5'*40)
        self.observe_release=AsyncMock(return_value=self.release)
        self.observe_refresh=AsyncMock(return_value=RefillSourceReceipt(
            self.release.operation,source,self.release.release_sha256))
        self.select=AsyncMock(return_value=self.fixture.source.return_value)
        self.site=bind_foo_source_metadata_site(config=self.config, approval_root=self.plan_root,
            stage_approval_root=self.stage_root,outbox_root=Path('/outbox'),
            observe_source=self.fixture.source,observe_release=self.observe_release,
            observe_refresh=self.observe_refresh,select_standing_source=self.select,
            observe_identity=lambda:ControlProcessIdentity(os.getpid(),'a'*32),
            verify_configuration=Mock())
        self.site.outbox.publish=Mock(return_value=True)

    async def test_composition_prelaunch_and_original_release_notice(self):
        self.assertEqual(1,await self.site.prelaunch())
        self.observe_release.assert_not_awaited()
        self.site.outbox.publish.assert_not_called()
        self.assertEqual(1,await self.site.after_release('3'*64))
        notice=self.site.outbox.publish.call_args.args[0]
        self.assertEqual('3'*64,notice.release_operation)
        self.assertEqual(digest(asdict(self.fixture.approved.checkout.plan.attempt.source)),
                         notice.selection.source)
        self.assertEqual(1,await self.site.after_release('3'*64))
        self.assertEqual(notice,self.site.outbox.publish.call_args.args[0])

    async def test_missing_refresh_preserves_originals(self):
        self.observe_refresh.return_value=None
        original=dict(self.files)
        self.assertEqual(0,await self.site.after_release('3'*64))
        self.assertEqual(original,self.files)
        self.site.outbox.publish.assert_not_called()

    async def test_wrong_completion_and_changed_release_fail_closed(self):
        original=dict(self.files)
        self.observe_release.return_value=ReleasedPublication(
            'UIF','maldous/uif','6'*64,'4'*64,'5'*40)
        from uif.handoff_store import Hold
        with self.assertRaises(Hold):
            await self.site.after_release('3'*64)
        self.assertEqual(original,self.files)
        self.site.outbox.publish.assert_not_called()

    async def test_changed_configuration_stops_prelaunch(self):
        from uif.handoff_store import Hold
        original=dict(self.files)
        self.site.verify.side_effect=Hold('configuration_changed')
        with self.assertRaises(Hold):
            await self.site.prelaunch()
        self.assertEqual(original,self.files)


    async def test_later_paired_approval_on_exact_initial_source_is_adopted(self):
        approvals = dict(self.files)
        self.files.clear()
        self.assertEqual(0, await self.site.prelaunch())
        self.files.update(approvals)
        source = self.fixture.approved.checkout.plan.attempt.source
        verify = Mock()
        self.assertEqual(1, await self.site.reconcile(
            initial_source=digest(asdict(source)), verify_initial=verify))
        self.assertGreaterEqual(verify.call_count, 3)
        self.observe_release.assert_not_awaited()
        self.site.outbox.publish.assert_not_called()
        self.assertEqual(0, await self.site.reconcile(
            initial_source=digest(asdict(source)), verify_initial=verify))

    async def test_initial_queue_cannot_adopt_another_source(self):
        original = dict(self.files)
        self.assertEqual(0, await self.site.reconcile(initial_source='f' * 64, verify_initial=Mock()))
        self.assertEqual(original, self.files)

    async def test_initial_queue_requires_live_guard_and_never_impersonates_release(self):
        from uif.handoff_store import Hold
        for kwargs in ({'initial_source': 'f' * 64}, {'verify_initial': Mock()},
                       {'terminal': '3' * 64, 'initial_source': 'f' * 64, 'verify_initial': Mock()}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(Hold, 'owner_initial'):
                await self.site.reconcile(**kwargs)
        original = dict(self.files)
        with self.assertRaisesRegex(Hold, 'changed'):
            await self.site.reconcile(initial_source='f' * 64,
                verify_initial=Mock(side_effect=Hold('changed')))
        self.assertEqual(original, self.files)
