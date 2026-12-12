"""Offline first-source startup and permanent refill boundary."""
import importlib.util
import os
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.effect_authority import SourcePin
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare.ordinary_admission_evidence import CurrentOrdinarySource
from uif.stokowski_foo_plan_ready import Selection
import test_stokowski_foo_metadata_site as composition

spec = importlib.util.spec_from_file_location('source_owner_startup',
    Path(__file__).resolve().parents[2] / 'tools/delivery/run_foo_normal_source_owner.py')
owner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(owner)


class FirstStandingSource(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(dir=Path(__file__).resolve().parents[2])
        self.addCleanup(self.tmp.cleanup)
        # Only synthetic fixture custody is substituted; production guards stay intact.
        real_stat, real_lstat, real_fstat = Path.stat, Path.lstat, os.fstat
        def root_info(info):
            values = list(info)
            values[4] = 0
            return os.stat_result(values)
        for target, replacement in (
            (owner, 'protected_record'),
        ):
            patcher = patch.object(target, replacement, side_effect=lambda path: decode(path.read_bytes()))
            patcher.start(); self.addCleanup(patcher.stop)
        for target, replacement in (
            ('pathlib.Path.stat', lambda path, **kw: root_info(real_stat(path, **kw))),
            ('pathlib.Path.lstat', lambda path: root_info(real_lstat(path))),
            ('os.fstat', lambda fd: root_info(real_fstat(fd))),
            ('os.getresuid', lambda: (0, 0, 0)),
            ('os.geteuid', lambda: 0),
            ('os.fchown', lambda *args: None),
        ):
            patcher = patch(target, replacement)
            patcher.start(); self.addCleanup(patcher.stop)
        self.root = Path(self.tmp.name)
        self.source_root, self.approvals, self.journal = (self.root / n for n in ('source', 'approvals', 'journal'))
        for root in (self.source_root, self.approvals, self.journal):
            root.mkdir(mode=0o700)
        self.source = SourcePin('maldous/uif', 'develop', 'a'*40, 'a'*40, 'b'*40)
        prior = replace(self.source, base='c'*40, head='c'*40)
        self.previous = dict(schema='uif.ordinary-standing-source/1', project='UIF', source=asdict(prior))
        self.pointer = self.source_root / 'UIF.json'
        self.pointer.write_bytes(wire(self.previous))
        self.pointer.chmod(0o600)
        self.selection = Selection('1'*64, 'UIF', 'synthetic', '2'*64,
                                   digest(asdict(self.source)), '3'*64, '4'*64)
        self.approval = dict(schema='uif.foo-approved-first-standing-source/1',
            installation_sha256='1'*64, release_sha256='5'*64, selection=asdict(self.selection),
            predecessor_sha256=digest(self.previous), source=asdict(self.source))
        self.path = self.approvals / 'first-standing-source.json'
        self.path.write_bytes(wire(self.approval))
        self.observe = Mock(return_value=CurrentOrdinarySource(self.source, self.source.base,
                                                              '/synthetic.bundle', '6'*64))
        self.verify = Mock()
        self.bootstrap = owner.bind_first_standing_source(config=SimpleNamespace(
            installation_sha256='1'*64, release_sha256='5'*64), source_root=self.source_root,
            approval_root=self.approvals, journal_root=self.journal,
            observe_source=self.observe, verify_configuration=self.verify)

    def test_first_transition_retries_same_original_without_release(self):
        self.assertTrue(self.bootstrap(self.selection, Mock()))
        original = self.pointer.read_bytes()
        self.assertTrue(self.bootstrap(self.selection, Mock()))
        self.assertEqual(original, self.pointer.read_bytes())
        self.assertEqual(['first-standing-source.original'], [p.name for p in self.journal.iterdir()])
        self.approval['predecessor_sha256'] = digest(owner.protected_record(self.pointer))
        self.path.write_bytes(wire(self.approval))
        with self.assertRaisesRegex(Hold, 'original'):
            self.bootstrap(self.selection, Mock())

    def test_missing_approval_and_invalid_selection_do_not_publish(self):
        self.path.unlink()
        self.assertFalse(self.bootstrap(self.selection, Mock()))
        self.path.write_bytes(wire(self.approval))
        with self.assertRaises(Hold):
            self.bootstrap(replace(self.selection, stages='f'*64), Mock())
        self.assertEqual(wire(self.previous), self.pointer.read_bytes())

    def test_prior_publication_or_ambiguous_intent_excludes_first_path(self):
        for suffix in ('published', 'publish-intent'):
            path = self.journal / ('a'*64 + '.' + suffix)
            path.write_bytes(b'synthetic')
            with self.assertRaisesRegex(Hold, 'published'):
                self.bootstrap(self.selection, Mock())
            path.unlink()
        self.pointer.write_bytes(wire(self.previous | dict(schema='uif.ordinary-standing-source/2',
            operation='7'*64, release_sha256='8'*64)))
        with self.assertRaisesRegex(Hold, 'published'):
            self.bootstrap(self.selection, Mock())

    def test_stale_checkout_predecessor_and_changed_guard_preserve_pointer(self):
        self.observe.return_value = None
        with self.assertRaisesRegex(Hold, 'current'):
            self.bootstrap(self.selection, Mock())
        self.assertEqual(wire(self.previous), self.pointer.read_bytes())
        self.observe.return_value = CurrentOrdinarySource(self.source, self.source.base, '/bundle', '6'*64)
        with self.assertRaisesRegex(Hold, 'changed'):
            self.bootstrap(self.selection, Mock(side_effect=Hold('changed')))
        self.approval['predecessor_sha256'] = 'f'*64
        self.path.write_bytes(wire(self.approval))
        with self.assertRaisesRegex(Hold, 'predecessor'):
            self.bootstrap(self.selection, Mock())
        self.assertEqual(wire(self.previous), self.pointer.read_bytes())


class StartupComposition(composition.SourceMetadataComposition):
    async def test_bootstrap_uses_adopted_selection_without_release_or_notice(self):
        bootstrap = Mock(return_value=True)
        self.site.bootstrap = bootstrap
        self.assertEqual(1, await self.site.prelaunch())
        bootstrap.assert_called_once()
        selection, guard = bootstrap.call_args.args
        guard()
        self.assertEqual(self.fixture.hint.issue_id, selection.issue)
        self.observe_release.assert_not_awaited()
        self.site.outbox.publish.assert_not_called()

    async def test_unapproved_stage_never_bootstraps(self):
        self.site.bootstrap = Mock()
        del self.files[self.stage_root / ('approved-'+self.subject+'.json')]
        self.assertEqual(0, await self.site.prelaunch())
        self.site.bootstrap.assert_not_called()

    async def test_one_malformed_pair_cannot_block_an_independent_approval(self):
        bad = 'approved-' + '0'*64 + '.json'
        for root in (self.plan_root, self.stage_root):
            self.files[root / bad] = wire({'bad': 'record'})
        self.site.bootstrap = Mock(return_value=True)
        with patch('os.listdir', return_value=[bad, 'approved-'+self.subject+'.json']):
            self.assertEqual(1, await self.site.prelaunch())
        self.site.bootstrap.assert_called_once()
        self.assertEqual(wire({'bad': 'record'}), self.files[self.stage_root / bad])

    async def test_bootstrap_rechecks_exact_heads_and_paired_originals(self):
        self.assertEqual(1, await self.site.prelaunch())
        self.site.bootstrap = Mock(return_value=True)
        original = dict(self.files)
        for path in (self.config.plan_heads / (self.fixture.hint.issue_id+'.json'),
                     self.config.stage_policies / ('head-'+self.fixture.hint.issue_id+'.json'),
                     self.stage_root / ('approved-'+self.subject+'.json'),
                     self.plan_root / ('approved-'+self.subject+'.json')):
            with self.subTest(path=path):
                self.files.update(original)
                self.files[path] = wire(self.read(path) | {'extra': 'invalid'})
                held = dict(self.files)
                self.assertEqual(0, await self.site.prelaunch())
                self.assertEqual(held, self.files)
                self.site.bootstrap.assert_not_called()

    async def test_rotation_needs_a_separate_original_even_with_paired_approvals(self):
        guard = Mock()
        original = dict(self.files)
        with patch('uif.stokowski_foo_metadata_site.protected_record', side_effect=self.read):
            self.assertFalse(await self.site.retire_expired(
                self.fixture.hint, guard=guard, observe_retained_source=self.fixture.source))
        guard.assert_not_called()
        self.assertEqual(original, self.files)

    async def test_cancelled_rotation_keeps_owner_lock_until_worker_returns(self):
        import asyncio
        started, finish = asyncio.Event(), asyncio.Event()

        async def delayed_worker(*args, **kwargs):
            started.set()
            await finish.wait()
            return True

        with patch('asyncio.to_thread', delayed_worker):
            task = asyncio.create_task(self.site.retire_expired(self.fixture.hint,
                guard=Mock(), observe_retained_source=self.fixture.source))
            await asyncio.wait_for(started.wait(), 1)
            try:
                for _ in range(2):
                    task.cancel()
                    await asyncio.sleep(0)
                    self.assertTrue(self.site.lock.locked())
            finally:
                finish.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertFalse(self.site.lock.locked())
