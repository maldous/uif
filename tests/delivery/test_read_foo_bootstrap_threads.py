"""Offline census tests. There are no diagnostic calls to a running service."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from tests.delivery.test_render_foo_successor_control import successor_control_inputs
from tools.delivery import read_foo_bootstrap_threads as M


class NativeCensusTests(TestCase):
    def setUp(self):
        self.intent = successor_control_inputs()['intent']
        self.identity = ControlProcessIdentity(101,self.intent.predecessor_invocation)
        self.guard = Mock(return_value=True)
        self.owner = Mock(return_value=self.identity)
        self.enterContext(patch.object(M,'bind_control_systemd_identity',return_value=self.owner))
        self.tasks = self.enterContext(patch.object(M,'_tasks',return_value=(101,103,105)))
        self.sources = self.enterContext(patch.object(M,'_source',return_value='1'*64))
        def stack(tid,names):
            return dict(pid=101,os_thread_id=tid,frames=[dict(name=name,line=89,
                filename='/installed/concurrent/futures/thread.py') for name in names])
        self.rows = [stack(101,['poll']),stack(103,['_worker','Thread.run','Thread._bootstrap_inner',
                                                      'Thread._bootstrap']),stack(105,['accept'])]
        self.reader = Mock(return_value=self.rows)
        self.read = self.bind()

    def bind(self):
        profile = sorted((r['os_thread_id'] == 101,[(f['filename'],f['name'],f['line'],'1'*64)
                                                   for f in r['frames']]) for r in self.rows)
        return M.bind_bootstrap_threads(intent=self.intent,native_unit='native.service',
            native_identity=self.identity,control_group='/system.slice/native.service',
            idle_profile_sha256=digest(profile),read_stacks=self.reader,verify_scope=self.guard)

    def test_exact_idle_census_is_local_and_does_not_export_frames(self):
        self.reader.side_effect = [self.rows,list(reversed(self.rows))]
        result = self.read()
        self.assertEqual((result['threads'],result['idle_executor_threads'],result['samples']),(3,1,2))
        self.assertNotIn('frames',str(result))
        self.assertNotIn('active_writes',result)

    def test_detached_linear_executor_refuses_even_with_repinned_stack(self):
        frames = self.rows[1]['frames']
        frames.insert(0,dict(frames[0],name='NativeComposition.linear'))
        with self.assertRaisesRegex(Hold,'executor_busy'):
            self.bind()()

    def test_truncated_or_duplicate_members_refuse(self):
        for rows in (self.rows[:2],self.rows[:2]+self.rows[:1]):
            self.reader.return_value = rows
            with self.assertRaisesRegex(Hold,'incomplete'):
                self.read()

    def test_changed_stack_mapping_and_process_refuse(self):
        other = deepcopy(self.rows)
        other[1]['os_thread_id'],other[2]['os_thread_id'] = 105,103
        self.reader.side_effect = [self.rows,other]
        with self.assertRaisesRegex(Hold,'changed'):
            self.read()
        self.reader.side_effect = None
        self.owner.side_effect = [self.identity,ControlProcessIdentity(102,'f'*32)]
        with self.assertRaisesRegex(Hold,'scope'):
            self.read()

    def test_exclusion_and_source_drift_or_extra_task_refuse(self):
        self.guard.side_effect = [True,True,False]
        with self.assertRaisesRegex(Hold,'scope'):
            self.read()
        self.guard.side_effect = None
        self.sources.return_value = '2'*64
        with self.assertRaisesRegex(Hold,'not_idle'):
            self.read()
        self.sources.return_value = '1'*64
        self.tasks.side_effect = [(101,103,105),(101,103,105,107)]
        with self.assertRaisesRegex(Hold,'changed'):
            self.read()

    def test_read_failure_and_unexpected_frame_locals_refuse(self):
        self.reader.side_effect = ValueError()
        with self.assertRaisesRegex(Hold,'unavailable'):
            self.read()
        self.reader.side_effect = None
        self.rows[0]['frames'][0]['locals'] = ['unexpected']
        with self.assertRaisesRegex(Hold,'frame'):
            self.read()
