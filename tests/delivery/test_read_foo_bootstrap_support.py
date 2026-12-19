"""Exercise the read-only envelope with pinned synthetic inventories."""
from unittest import TestCase
from unittest.mock import Mock,patch

from uif.handoff_store import Hold,digest
from tools.delivery import read_foo_bootstrap_support as m


class SupportTests(TestCase):
    def setUp(self):
        self.inventory = {'markers':{'UIF-1':(('dir','.'),)}}
        self.worker = m.ControlProcessIdentity(123,'c'*32)
        self.guard = Mock(return_value=self.worker)
        self.count = Mock(return_value=0)
        self.channels = self.enterContext(patch.object(m,'_channels',return_value={'owner.service':'d'*64}))

    def bind(self):
        return m.bind_foo_bootstrap_support(installation_sha256='1'*64,operation_sha256='2'*64,
            worker_unit='owner.service',worker_socket='/run/worker.sock',worker_identity=self.worker,
            worker_original_count=self.count,cold_inventory=lambda:self.inventory,
            cold_inventory_pin=digest(self.inventory),verify_scope=self.guard)

    def test_scope_and_listener_bracket_both_samples(self):
        result = self.bind()()
        self.assertEqual((result.workers_originals,result.linear_originals),(0,0))
        self.assertEqual(self.channels.call_count,4)
        self.assertEqual(self.count.call_count,2)

    def test_changed_receiver_or_pending_work_refuse(self):
        self.count.side_effect = [0,1]
        with self.assertRaisesRegex(Hold,'changed'):
            self.bind()()
        self.count.side_effect = None
        self.guard.side_effect = [self.worker,m.ControlProcessIdentity(124,'d'*32)]
        with self.assertRaisesRegex(Hold,'process'):
            self.bind()()

    def test_drift_and_tuple_markers_refuse(self):
        read = self.bind()
        self.inventory['markers']['UIF-1'] += (('file','receipt.linear'),)
        with self.assertRaisesRegex(Hold,'inventory'):
            read()
        with self.assertRaisesRegex(Hold,'changed'):
            self.bind()()
