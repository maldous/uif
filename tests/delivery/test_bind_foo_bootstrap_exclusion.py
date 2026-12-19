"""Pre-seal and post-entry exclusion tests with the real issuer record schema."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import os
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold, digest
from uif.stokowski_foo_writer_barrier import ImmutableSealEvidence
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
        self.enterContext(patch.object(M.WriterBarrier,'sealed',side_effect=AssertionError('lock reentry')))
        self.seal = self.enterContext(patch.object(M.WriterBarrier,'read_immutable_seal_evidence',
            return_value=ImmutableSealEvidence(self.barrier.pin,op,self.manifest,'8'*64)))
        def read(path):
            if path not in self.records:
                raise FileNotFoundError(path)
            return self.records[path]
        def coverage(intent,manifest,entry):
            self.entry = dict(entry)
            return self.covered
        self.enterContext(patch.object(M.os.path,'lexists',side_effect=lambda path:path in self.records))
        self.enterContext(patch.multiple(M,protected_record=read,
            _ordinary_lock=lambda *_:(Path('/install/installer.lock'),(1,3)),
            _file=lambda *_:({'installation_sha256':'1'*64},(1,2,0,0o440,10)),
            bind_control_systemd_identity=lambda unit:lambda:self.owner,
            _write_flock=lambda *args:True,_holder_fd=lambda *args:True))
        self.q,self.v = M.bind_foo_bootstrap_exclusion(intent=self.intent,manifest_sha256=self.manifest,
            original_sha256=digest(self.original),operation_directory=self.op,retirement_path='/retirement',
            installer_profile=Path('/installer.json'),installer_profile_sha256='f'*64,
            installer_unit='ordinary.service',retirement_sha256='e'*64,holder_unit='retire.service',holder_identity=self.identity,
            barrier=self.barrier,participant_coverage=coverage)

    def test_before_seal_then_committed_entry_and_rollback(self):
        for direction,phase in [('forward','apply'),('rollback','rollback')]:
            value = self.value if phase=='apply' else replace(self.value,accounting_epoch='f'*64,
                accounting_baseline='c'*64,accounting_gap_sha256=None,release_sha256='3'*64,
                predecessor_invocation='d'*32)
            with self.q(self.intent,direction,value) as check:
                self.assertTrue(check())
                self.records[self.op/('held-'+phase+'.json')] = self.entry
                self.assertTrue(check())
            self.assertTrue(self.v(self.intent,self.manifest,digest(self.entry)))
            with self.assertRaisesRegex(Hold,'replay'), self.q(self.intent,direction,value):
                self.fail('repeated entry')

    def test_wrong_seal_under_successor_lock_is_never_accepted(self):
        with self.assertRaisesRegex(Hold,'changed'),self.q(self.intent,'forward',self.value):
            self.records[self.op/'held-apply.json'] = self.entry
            self.seal.return_value = replace(self.seal.return_value,manifest_sha256='d'*64)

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

    def test_same_retirement_holder_losing_only_install_lock_refuses(self):
        for name in ('_write_flock', '_holder_fd'):
            with self.subTest(name=name), patch.object(M,name,side_effect=lambda pid,inode:inode==(1,2)):
                with self.assertRaisesRegex(Hold,'holder'),self.q(self.intent,'forward',self.value):
                    self.fail('ordinary lock is missing')

    def test_replaced_ordinary_inode_during_entry_is_refused(self):
        with self.assertRaisesRegex(Hold,'holder'),self.q(self.intent,'forward',self.value) as check:
            with patch.object(M,'_ordinary_lock',return_value=(Path('/install/installer.lock'),(1,4))):
                check()


class IndependentHolderTests(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.pair = []
        for leaf in ('retirement','installer.lock'):
            path = folder / leaf
            path.touch(mode=0o600)
            item = path.stat()
            self.pair.append((path, (item.st_dev, item.st_ino)))

    def test_real_pair_has_matching_fds_and_excludes_reentry(self):
        with M._acquire_pair(self.pair):
            self.assertTrue(M._owns_pair(os.getpid(),self.pair))
            with self.assertRaisesRegex(Hold,'busy'), M._acquire_pair(self.pair):
                self.fail('re-entry')
        self.assertFalse(M._owns_pair(os.getpid(),self.pair))

    def test_busy_ordinary_lock_drops_only_the_new_retirement_lock(self):
        with M._acquire_pair(self.pair[1:]):
            with self.assertRaisesRegex(Hold,'busy'), M._acquire_pair(self.pair):
                self.fail('busy ordinary')
            with M._acquire_pair(self.pair[:1]):
                self.assertTrue(M._owns_pair(os.getpid(),self.pair))

    def test_replaced_inode_fails_before_lock(self):
        path, _ = self.pair[1]
        path.rename(path.with_suffix('.old'))
        path.touch(mode=0o600)
        with self.assertRaisesRegex(Hold,'changed'), M._acquire_pair(self.pair):
            self.fail('replaced path')
        self.assertFalse(M._owns_pair(os.getpid(),self.pair))

    def test_wrong_installer_and_same_inode_refused(self):
        site = dict(schema='uif.foo-install-site/1',installation_sha256='1'*64,
                    installer_unit='real.service',install_root='/install')
        with patch.object(M,'protected_record',return_value=site),self.assertRaisesRegex(Hold,'site'):
            M._ordinary_lock('/profile',digest(site),'1'*64,'other.service')
        with patch.object(M,'_file',return_value=(site,(1,2,0,0o440,10))), \
                patch.object(M,'_ordinary_lock',return_value=(Path('/install/installer.lock'),(1,2))), \
                self.assertRaisesRegex(Hold,'alias'):
            M._pair(retirement_path='/fence',retirement_sha256='2'*64,installation_sha256='1'*64,
                    installer_profile='/profile',installer_profile_sha256=digest(site),installer_unit='real.service')

    def test_foreign_main_pid_cannot_take_locks(self):
        with patch.object(M.os,'getresuid',return_value=(0,0,0)), \
                patch.object(M,'bind_control_systemd_identity',return_value=lambda:M.ControlProcessIdentity(
                    os.getpid()+1,'a'*32)), self.assertRaisesRegex(Hold,'principal'):
            M.serve_bootstrap_locks(holder_unit='hold.service',installation_sha256='1'*64,
                retirement_path='/fence',retirement_sha256='2'*64,installer_profile='/profile',
                installer_profile_sha256='3'*64,installer_unit='install.service')

    def test_match_only_the_actual_installer_profile(self):
        owner = M.ControlProcessIdentity(os.getpid(),'a'*32)
        tail = b'--profile\0/profile\0--profile-sha256\0' + b'3'*64 + b'\0'
        with patch.object(M,'bind_control_systemd_identity',return_value=lambda:owner):
            for prefix in (b'--profile\0/other\0',b'--profile=/other\0',b'--pro=/other\0'):
                with patch.object(Path,'read_bytes',return_value=prefix+tail), \
                        self.assertRaisesRegex(Hold,'selection'):
                    M._selected_installer('ordinary.service','/profile','3'*64)
            with patch.object(Path,'read_bytes',return_value=b'python\0'+tail):
                self.assertEqual(M._selected_installer('ordinary.service','/profile','3'*64), owner)
