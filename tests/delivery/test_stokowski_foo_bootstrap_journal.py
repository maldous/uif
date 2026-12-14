"""Offline installer-local witness tests; no service commands or root access."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif import stokowski_foo_bootstrap_journal as bootstrap
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class BootstrapJournalTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.root/'installer-local-enrollment.json'
        self.authority = tuple((f'{i:064x}',f'{i+100:064x}') for i in range(1,18))
        self.inventory = ('e'*64,tuple((fence,digest({'marker':fence})) for fence,_ in self.authority))
        self.profile = dict(schema='uif.foo-bootstrap-installer-journal/1',role='installer-local',
            installation_sha256='a'*64,operation_sha256='b'*64,
            owner=dict(unit='enrolled-installer.service',uid=0,reader_sha256=bootstrap._reader_sha256(),
                       installation_sha256='a'*64),
            authority=[dict(fence_sha256=f,claim_sha256=c) for f,c in self.authority],
            inventory=dict(journal_sha256=self.inventory[0],workspace_markers=[
                dict(fence_sha256=f,inventory_sha256=m) for f,m in self.inventory[1]]))
        self.process = ControlProcessIdentity(os.getpid(),'1'*32)
        self.excluded = True
        self.scan = Mock(side_effect=lambda:self.inventory)
        self.process_reader = Mock(side_effect=lambda:self.process)
        self.enterContext(patch.object(bootstrap,'protected_record',
                                     side_effect=lambda p:json.loads(p.read_bytes())))
        self.enterContext(patch.object(bootstrap.os,'getresuid',return_value=(0,0,0)))
        self.systemd = self.enterContext(patch.object(bootstrap,'bind_control_systemd_identity',
                                                    return_value=self.process_reader))

    def bind(self,**overrides):
        self.path.write_text(json.dumps(self.profile))
        args = dict(enrollment_path=self.path,enrollment_sha256=digest(self.profile),
            installation_sha256='a'*64,operation_sha256='b'*64,
            read_authority=lambda:self.authority,read_direct_inventory=self.scan,
            verify_installer_exclusion=lambda:self.excluded)
        return bootstrap.bind_bootstrap_journal_owner(**(args|overrides))

    def test_exact_complete_roster_one_scan_and_enduring_owner_identity(self):
        observe = self.bind()
        first = observe()
        self.assertEqual(first.role,'installer-local')
        self.assertEqual(first.owner_sha256,digest(self.profile['owner']))
        self.assertEqual(first.enrollment_sha256,digest(self.profile))
        self.assertEqual(tuple(row.fence_sha256 for row in first.rows),tuple(f for f,_ in self.authority))
        self.assertEqual(len(first.rows),17)
        self.scan.assert_called_once_with()
        self.systemd.assert_called_once_with('enrolled-installer.service')
        self.process = ControlProcessIdentity(os.getpid(),'2'*32)
        second = observe()
        self.assertEqual(second,first)
        self.assertEqual(self.scan.call_count,2)

    def test_pure_digest_formula_pins_full_claim_history_and_marker(self):
        args = dict(installation_sha256='a'*64,operation_sha256='b'*64,enrollment_sha256='c'*64,
            journal_sha256='d'*64,fence_sha256='e'*64,claim_sha256='f'*64,
            workspace_marker_inventory_sha256='1'*64)
        row = bootstrap.bootstrap_journal_row(**args)
        shared = dict(installation_sha256='a'*64,operation_sha256='b'*64,fence_sha256='e'*64,
                      workspace_marker_inventory_sha256='1'*64)
        self.assertEqual(row.journals_sha256,digest(dict(schema='uif.foo-installer-local-journal/1',
            **shared,enrollment_sha256='c'*64,journal_inventory_sha256='d'*64)))
        self.assertEqual(row.replay_fence_sha256,digest(dict(schema='uif.foo-installer-local-replay/1',
            **shared,claim_sha256='f'*64)))
        changed = bootstrap.bootstrap_journal_row(**(args|{'claim_sha256':'2'*64}))
        self.assertNotEqual(row.replay_fence_sha256,changed.replay_fence_sha256)
        self.assertEqual(row.journals_sha256,changed.journals_sha256)
        changed = bootstrap.bootstrap_journal_row(**(args|{'workspace_marker_inventory_sha256':'3'*64}))
        self.assertNotEqual(row.replay_fence_sha256,changed.replay_fence_sha256)
        self.assertNotEqual(row.journals_sha256,changed.journals_sha256)

    def test_authority_change_before_or_during_scan_refuses(self):
        observe = self.bind()
        self.authority = self.authority[:-1]
        with self.assertRaisesRegex(Hold,'authority'):
            observe()
        self.scan.assert_not_called()
        self.authority = tuple((r['fence_sha256'],r['claim_sha256']) for r in self.profile['authority'])
        observe = self.bind(read_authority=Mock(side_effect=[self.authority,self.authority[:-1]]))
        with self.assertRaisesRegex(Hold,'changed'):
            observe()

    def test_inventory_addition_marker_change_and_missing_marker_refuse(self):
        observe = self.bind()
        original = self.inventory
        for measured in (('0'*64,original[1]),(original[0],original[1][:-1]),
                         (original[0],((original[1][0][0],'0'*64),*original[1][1:]))):
            with self.subTest(measured=measured[0]):
                self.inventory = measured
                with self.assertRaisesRegex(Hold,'inventory'):
                    observe()

    def test_nonroot_foreign_process_or_midscan_invocation_change_refuses(self):
        observe = self.bind()
        with patch.object(bootstrap.os,'getresuid',return_value=(1000,1000,1000)):
            with self.assertRaisesRegex(Hold,'exclusion'):
                observe()
        self.process = ControlProcessIdentity(os.getpid()+1,'1'*32)
        with self.assertRaisesRegex(Hold,'process'):
            observe()
        self.process_reader.side_effect = [ControlProcessIdentity(os.getpid(),'1'*32),
                                           ControlProcessIdentity(os.getpid(),'2'*32)]
        with self.assertRaisesRegex(Hold,'changed'):
            observe()

    def test_exclusion_enrollment_or_reader_code_drift_refuses(self):
        observe = self.bind()
        self.excluded = False
        with self.assertRaisesRegex(Hold,'exclusion'):
            observe()
        self.excluded = True
        row = dict(self.profile,operation_sha256='0'*64)
        self.path.write_text(json.dumps(row))
        with self.assertRaisesRegex(Hold,'exclusion'):
            observe()
        self.path.write_text(json.dumps(self.profile))
        with patch.object(bootstrap,'_reader_sha256',return_value='0'*64):
            with self.assertRaisesRegex(Hold,'exclusion'):
                observe()

    def test_generic_enrolled_count_and_ordering(self):
        self.authority = self.authority[:2]
        self.inventory = (self.inventory[0],self.inventory[1][:2])
        self.profile['authority'] = self.profile['authority'][:2]
        self.profile['inventory']['workspace_markers'] = self.profile['inventory']['workspace_markers'][:2]
        self.assertEqual(len(self.bind()().rows),2)
        self.profile['authority'].reverse()
        with self.assertRaisesRegex(Hold,'authority'):
            self.bind()
