"""Pre-seal and post-entry exclusion tests with the real issuer record schema."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from tools.delivery import bind_foo_bootstrap_exclusion as M


class BootstrapExclusionTests(TestCase):
    def setUp(self):
        self.op = Path('/protected/op')
        op = sha256(b'op').hexdigest()
        self.intent = M.HeldOverlayIntent('1'*64,'2'*64,'3'*64,'a'*32,op,'5'*64,'6'*64)
        self.manifest = '7'*64
        self.barrier = M.WriterBarrier(Path('/guard'),1,2,'1'*64,op)
        self.original = dict(operation='op',manifest=self.manifest,held_intent_sha256=digest(asdict(self.intent)),
                             writer_barrier_sha256=self.barrier.pin)
        self.identity = M.ControlProcessIdentity(2000000,'d'*32)
        self.owner = self.identity
        self.value = M.IsolationStopEvidence('8'*64,'5'*64,'a'*32,42,('UIF',),None,None,'b'*64,'c'*64,0,0,'2'*64)
        self.records = {self.op/'intent.json':self.original}
        self.covered = True
        self.seal = self.enterContext(patch.object(M.WriterBarrier,'sealed',return_value=False))
        def read(path):
            if path not in self.records:
                raise FileNotFoundError(path)
            return self.records[path]
        def coverage(intent,manifest,entry):
            self.entry = dict(entry)
            return self.covered
        self.enterContext(patch.object(M.os.path,'lexists',side_effect=lambda path:path in self.records))
        self.enterContext(patch.multiple(M,protected_record=read,
            _file=lambda *_:({'installation_sha256':'1'*64},(1,2,0,0o440,10)),
            bind_control_systemd_identity=lambda unit:lambda:self.owner,
            _write_flock=lambda *args:True,_holder_fd=lambda *args:True))
        self.q,self.v = M.bind_foo_bootstrap_exclusion(intent=self.intent,manifest_sha256=self.manifest,
            original_sha256=digest(self.original),operation_directory=self.op,retirement_path='/retirement',
            retirement_sha256='e'*64,holder_unit='retire.service',holder_identity=self.identity,
            barrier=self.barrier,participant_coverage=coverage)

    def test_before_seal_then_committed_entry_and_rollback(self):
        for direction,phase in [('forward','apply'),('rollback','rollback')]:
            value = self.value if phase=='apply' else replace(self.value,accounting_epoch='f'*64,
                accounting_baseline='c'*64,accounting_gap_sha256=None,release_sha256='3'*64,
                predecessor_invocation='d'*32)
            with self.q(self.intent,direction,value) as check:
                self.assertTrue(check())
                self.seal.return_value = True
                self.records[self.op/('held-'+phase+'.json')] = self.entry
                self.assertTrue(check())
            self.assertTrue(self.v(self.intent,self.manifest,digest(self.entry)))
            with self.assertRaisesRegex(Hold,'replay'), self.q(self.intent,direction,value):
                self.fail('repeated entry')

    def test_missing_holder_coverage_or_restarted_holder_refuses(self):
        with patch.object(M,'_write_flock',return_value=False),self.assertRaisesRegex(Hold,'holder'), \
                self.q(self.intent,'forward',self.value):
            self.fail('missing lock')
        self.covered = False
        with self.assertRaisesRegex(Hold,'coverage'),self.q(self.intent,'forward',self.value):
            self.fail('missing coverage')
        self.covered = True
        with self.assertRaisesRegex(Hold,'holder'),self.q(self.intent,'forward',self.value) as check:
            self.owner = M.ControlProcessIdentity(self.identity.pid,'a'*32)
            check()

    def test_no_durable_entry_or_altered_original_is_not_success(self):
        with self.assertRaisesRegex(Hold,'entry'),self.q(self.intent,'forward',self.value):
            pass
        self.original['operation'] = 'unrelated'
        with self.assertRaisesRegex(Hold,'original'),self.q(self.intent,'forward',self.value):
            self.fail('changed original')
