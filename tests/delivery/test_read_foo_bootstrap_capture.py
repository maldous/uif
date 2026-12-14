"""Offline cold-start custody and loss-of-predecessor tests."""
from dataclasses import asdict, replace
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_held_cutover import HeldReservation
from uif.stokowski_foo_isolated_hold import Unavailable
from tests.delivery.test_render_foo_successor_control import successor_control_inputs
from tools.delivery import read_foo_bootstrap_capture as M


class CaptureTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.workspace = root/'UIF-2'
        self.workspace.mkdir(mode=0o700)
        (self.workspace/'.stokowski').mkdir(mode=0o700)
        self.file = self.workspace/'.stokowski/settlement.json'
        self.file.write_bytes(b'original')
        self.file.chmod(0o600)
        info = self.workspace.stat()
        rows = (HeldReservation('1'*64,'2'*64,'3'*64,'4'*64),
                HeldReservation('5'*64,'6'*64,'3'*64,'7'*64))
        fixture = successor_control_inputs()
        projects = fixture['projects']
        intent = replace(fixture['intent'],custody_sha256=digest(dict(
            projects=projects,reservations=[asdict(r) for r in rows])))
        self.scope = (intent.operation_sha256,intent.predecessor_invocation)
        self.failed = dict(issue_id='00000000-0000-0000-0000-000000000001',issue_identifier='UIF-1',
            state_name='investigate',status='failed',session_id=None,claim_sha256='2'*64,
            fence_sha256='1'*64,owner_sha256='a'*64,workspace_sha256='b'*64,original_sha256='c'*64)
        uid = '00000000-0000-0000-0000-000000000002'
        self.capture = dict(authority=[[r.fence_sha256,r.claim_sha256] for r in rows],
            journals_sha256=digest(['raw']),marks={'1'*64:'a'*64,'5'*64:'b'*64},failed=self.failed,
            settling=[[uid,'UIF-2','investigate',None,'session',sha256(b'original').hexdigest(),
                digest(dict(path=str(self.workspace),device=info.st_dev,inode=info.st_ino)),'5'*64]])
        self.inputs = dict(intent=intent,projects=projects,reservations=rows,workspace_root=root,
                           native_uid=os.getuid() or 1000,capture_sha256=digest(self.capture))
        self.running = Mock(return_value=[self.failed,dict(issue_id=uid,state_name='investigate',
                                                           session_id='session',status='settling')])
        self.exclusion = Mock(return_value=True)
        self.measure = Mock(return_value=rows)
        self.journal = Mock(return_value=['raw'])

    def render(self):
        return M.render_bootstrap_capture(capture=self.capture, read_running=self.running,
            read_reservations=self.measure,read_direct_journal=self.journal,verify_scope=self.exclusion,**self.inputs)

    def bind(self,**changes):
        raw = self.render()
        self.enterContext(patch.object(M,'_read',return_value=raw))
        return M.bind_bootstrap_capture(path=Path('/private/retained.json'),sha256=sha256(raw).hexdigest(),
            verify_installer_exclusion=self.exclusion,**(self.inputs|changes))

    def test_both_directions_survive_dashboard_loss_without_reconstructing_unknowns(self):
        cold = self.bind()
        self.assertEqual(self.measure.call_count,2)
        self.assertEqual(self.running.call_count,2)
        self.running.side_effect = AssertionError('retired')
        for direction in ('forward','rollback'):
            hold = cold.read_surviving_original(*self.scope,direction)
            self.assertEqual(hold.direction,direction)
            self.assertEqual(hold.reservation.attempt,Unavailable('attempt'))
            self.assertEqual(hold.reservation.error,Unavailable('error'))
            self.assertEqual(cold.read_custody(self.failed['issue_id'])['replay_fence_sha256'],'4'*64)
            rows,links = cold.read_settlements(*self.scope)
            self.assertEqual(rows[0]['session_id'],'session')
            self.assertEqual(links[0]['replay_fence_sha256'],'7'*64)

    def test_second_live_read_must_match_all_originals(self):
        self.running.side_effect = [self.running.return_value,[self.failed]]
        with self.assertRaisesRegex(Hold,'capture_live'):
            self.render()
        self.running.side_effect = None
        self.measure.side_effect = [self.measure.return_value,()]
        with self.assertRaisesRegex(Hold,'live_scope'):
            self.render()

    def test_refuses_changed_owner_scope_and_lost_lock(self):
        cold = self.bind()
        with self.assertRaisesRegex(Hold,'exclusion'):
            cold.read_surviving_original(self.scope[0],'b'*32,'rollback')
        with self.assertRaisesRegex(Hold,'issue'):
            cold.read_custody('different')
        self.exclusion.side_effect = [True,False]
        with self.assertRaisesRegex(Hold,'exclusion'):
            cold.read_settlements(*self.scope)

    def test_refuses_rebinding_and_reclassified_or_reassigned_originals(self):
        cold = self.bind(native_uid=self.inputs['native_uid']+1)
        with self.assertRaisesRegex(Hold,'binding'):
            cold.read_settlements(*self.scope)
        self.failed['claim_sha256'] = '9'*64
        self.inputs['capture_sha256'] = digest(self.capture)
        with self.assertRaisesRegex(Hold,'claim'):
            self.render()

    def test_settlement_file_and_workspace_are_live_custody(self):
        cold = self.bind()
        self.file.write_bytes(b'changed')
        with self.assertRaisesRegex(Hold,'settlement_file'):
            cold.read_settlements(*self.scope)
        self.workspace.rename(self.workspace.with_name('previous'))
        self.workspace.mkdir(mode=0o700)
        with self.assertRaisesRegex(Hold,'workspace'):
            cold.read_settlements(*self.scope)

    def test_raw_journal_drift_refuses_even_if_the_owner_read_is_stable(self):
        self.journal.side_effect = [['raw'],['changed']]
        with self.assertRaisesRegex(Hold,'direct_journal'):
            self.render()
