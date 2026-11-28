from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parents[2] / 'tools/delivery'))
import install_commissioned_normal_upgrade as install
import test_install_commissioned_normal_selection as selection_fixture
from render_detached_normal_stage import render_detached_normal_stage

u, g, s = install.transaction, install.guard, install.staging


class NormalUpgrade(unittest.TestCase):
    def setUp(self):
        f = self.fixture = selection_fixture.FixedNormalSelection('test_real_no_replace_pair_and_durable_same_original')
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.run_original()
        self.old_original = install.first.transaction.encode_selection_original(f.original)
        self.old_archive, self.old_selector, self.old_dropin = f.archive, f.bytes, f.unit
        self.old_stage = str(f.leaf)
        self.leaf = f.leaf.with_name('uif1313-normal-new')
        self.enterContext(patch.object(install.first.normal, 'check_normal_stage',
            side_effect=lambda value: value if value in (self.old_stage, str(self.leaf)) else g.require(False, 'stage')))
        self.enterContext(patch.object(install.effective, 'check_normal_stage', install.first.normal.check_normal_stage))
        values = {name: (b'new-' + name.encode(), 0o555 if name == g.INTERPRETER else 0o444)
                  for name in s.REQUIRED}
        self.archive, projection = render_detached_normal_stage(values)
        stage = s.NormalRuntimeStageApproval('c'*64, self.leaf.name, projection['archive_sha256'],
            projection['members_sha256'], g.digest(self.old_dropin), g.digest(self.old_selector))
        self.selector = install.first.normal.render_normal_selection(str(self.leaf), source_head='3'*40,
            source_tree='4'*40, release_sha256=stage.members_sha256, **{k:g.digest(values[n][0]) for k,n in (
                ('launcher_sha256','launch.py'),('interpreter_sha256',g.INTERPRETER),
                ('authority_config_sha256',g.IDLE_CONFIG))})
        self.dropin = install.first.normal.render_normal_dropin(str(self.leaf))
        old = install.effective.NormalEffectiveOriginal(self.old_stage, g.digest(self.old_dropin),
                                                       g.digest(self.old_dropin), 15, 2, (), ())
        new = replace(old, stage=str(self.leaf), expected_dropin_sha256=g.digest(self.dropin),
                      observed_disk_dropin_sha256=g.digest(self.dropin))
        self.original = u.UpgradeOriginal('d'*64, g.digest(self.old_original), g.digest(self.old_selector),
            g.digest(self.old_dropin), stage, g.digest(self.selector), g.digest(self.dropin), old, new)
        self.manager_stage, self.history, self.restarts = self.old_stage, 15, 2
        self.conditions, self.asserts, self.pid, self.job = [], [], 0, [0, '/']
        self.enterContext(patch.object(install.effective, '_get', side_effect=self.manager_property))
        self.before_legacy = {p:p.read_bytes() for p in f.receipts.iterdir()}

    def manager_property(self, interface, name, signature):
        self.assertTrue(self.fixture.lock_held)
        exe = self.manager_stage + '/venv/bin/python3.12'
        argv = [exe, '-I', '-S', '-B', self.manager_stage + '/launch.py']
        expected = install.first.normal.render_normal_dropin(self.manager_stage)
        return {'Id':install.first.normal.UNIT, 'NeedDaemonReload':self.fixture.dropin.read_bytes() != expected,
            'ActiveState':'inactive', 'SubState':'dead', 'MainPID':self.pid, 'ControlPID':0,
            'Job':self.job, 'NRestarts':self.restarts, 'ExecMainStartTimestampMonotonic':self.history,
            'Conditions':self.conditions, 'Asserts':self.asserts,
            'ExecStart':[[exe, argv, False, 0, 0, 0, 0, 0, 0, 0]]}[name]

    def run_upgrade(self):
        return install._stage_and_select_from_trusted_owner(lambda: (self.original, self.archive,
            self.selector, self.dropin, self.old_original, self.old_archive, self.old_selector, self.old_dropin))

    def test_upgrade_reload_observation_same_original_no_rewrites(self):
        result = self.run_upgrade()
        self.assertEqual(result['manager_status'], 'disk_matches_manager_reload_needed')
        leaves = [self.fixture.selector, self.fixture.dropin, *self.fixture.receipts.iterdir()]
        before = [p.stat().st_ino for p in leaves]
        self.assertEqual(self.run_upgrade(), result)
        self.assertEqual(before, [p.stat().st_ino for p in leaves])
        self.manager_stage = str(self.leaf)  # Simulated independent owner reload, no runtime mutation.
        observed = self.run_upgrade()
        self.assertEqual(observed['manager_status'], 'effective_normal_stopped_same_original_observation')
        self.assertFalse(observed['installation_accepted'])
        self.assertEqual(before, [p.stat().st_ino for p in leaves])
        self.assertTrue(all(p.read_bytes() == raw for p,raw in self.before_legacy.items()))

    def test_canonical_original_and_predecessor_conflict(self):
        raw = u.encode_upgrade_original(self.original)
        self.assertEqual(u.decode_upgrade_original(raw, g.digest(raw)), self.original)
        self.old_original += b'\n'
        with self.assertRaises(g.Held): self.run_upgrade()
        self.assertEqual(self.fixture.selector.read_bytes(), self.old_selector)
        self.assertFalse(self.leaf.exists())

    def test_prior_manager_unknown_running_pending_history_or_predicate_refuses(self):
        for attribute, value in (('history',16),('restarts',3),('pid',1),('job',[1,'/job']),
                                  ('conditions',[['Different',False,False,'x',0]]),
                                  ('asserts',[['Different',False,False,'x',0]])):
            with self.subTest(attribute=attribute):
                old = getattr(self, attribute)
                setattr(self, attribute, value)
                with self.assertRaises(g.Held): self.run_upgrade()
                setattr(self, attribute, old)
                self.assertEqual(self.fixture.selector.read_bytes(), self.old_selector)
                self.assertFalse(self.leaf.exists())
        with patch.object(install.effective, '_get', side_effect=OSError('unavailable')):
            with self.assertRaises(g.Held): self.run_upgrade()

    def test_intermediate_rechecks_history_and_recovers_same_original(self):
        with patch.object(install._FixedUpgradeOwner, 'publish_normal_dropin', side_effect=OSError('stop')):
            with self.assertRaises(OSError): self.run_upgrade()
        self.assertEqual(self.fixture.selector.read_bytes(), self.selector)
        self.assertEqual(self.fixture.dropin.read_bytes(), self.old_dropin)
        self.history += 1
        with self.assertRaises(g.Held): self.run_upgrade()
        self.assertEqual(self.fixture.dropin.read_bytes(), self.old_dropin)
        self.history -= 1
        self.assertEqual(self.run_upgrade()['status'], 'normal_pair_committed_on_disk')

    def test_every_durable_boundary_recovers_without_duplicate_replacement(self):
        # Each subcase has an independent real filesystem and old receipt chain.
        for method in ('persist_intent_once', 'sync_intent_parent', 'publish_selector',
                       'sync_selector_parent', 'publish_normal_dropin', 'sync_target_parents',
                       'persist_disk_receipt_once', 'sync_disk_receipt_parent'):
            with self.subTest(method=method):
                case = NormalUpgrade('test_upgrade_reload_observation_same_original_no_rewrites')
                try:
                    case.setUp()
                    real = getattr(install._FixedUpgradeOwner, method)
                    fired = []
                    def lose_ack(owner, *args):
                        result = real(owner, *args)
                        if not fired:
                            fired.append(True)
                            raise OSError('lost ack')
                        return result
                    with patch.object(install._FixedUpgradeOwner, method, new=lose_ack):
                        with self.assertRaises(OSError): case.run_upgrade()
                    self.assertEqual(case.run_upgrade()['status'], 'normal_pair_committed_on_disk')
                    self.assertTrue(all(p.read_bytes() == raw for p,raw in case.before_legacy.items()))
                finally:
                    case.doCleanups()

    def test_foreign_reverse_missing_intent_or_changed_original_refused(self):
        self.fixture.dropin.chmod(0o644)
        self.fixture.dropin.write_bytes(self.dropin)
        self.fixture.dropin.chmod(0o444)
        with self.assertRaises(g.Held): self.run_upgrade()
        self.fixture.dropin.chmod(0o644)
        self.fixture.dropin.write_bytes(self.old_dropin)
        self.fixture.dropin.chmod(0o444)
        self.fixture.selector.chmod(0o644)
        self.fixture.selector.write_bytes(self.selector)
        self.fixture.selector.chmod(0o444)
        with self.assertRaises(g.Held): self.run_upgrade()
        self.fixture.selector.chmod(0o644)
        self.fixture.selector.write_bytes(self.old_selector)
        self.fixture.selector.chmod(0o444)
        self.run_upgrade()
        self.original = replace(self.original, operation_id='e'*64)
        with self.assertRaises(g.Held): self.run_upgrade()

    def test_missing_receipt_or_modified_prior_closure_is_not_authority(self):
        receipt = next(p for p in self.before_legacy if 'committed' in p.name)
        raw = receipt.read_bytes()
        receipt.unlink()
        with self.assertRaises(g.Held): self.run_upgrade()
        receipt.write_bytes(raw)
        receipt.chmod(0o400)
        (self.fixture.leaf/'launch.py').chmod(0o644)
        with self.assertRaises(g.Held): self.run_upgrade()
        self.assertFalse(self.leaf.exists())

    def test_reuses_exact_guarded_anchor_stage_without_restage(self):
        self.original = replace(self.original, staged=replace(self.original.staged,
            prior_dropin_sha256=self.fixture.staged.prior_dropin_sha256,
            prior_selection_sha256=self.fixture.staged.prior_selection_sha256))
        with self.assertRaisesRegex(g.Held, 'must already exist'):
            self.run_upgrade()
        self.assertFalse(self.leaf.exists())
        # Existing accepted stage-only materializer uses its own guarded pins.
        s.stage_normal_runtime(self.original.staged, self.archive)
        before = {p:p.stat().st_ino for p in self.leaf.rglob('*')}
        with patch.object(install, '_rename_noreplace', side_effect=AssertionError('no restage')):
            self.assertEqual(self.run_upgrade()['status'], 'normal_pair_committed_on_disk')
        self.assertEqual(before, {p:p.stat().st_ino for p in self.leaf.rglob('*')})
        receipt = self.leaf / s.RECEIPT
        receipt.chmod(0o644)
        receipt.write_bytes(b'other stage approval')
        receipt.chmod(0o400)
        with self.assertRaises(g.Held): self.run_upgrade()

    def test_second_normal_upgrade_uses_exact_prior_upgrade_receipts(self):
        self.run_upgrade()
        previous = self.original
        self.old_original = u.encode_upgrade_original(previous)
        self.old_archive, self.old_selector, self.old_dropin = self.archive, self.selector, self.dropin
        self.manager_stage = str(self.leaf)
        self.leaf = self.leaf.with_name('uif1313-normal-third')
        self.enterContext(patch.object(install.first.normal, 'check_normal_stage', side_effect=lambda value: value))
        self.enterContext(patch.object(install.effective, 'check_normal_stage', install.first.normal.check_normal_stage))
        stage = replace(previous.staged, operation_id='f'*64, stage_leaf=self.leaf.name,
                        prior_dropin_sha256=g.digest(self.old_dropin), prior_selection_sha256=g.digest(self.old_selector))
        keys = ('schema','mode','unit','stage','source_head','source_tree','release_sha256',
                'launcher_sha256','interpreter_sha256','authority_config_sha256')
        selected = g.record(self.old_selector, keys)
        self.selector = install.first.normal.render_normal_selection(str(self.leaf), **{k:selected[k] for k in keys[4:]})
        self.dropin = install.first.normal.render_normal_dropin(str(self.leaf))
        old = replace(previous.effective_original, before_start_monotonic=44, before_restarts=3)
        new = replace(old, stage=str(self.leaf), expected_dropin_sha256=g.digest(self.dropin),
                      observed_disk_dropin_sha256=g.digest(self.dropin))
        self.history, self.restarts = 44, 3
        self.original = u.UpgradeOriginal('9'*64, g.digest(self.old_original), g.digest(self.old_selector),
            g.digest(self.old_dropin), stage, g.digest(self.selector), g.digest(self.dropin), old, new)
        self.assertEqual(self.run_upgrade()['manager_status'], 'disk_matches_manager_reload_needed')
        self.assertEqual(self.run_upgrade()['status'], 'normal_pair_committed_on_disk')

    def test_changed_manager_between_replacements_does_not_publish_dropin(self):
        real = install._FixedUpgradeOwner.sync_selector_parent
        def race(owner):
            real(owner)
            self.history += 1
        with patch.object(install._FixedUpgradeOwner, 'sync_selector_parent', new=race):
            with self.assertRaises(g.Held): self.run_upgrade()
        self.assertEqual(self.fixture.selector.read_bytes(), self.selector)
        self.assertEqual(self.fixture.dropin.read_bytes(), self.old_dropin)

    def test_foreign_receipt_or_intent_prevents_any_selection_effect(self):
        for suffix in ('-intent.json', '-committed.json'):
            leaf = self.fixture.receipts / (self.original.operation_id + '.normal-upgrade' + suffix)
            leaf.write_bytes(b'foreign original')
            leaf.chmod(0o400)
            with self.assertRaises(g.Held): self.run_upgrade()
            self.assertEqual(self.fixture.selector.read_bytes(), self.old_selector)
            leaf.unlink()

    def test_no_transport_only_root_or_hardlink_authority(self):
        with patch.object(g, '_private_webhook_root', return_value=False):
            with self.assertRaises(g.Held): self.run_upgrade()
        self.fixture.selector.chmod(0o666)
        with self.assertRaises(g.Held): self.run_upgrade()


if __name__ == '__main__':
    unittest.main()
