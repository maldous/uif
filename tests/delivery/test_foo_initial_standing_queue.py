"""Initial SOURCE wake uses detached standing records and Native readback doubles."""
from copy import deepcopy
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from tools.delivery import run_foo_normal_source_owner as source_owner
from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource


class InitialStandingQueueTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.source = SourcePin('maldous/uif', 'develop', 'a' * 40, 'a' * 40, 'b' * 40)
        self.record = dict(schema='uif.ordinary-standing-source/1', project='UIF', source=asdict(self.source))
        self.events, self.journal = [], []
        self.site = SimpleNamespace(reconcile=AsyncMock(return_value=1), bootstrap=Mock(),
            candidates=Mock(return_value=('pending',)), matched_heads=Mock(return_value=0))
        self.select = AsyncMock(return_value=CurrentOrdinarySource(
            self.source, self.source.base, Path('/detached/bundle'), 'c' * 64))
        self.verify = Mock()
        self.enterContext(patch.object(source_owner, 'protected_record', side_effect=lambda _: deepcopy(self.record)))
        self.enterContext(patch.object(source_owner.os, 'listdir', side_effect=lambda root:
                                      self.events if root == Path('/detached/events') else self.journal))
        self.tick = source_owner.bind_initial_standing_queue(source_root=Path('/detached/source'),
            journal_root=Path('/detached/journal'), event_root=Path('/detached/events'),
            select_standing_source=self.select, site=self.site, verify_configuration=self.verify)

    async def test_existing_standing_source_is_reconciled_without_bootstrap_or_release(self):
        self.assertEqual(1, await self.tick())
        self.select.assert_awaited_once_with('UIF')
        kwargs = self.site.reconcile.call_args.kwargs
        self.assertEqual(kwargs['initial_source'], digest(asdict(self.source)))
        self.assertNotIn('terminal', kwargs)
        kwargs['verify_initial']()
        self.site.bootstrap.assert_not_called()

    async def test_maintenance_pointer_reconciles_only_its_verified_bundle(self):
        from uif.stokowski_cloudflare.ordinary_standing_source import MAINTENANCE_SCHEMA
        self.record.update(schema=MAINTENANCE_SCHEMA, operation='a' * 64,
                           approval_sha256='b' * 64, bundle_sha256='c' * 64)
        current = self.select.return_value
        self.select.return_value = replace(current, bundle_sha256='d' * 64)
        with self.assertRaisesRegex(Hold, 'foo_initial_queue_current'):
            await self.tick()
        self.site.reconcile.assert_not_awaited()
        self.select.return_value = current
        self.assertEqual(await self.tick(), 1)
        self.events.append('c' * 64 + '.notice')
        self.assertEqual(await self.tick(), 0)
        self.site.reconcile.assert_awaited_once()
        self.site.bootstrap.assert_not_called()

    async def test_any_retained_notice_publication_or_intent_excludes_initial_path(self):
        for bucket, value in ((self.events, 'a' * 64 + '.notice'),
                              (self.events, 'b' * 64 + '.delivered'),
                              (self.journal, 'original.publish-intent'),
                              (self.journal, 'original.published')):
            with self.subTest(value=value):
                bucket.append(value)
                self.assertEqual(0, await self.tick())
                bucket.clear()
        self.select.assert_not_awaited()
        self.site.reconcile.assert_not_awaited()
        self.record['schema'] = 'uif.ordinary-standing-source-publication/1'
        self.assertEqual(0, await self.tick())

    async def test_selector_must_match_actual_standing_and_current_develop(self):
        for current in (None, replace(self.select.return_value, current_develop='d' * 40),
                        replace(self.select.return_value, source=replace(self.source, tree='e' * 40))):
            self.select.return_value = current
            with self.assertRaisesRegex(Hold, 'queue_current'):
                await self.tick()
        self.site.reconcile.assert_not_awaited()

    async def test_standing_or_release_change_is_rechecked_during_adoption(self):
        await self.tick()
        guard = self.site.reconcile.call_args.kwargs['verify_initial']
        self.record['source']['tree'] = 'f' * 40
        with self.assertRaisesRegex(Hold, 'queue_changed'):
            guard()
        self.record['source'] = asdict(self.source)
        self.events.append('a' * 64 + '.notice')
        with self.assertRaisesRegex(Hold, 'queue_changed'):
            guard()

    async def test_change_while_waiting_for_native_readback_prevents_reconcile(self):
        async def select(project):
            self.journal.append('original.publish-intent')
            return CurrentOrdinarySource(self.source, self.source.base, Path('/detached/bundle'), 'c' * 64)
        self.select.side_effect = select
        with self.assertRaisesRegex(Hold, 'queue_changed'):
            await self.tick()
        self.site.reconcile.assert_not_awaited()


    async def test_empty_or_fully_adopted_inbox_does_not_read_native_source(self):
        for hints, heads in (((), 0), (('adopted',), 2)):
            with self.subTest(hints=hints):
                self.site.candidates.return_value = hints
                self.site.matched_heads.return_value = heads
                self.assertEqual(0, await self.tick())
        self.select.assert_not_awaited()
        self.site.reconcile.assert_not_awaited()

    async def test_conflicting_first_subject_does_not_starve_later_pending_pair(self):
        self.site.candidates.return_value = ('conflicting', 'eligible')
        self.site.matched_heads.side_effect = (Hold('stale_head'), 1)
        self.assertEqual(1, await self.tick())
        self.assertEqual([call.args[0] for call in self.site.matched_heads.call_args_list],
                         ['conflicting', 'eligible'])
        self.select.assert_awaited_once_with('UIF')
        self.site.reconcile.assert_awaited_once()

    async def test_only_held_subjects_do_not_read_native_source(self):
        self.site.candidates.return_value = ('malformed', 'stale')
        self.site.matched_heads.side_effect = (KeyError('bad_approval'), Hold('stale_head'))
        self.assertEqual(0, await self.tick())
        self.select.assert_not_awaited()
        self.site.reconcile.assert_not_awaited()
