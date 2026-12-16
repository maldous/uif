"""Rollback is sampled on the forward generation, including its final stop check."""
from dataclasses import asdict,replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock,patch

from uif.handoff_store import Hold,digest
from tools.delivery import read_foo_bootstrap_rollback as M
from tests.delivery import test_bind_foo_paired_startup as paired


class RollbackBridgeTests(TestCase):
    def setUp(self):
        f = paired.PairedStartupFactoryTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        owner = f.bind().forward_owners
        intent = f.intent
        self.identity = M.ControlProcessIdentity(20,'b'*32)
        self.live = Mock(return_value=self.identity)
        self.enterContext(patch.object(M,'bind_control_systemd_identity',return_value=self.live))
        self.value = M.HeldReadback(intent.installation_sha256,intent.successor_release_sha256,
            self.identity.invocation,1,f.projects,0,0,f.reservations,'c'*64,'d'*64,0,0,'a'*64,'e'*64)
        self.observe = Mock(return_value=self.value)
        self.bind = self.enterContext(patch.object(M,'bind_foo_isolated_startup_reads',
            return_value=(None,self.observe)))
        original = {'operation':self.directory.name}
        shared = dict(operation_sha256=intent.operation_sha256,direction='forward')
        manifest = digest(f.manifest)
        apply = dict(schema='uif.foo-isolation-intent/1',direction='apply',intent=asdict(intent),
            manifest_sha256=manifest,original_sha256=digest(original),writer_barrier_sha256=owner.binding.barrier.pin,
            capture_sha256='5'*64,accounting_epoch=None,accounting_baseline=None,
            accounting_gap_sha256='e'*64,direct_evidence_sha256='f'*64,
            predecessor_invocation=intent.predecessor_invocation,release_sha256=intent.predecessor_release_sha256)
        marker = dict(schema='uif.foo-isolation-switch/1',**shared,intent_sha256=digest(asdict(intent)),
            manifest_sha256=manifest,predecessor_invocation=intent.predecessor_invocation,
            stop_entry_sha256=digest(apply),stop_receipt_sha256='3'*64,release_sha256=intent.successor_release_sha256,
            binding_sha256=owner.binding.pin,checkpoint_sha256=owner.checkpoint_sha256,
            selection_sha256=owner.binding.row['selection_sha256'])
        action = dict(schema='uif.foo-isolation-native-start-action/1',**shared,entry_sha256=digest(marker),
            previous_pid=11,previous_invocation=intent.predecessor_invocation,unit=owner.binding.units[0],
            launcher_sha256='6'*64)
        receipt = dict(**shared,entry_sha256=digest(marker),invocation=self.identity.invocation,
            **{k:marker[k] for k in ('release_sha256','selection_sha256','binding_sha256','checkpoint_sha256',
                                     'stop_entry_sha256','stop_receipt_sha256')})
        self.terminal = dict(schema='uif.foo-isolation-native-started/1',action_sha256=digest(action),
            process=asdict(self.identity),receipt=receipt,argv_sha256='7'*64,launcher_sha256='6'*64)
        self.rollback = dict(apply,direction='rollback',predecessor_invocation=self.identity.invocation,
            release_sha256=intent.successor_release_sha256,accounting_epoch=self.value.accounting_epoch,
            accounting_baseline=self.value.accounting_baseline,accounting_gap_sha256=None)
        records = {'intent.json':original,'held-apply.json':apply,'held-switch-forward.json':marker,
            'native-start-forward.json':action,'native-started-forward.json':self.terminal,
            'held-rollback.json':self.rollback}
        self.lookup = self.enterContext(patch.object(M,'protected_record',side_effect=lambda path:records[path.name]))
        self.clock = [1]
        self.read,self.invocation = M.bind_read_foo_bootstrap_rollback(intent=intent,manifest_sha256=manifest,
            operation_directory=self.directory,capture_sha256=apply['capture_sha256'],projects=f.projects,
            forward_owners=owner,verify_installer_exclusion=lambda:True,clock=lambda:self.clock[0])

    def test_construction_is_lazy_and_fresh_timestamp_does_not_move_identity(self):
        self.lookup.assert_not_called()
        self.bind.assert_not_called()
        self.live.assert_not_called()
        before = self.read()
        self.assertEqual(before.capture_sha256,'5'*64)
        self.assertEqual(self.invocation(),self.identity.invocation)
        self.observe.return_value = replace(self.value,observed_at=2)
        self.clock[0] = 2
        self.assertEqual(self.read(),replace(before,observed_at=2))

    def test_strictly_read_only_final_check_on_entered_inverse(self):
        expected = self.read()
        (self.directory/'held-rollback.json').touch()
        with patch.object(paired.IsolatedStartupOwners,'_observe',return_value=self.value):
            self.assertEqual(self.read(),expected)
            self.assertEqual(self.bind.call_count, 2)
            self.rollback['accounting_epoch']='1'*64
            with self.assertRaisesRegex(Hold,'changed'):
                self.read()
            (self.directory/'native-stop-rollback.json').touch()
            with self.assertRaisesRegex(Hold,'entered'):
                self.read()

    def test_changed_generation_claim_or_terminal_refuses(self):
        self.live.return_value = M.ControlProcessIdentity(21,'f'*32)
        with self.assertRaisesRegex(Hold,'invocation'):
            self.read()
        self.live.return_value = self.identity
        self.observe.return_value = replace(self.value,reservations=())
        with self.assertRaisesRegex(Hold,'readback'):
            self.read()
        self.terminal['action_sha256']='0'*64
        with self.assertRaisesRegex(Hold,'terminal'):
            self.invocation()

    def test_cached_or_future_readback_refuses(self):
        self.clock[0] = 102
        with self.assertRaisesRegex(Hold, 'readback'):
            self.read()
        self.clock[0] = 2
        self.observe.return_value = replace(self.value, observed_at=3)
        with self.assertRaisesRegex(Hold, 'readback'):
            self.read()
