"""Exercise direct observation independently of any service action."""
from dataclasses import asdict,replace
from unittest import TestCase
from unittest.mock import Mock

from uif.handoff_store import digest,Hold
from tools.delivery import read_foo_bootstrap_pre_stop as M
from tests.delivery import test_bind_foo_paired_startup as paired


class DirectStopTests(TestCase):
    def setUp(self):
        f = paired.PairedStartupFactoryTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        native = M.ControlProcessIdentity(1,'a'*32)
        holder = M.ControlProcessIdentity(2,'b'*32)
        identity = dict(installation_sha256=f.intent.installation_sha256,operation_sha256=f.intent.operation_sha256)
        self.threads = dict(schema='uif.foo-bootstrap-native-threads/1',**identity,native=asdict(native),
            threads=4,idle_executor_threads=2,samples=2,thread_stacks_sha256='1'*64,idle_profile_sha256='2'*64)
        self.receivers = dict(schema='uif.foo-bootstrap-receiver-coverage/1',holder=asdict(holder),
            channels={role:'a'*64 for role in M.ROLES},roots={str(i):i for i in range(8)},local_only=True)
        self.reports = dict(schema='uif.foo-bootstrap-suppressed-reports/1',local_only=True,
            capture_sha256=digest(f.rows),rows=[dict(r,report_disposition='suppressed') for r in f.originals])
        self.author = M.FooBootstrapAuthorObservation(**identity,service_config_sha256='1'*64,
            author_unit='writer.service',author_identity=M.ControlProcessIdentity(6,'f'*32),
            socket_path='/run/sock',binary_path='/bin/author',binary_sha256='3'*64,peer_uid=1000,
            peer_gid=1000,websocket_uri='ws://localhost/rpc',websocket_status=101,loaded_threads=(),
            samples=2,observed_at=30)
        self.support = M.BootstrapSupportObservation(**identity,workers_originals=0,linear_originals=0,
            supporting_pins=('4'*64,'5'*64,'6'*64))
        self.feed = M.ServiceState('feed.service','f'*32,'failed','failed',0,'',(),'',())
        self.participants = {k:M.ControlProcessIdentity(i+10,str(i)*32)
                for i,k in enumerate(('control','source','candidate','standby','publisher'))}
        self.participants['native'] = native
        retry = dict(issue_id='3',issue_identifier='UIF-3',attempt=2,error='paused')
        self.state = dict(projects=[dict(name=p,paused=True,counts=dict(queued=0,tracked_tasks=0)) for p in f.projects],
            pool=dict(global_running=1,projects=[dict(name=p,paused=True,running=int(p=='UIF')) for p in f.projects]),
            running=[dict(r,project_name='UIF') for r in [asdict(f.failed),*f.rows]],
            retrying=[dict(retry,project_name='UIF')],gates=[],queued=[])
        self.effects = 0
        self.now = 30
        self.scope = Mock(return_value=True)
        self.rollback = Mock()
        self.read = M.bind_bootstrap_pre_stop(intent=f.intent,projects=f.projects,
            capture_sha256='d'*64,native_identity=native,holder_identity=holder,feed_unit='feed.service',
            feed_invocation='f'*32,read_feed=lambda:self.feed,read_threads=lambda:self.threads,
            read_support=lambda:self.support,read_authority_effects=lambda:self.effects,read_receivers=lambda:self.receivers,
            read_reports=lambda:self.reports,read_author=lambda:self.author,read_native=lambda:self.state,
            read_participants=lambda:self.participants,read_original=f.original_reader,
            read_settlements=f.settlement_reader,retries=(retry,),read_reservations=f.reservation_reader,
            verify_exclusion=self.scope,read_rollback=self.rollback,clock=lambda:self.now)

    def test_hold_and_unknown_epoch_survive_repeated_samples(self):
        a = self.read('forward')
        self.now += 1
        self.author = replace(self.author,observed_at=self.now)
        self.assertEqual(self.read('forward'),replace(a,observed_at=self.now))
        self.assertIsNone(a.accounting_epoch)
        self.assertIsNone(a.accounting_baseline)
        self.assertEqual(a.accounting_gap_sha256,digest(asdict(self.feed)))
        self.assertEqual(a.active_workers,0)
        self.assertEqual(a.active_writes,0)
        self.assertIs(self.read('rollback'),self.rollback.return_value)

    def test_occupied_slot_cannot_be_removed_and_workers_cannot_run(self):
        self.state['pool']['global_running'] = 0
        with self.assertRaisesRegex(Hold,'active'):
            self.read('forward')
        self.state['pool']['global_running'] = 1
        self.state['projects'][0]['counts']['tracked_tasks'] = 1
        with self.assertRaisesRegex(Hold,'active'):
            self.read('forward')

    def test_stale_or_mismatched_readers_never_project_a_zero(self):
        self.now += 7
        with self.assertRaisesRegex(Hold,'author'):
            self.read('forward')
        self.now -= 7
        self.scope.side_effect = [True,False]
        with self.assertRaisesRegex(Hold,'scope'):
            self.read('forward')
        self.scope.side_effect = None
        self.threads['native']['pid'] = 7
        with self.assertRaisesRegex(Hold,'threads'):
            self.read('forward')
        self.threads['native']['pid'] = 1
        self.receivers['holder']['pid'] = 8
        with self.assertRaisesRegex(Hold,'receivers'):
            self.read('forward')

    def test_all_roles_and_reports_are_mandatory(self):
        self.reports['rows'].clear()
        with self.assertRaisesRegex(Hold,'reports'):
            self.read('forward')
        self.participants.pop('source')
        with self.assertRaisesRegex(Hold,'participants'):
            self.read('forward')

    def test_unresolved_authority_effects_refuse_even_with_idle_native(self):
        self.effects = 1
        with self.assertRaisesRegex(Hold,'authority'):
            self.read('forward')
