from dataclasses import asdict,replace
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import test_stokowski_foo_successor_journal_inventory as inventory
import test_stokowski_foo_writable_policy as writable
from uif import stokowski_foo_successor_pending as pending
from uif import stokowski_foo_successor_declarations as declarations
from uif.handoff_store import Hold, digest


class PendingTests(TestCase):
    def setUp(self):
        self.inv = i = inventory.SuccessorJournalInventoryTests()
        self.addCleanup(i.doCleanups)
        i.setUp()
        self.fx = f = writable.FooWritablePolicyTest()
        f.setUp()
        self.fresh = ()
        self.read = inventory.bind_foo_successor_journal_inventory(project='UIF',
            roots=i.roots,workspace_root=i.workspace,read_original_inventory=lambda:i.original,
            read_authenticated_roots=lambda:i.additions,verify_installer_exclusion=lambda:i.locked,
            read_pending=lambda:self.fresh)
        self.file = i.roots['plans']/'policy-1.json'
        self.file.write_bytes(b'reviewed')
        self.files = (('plans',self.file.name,sha256(b'reviewed').hexdigest()),)
        self.plan = pending.SuccessorPlan(f.hint.issue_id,f.approved.grant.attempt_id,
            digest(f.approved.grant.body()['grant']),f.hint,f.approved,digest(f.approved.proof()),
            digest(f.envelope),self.files)
        self.fresh = (pending.PendingFiles(self.plan,self.files,None),)

    def test_pending_never_counts_as_claim_then_joins_real_operation(self):
        self.assertEqual(self.read(),self.inv.original)
        self.fresh = ()
        self.inv.additions = (inventory.AuthenticatedSuccessorJournalRoot('UIF',self.plan.operation_id,
            inventory.pin(2),'plans',self.file.name),)
        self.assertEqual(len(self.read()),2)
        self.file.write_bytes(b'reviewed')
        with self.assertRaisesRegex(Hold,'pending_changed'):
            self.read()

    def test_new_pending_path_not_a_directory_wildcard(self):
        self.assertEqual(self.read(),self.inv.original)
        (self.file.parent/'other.json').write_bytes(b'reviewed')
        with self.assertRaisesRegex(Hold,'unclassified'):
            self.read()

    def test_swapped_file_and_removed_file_rejected(self):
        self.read()
        self.file.write_bytes(b'unapproved')
        with self.assertRaisesRegex(Hold,'pending'):
            self.read()
        self.file.unlink()
        self.fresh = ()
        with self.assertRaisesRegex(Hold,'pending_changed'):
            self.read()

    def test_missing_marker_requires_observed_placement(self):
        (self.inv.workspace/'UIF-42/.git').mkdir(parents=True)
        with self.assertRaisesRegex(Hold,'unclassified'):
            self.read()
        self.fresh = (pending.PendingFiles(self.plan,self.files,'UIF-42'),)
        self.assertEqual(self.read(),self.inv.original)
        (self.inv.workspace/'UIF-42/.git/uif-original-effects').mkdir()
        with self.assertRaisesRegex(Hold,'unclassified'):
            self.read()

    def test_intermediate_native_and_control_exact_then_publisher(self):
        f = self.fx
        row = replace(self.plan,files=self.files*4)
        roots = self.inv.roots
        control = dict(native_uid=1000,control_uid=999,control_identity={'session_id':'control'},
                       release_binding_sha256='a'*64)
        def read():
            return pending._prefix(row,roots,f.root,control,f.installation)
        self.assertIsNone(read().workspace)
        checkout = f.approved.checkout
        key = pending._plan_key('workspace',checkout.plan)
        (roots['native']/digest(key)).mkdir()
        placement = dict(path=str(f.root/'UIF-42'),device=1,inode=2,
                         git_config_sha256='d'*64,prepared_tree_sha256='e'*64)
        stage = '.uif-workspace-abcdefgh'
        grant = f.approved.grant.body()
        private = {'ordinary-dispatch.original':dict(key=key,preimage_sha256=digest(checkout.preimage())),
                   'ordinary-workspace.original':dict(checkout.preimage(),workspace_root=str(f.root)),
                   'ordinary-workspace.prepared':dict(stage=stage,observation=dict(placement,path=str(f.root/stage))),
                   'ordinary-grant.original':dict(body=grant,control=control['control_identity'],
                                                  installation_sha256=f.installation)}
        self.enterContext(patch.object(declarations,'_private',side_effect=lambda d,k,u:private[k]))
        self.enterContext(patch.object(pending,'_placement',return_value=None))
        self.assertEqual(len(read().files),7)
        grant_dir = 'author-grant-'+digest(dict(installation=f.installation,body=grant))
        (roots['control-decisions']/grant_dir).mkdir()
        public = {}
        def find(path):
            if path not in public:
                raise FileNotFoundError(path)
            return public[path]
        self.enterContext(patch.object(pending,'protected_record',side_effect=find))
        self.assertEqual(len(read().files),8)
        request = dict(schema='uif.foo-admission-publisher-inbox/1',release_sha256='a'*64,hint=asdict(f.hint))
        op = digest(request)
        public[roots['publisher']/(op+'.request')] = request
        self.assertEqual(len(read().files),9)
        data = asdict(replace(f.admission,placement_sha256=digest(placement))) | {'workspace':str(f.admission.workspace)}
        public[roots['admissions']/(row.issue_id+'.json')] = dict(schema='uif.foo-writable-native-admission/2',
            installation_sha256=f.installation,decision_sha256=row.decision_sha256,policy_sha256=row.policy_sha256,
            admission=data)
        self.assertEqual(len(read().files),10)
        receipt = roots['publisher']/(op+'.published')
        public[receipt] = dict(operation=op,admission=digest(data))
        self.assertEqual(len(read().files),11)
        public[receipt]['admission'] = '0'*64
        with self.assertRaisesRegex(Hold,'publisher'):
            read()
        private['ordinary-grant.original']['body'] = {}
        with self.assertRaisesRegex(Hold,'control'):
            read()
