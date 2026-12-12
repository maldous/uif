import json, tempfile, unittest, os
from contextlib import contextmanager
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from uif.stokowski_foo_normal_install_handoff import (
    Active, DeploymentOwnerIdentity, InstallerPorts, Intent, Locator, OutcomeUnknown, Prepared,
    Restored, RollbackAuthorization, bind_foo_normal_install_handoff,
)
from test_stokowski_foo_publication_completion import PublicationCompletion as Fixture
from uif.handoff_store import digest, Hold
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity
from uif.stokowski_foo_deployment_owner_originals import bind_foo_deployment_owner_originals


class DetachedJournal:
    """Persistent test shelf only; it is not an enrolled production journal."""
    def __init__(self, path):
        self.path=path
        self.locked=False
        self.lose_receipt_response=False

    @contextmanager
    def lock(self, locator):
        if self.locked:
            raise AssertionError('concurrent fixture use')
        self.locked=True
        try:
            yield
        finally:
            self.locked=False

    def _read(self, name):
        assert self.locked
        path=self.path/name
        return json.loads(path.read_text()) if path.exists() else None

    def _write(self,name,value):
        assert self.locked
        with (self.path/name).open('x') as f:
            json.dump(value,f,sort_keys=True);f.flush();os.fsync(f.fileno())
        fd=os.open(self.path,os.O_RDONLY|os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)

    def read_intent(self, locator):
        row=self._read('intent-'+locator.operation)
        if row is None:
            return None
        data=row['prepared']
        prior=data.pop('prior')
        data['prior']=Active(**dict(prior,process=ControlProcessIdentity(**prior['process'])))
        return Intent(Locator(**row['locator']), Prepared(**data))

    def create_intent(self,intent):
        self._write('intent-'+intent.locator.operation,asdict(intent))

    def read_original(self,locator):
        return self._read('install-'+locator.operation+'.json')

    def create_original(self,locator,record):
        self._write('install-'+locator.operation+'.json',record)
        if self.lose_receipt_response:
            raise OSError('simulated lost acknowledgement after fsync')

    def record_rollback(self,intent,restored):
        self._write('rollback-'+intent.locator.operation,asdict(restored))


class Regression(unittest.TestCase):
    def setUp(self):
        f=Fixture()
        f.addCleanup=self.addCleanup
        f.setUp()
        self.proof,self.op,self.canonical=f.proof,f.operation,f.canonical
        tmp=tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)
        self.journal=DetachedJournal(self.path)
        self.prior=Active(ControlProcessIdentity(5,'1'*32),'1'*40,'3'*64,None,'4'*64,'5'*64)
        self.target=Active(ControlProcessIdentity(6,'2'*32),self.canonical['pr']['mergeCommit']['oid'],
                           '6'*64,'7'*64,'8'*64,'9'*64)
        self.active=self.prior
        self.prepared=Prepared(self.target.source_commit,self.target.release_sha256,'a'*64,'b'*64,
            'c'*40,'c'*64,'d'*64,self.target.selection_sha256,
            self.target.argv_sha256,self.target.entry_sha256,self.prior)
        self.installs=self.rollbacks=0
        self.allow_rollback=False
        self.lose_activation_response=False
        self.rehydrated=self.proof
        self.checkpoint=self.prepared.checkpoint_sha256
        self.now=self.proof.claim.lease.expires_at-1
        self.owner = DeploymentOwnerIdentity('f'*64, ControlProcessIdentity(55, 'a'*32))
        self.ports=InstallerPorts(self.journal,lambda:self.owner,lambda p,o:self.canonical,lambda l:self.proof,
            lambda l,t,o:self.prepared,lambda l,p:True,lambda:self.active,self.activate,
            lambda i,a:Restored(a,self.rehydrated,
                self.prepared.checkpoint_sha256 if a.release_sha256==self.prior.release_sha256 else self.checkpoint),
            self.authorize,self.rollback,
            lambda i:True,lambda:self.now)

    def activate(self,intent):
        assert self.journal.read_intent(intent.locator)==intent
        self.installs+=1
        self.active=self.target
        if self.lose_activation_response:
            raise OSError('simulated lost systemd response')
        return self.active

    def authorize(self,intent,selected):
        if self.allow_rollback:
            return RollbackAuthorization(digest(asdict(intent)),selected,True,self.prepared.checkpoint_sha256)
        return None

    def rollback(self,intent,permission):
        self.rollbacks+=1
        self.active=replace(self.prior,process=ControlProcessIdentity(7,'3'*32))
        return self.active

    def run_candidate(self):
        return bind_foo_normal_install_handoff(enrollment_sha256='f'*64,ports=self.ports)(self.proof,self.op)

    def test_real_enrolled_reader_accepts_schema_and_receipt_is_idempotent(self):
        row=self.run_candidate()
        self.assertEqual(row,self.run_candidate())
        self.assertEqual(self.installs,1)
        def read(path):
            return json.loads(path.read_text())
        with patch('uif.stokowski_foo_deployment_owner_originals.protected_record',side_effect=read):
            install,_=bind_foo_deployment_owner_originals(install_root=self.path,probe_root=self.path.parent/'probe',
                install_enrollment_sha256='f'*64,probe_enrollment_sha256='d'*64)
            self.assertEqual(install(self.proof,self.op).selected,self.target.process)

    def test_unknown_activation_persists_intent_across_fresh_invocation_no_retry(self):
        self.lose_activation_response=True
        with self.assertRaises(OutcomeUnknown):self.run_candidate()
        self.ports=replace(self.ports,originals=DetachedJournal(self.path))
        with self.assertRaisesRegex(OutcomeUnknown,'already exists'):self.run_candidate()
        self.assertEqual((self.installs,self.rollbacks),(1,0))

    def test_lost_activation_reply_reconciles_affirmative_original_without_replay(self):
        self.lose_activation_response=True
        with self.assertRaises(OutcomeUnknown):
            self.run_candidate()
        def read_original(intent):
            self.assertEqual(self.journal.read_intent(intent.locator),intent)
            return self.target
        self.ports=replace(self.ports,observe_activation_original=read_original)
        self.assertEqual(self.run_candidate()['selected'],asdict(self.target.process))
        self.assertEqual((self.installs,self.rollbacks),(1,0))

    def test_reconciliation_never_replays_without_matching_original_and_checkpoint(self):
        self.lose_activation_response=True
        with self.assertRaises(OutcomeUnknown):
            self.run_candidate()
        for observed, checkpoint in ((None,self.checkpoint),
                                     (replace(self.target,selection_sha256='0'*64),self.checkpoint),
                                     (self.target,'0'*64)):
            with self.subTest(observed=observed, checkpoint=checkpoint):
                self.checkpoint=checkpoint
                self.ports=replace(self.ports,observe_activation_original=lambda _:observed)
                with self.assertRaises(OutcomeUnknown):
                    self.run_candidate()
        self.assertEqual((self.installs,self.rollbacks),(1,0))
        self.assertFalse((self.path/('install-'+self.op+'.json')).exists())

    def test_receipt_ack_loss_reads_back_without_installing_again(self):
        self.journal.lose_receipt_response=True
        with self.assertRaisesRegex(OutcomeUnknown,'receipt outcome unknown'):self.run_candidate()
        self.ports=replace(self.ports,originals=DetachedJournal(self.path))
        self.assertEqual(self.run_candidate()['selected'],asdict(self.target.process))
        self.assertEqual(self.installs,1)

    def test_wrong_exact_build_refused_before_intent(self):
        self.prepared=replace(self.prepared,source_commit='2'*40)
        with self.assertRaisesRegex(Hold,'preparation'):self.run_candidate()
        self.assertEqual((self.installs,list(self.path.iterdir())),(0,[]))

    def test_matching_pr_numbers_are_not_enough_for_changed_binding(self):
        self.canonical=self.canonical|{'binding':self.canonical['binding']|{'base_commit':'f'*40}}
        with self.assertRaisesRegex(Hold,'canonical_binding'):self.run_candidate()
        self.assertEqual((self.installs,list(self.path.iterdir())),(0,[]))

    def test_expired_original_never_installs(self):
        self.now+=1
        with self.assertRaisesRegex(Hold,'claim_changed'):self.run_candidate()
        self.assertEqual((self.installs,list(self.path.iterdir())),(0,[]))

    def test_successor_must_rehydrate_unchanged_checkpoint_and_rollback_is_guarded(self):
        self.checkpoint='0'*64
        self.allow_rollback=True
        with self.assertRaises(OutcomeUnknown):self.run_candidate()
        self.assertEqual(self.rollbacks,1)
        self.assertEqual(self.active.release_sha256,self.prior.release_sha256)
        self.assertTrue((self.path/('rollback-'+self.op)).exists())
        self.assertFalse((self.path/('install-'+self.op+'.json')).exists())

    def test_without_authoritative_no_effect_evidence_cannot_rollback(self):
        self.checkpoint='0'*64
        with self.assertRaises(OutcomeUnknown):self.run_candidate()
        self.assertEqual(self.rollbacks,0)

    def test_successor_selection_must_match_approved_bytes(self):
        self.target=replace(self.target,selection_sha256='0'*64)
        self.allow_rollback=True
        with self.assertRaises(OutcomeUnknown):self.run_candidate()
        self.assertEqual(self.rollbacks,0)
        self.assertFalse((self.path/('install-'+self.op+'.json')).exists())

    def test_successor_argv_must_match_approved_bytes(self):
        self.target=replace(self.target,argv_sha256='0'*64)
        self.allow_rollback=True
        with self.assertRaises(OutcomeUnknown):self.run_candidate()
        self.assertEqual(self.rollbacks,0)
        self.assertFalse((self.path/('install-'+self.op+'.json')).exists())


    def test_unenrolled_and_wrong_typed_owner_cannot_touch_journal(self):
        expected = self.owner
        for self.owner in (object(), replace(expected, enrollment_sha256='0'*64)):
            with self.subTest(owner=self.owner), self.assertRaisesRegex(Hold,'candidate_owner'):
                self.run_candidate()
        self.assertEqual((self.installs, list(self.path.iterdir())), (0, []))

    def test_owner_changing_at_intent_readback_never_activates(self):
        persist = self.journal.create_intent
        def create(intent):
            persist(intent)
            self.owner = replace(self.owner, process=ControlProcessIdentity(56, 'b'*32))
        self.journal.create_intent = create
        with self.assertRaises(OutcomeUnknown):
            self.run_candidate()
        self.assertEqual((self.installs, self.rollbacks), (0, 0))
        with self.assertRaisesRegex(OutcomeUnknown, 'already exists'):
            self.run_candidate()


if __name__=='__main__':
    unittest.main(verbosity=2)
