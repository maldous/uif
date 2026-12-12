from contextlib import contextmanager
from dataclasses import asdict
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import test_stokowski_foo_independent_probe as fixtures
from uif.stokowski_foo_independent_probe import bind_foo_probe_retained_confirmation
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator, bind_foo_protected_probe_owner
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_normal_delivery_transport import continuation_document
from uif.stokowski_normal_terminal_completion import continuation_fingerprint
from uif.stokowski_foo_admission_publication_transport import ControlProcessIdentity


class ProbeOwner(unittest.TestCase):
    def setUp(self):
        f = fixtures.IndependentProbe()
        f.setUp()
        self.f = f
        self.addCleanup(f.doCleanups)
        self.loc = ProbeOriginalLocator(f.operation, continuation_fingerprint(f.proof))
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.input, self.journal, self.receipt, self.health = (self.root/n for n in ('in','journal','out','health'))
        for d in (self.input,self.journal,self.receipt,self.health):
            d.mkdir()
        self.protected_input = dict(schema='uif.foo-protected-publish-probe-input/1',
            publisher_enrollment_sha256='7'*64, operation=self.loc.operation,
            continuation_sha256=self.loc.continuation_sha256, continuation=continuation_document(f.proof))
        self.proof_reads = []
        def read_input(path):
            self.proof_reads.append(path)
            self.assertEqual(path, self.input/('publish-'+self.loc.operation+'.json'))
            return decode(wire(self.protected_input))
        self.control_identity = f.owner
        self.health_check = Mock(wraps=f.prepare)
        self.real_check = bind_foo_probe_retained_confirmation(**{
            k:v for k,v in f.args.items() if k not in ('observe_probe_owner','observe_health')})
        self.confirm = Mock(wraps=self.real_check)
        self.current_claim = Mock(return_value=f.proof.claim)
        self.open_paths = {}
        self.events = []
        self.abort_final = False

        @contextmanager
        def guarded(dir, uid):
            self.assertIn(dir,(self.journal,self.receipt,self.health))
            self.assertEqual(uid,0)
            fd = os.open(dir, os.O_DIRECTORY | os.O_RDONLY)
            self.open_paths[fd] = dir
            try:
                yield fd
            finally:
                del self.open_paths[fd]
                os.close(fd)

        def read_at(fd, name, uid):
            self.assertEqual(uid,0)
            p = self.open_paths[fd]/name
            return p.read_bytes() if p.exists() else None

        def publish_at(fd, name, payload, uid):
            self.assertEqual(uid,0)
            p = self.open_paths[fd]/name
            if p.exists():
                if p.read_bytes() != payload:
                    raise Hold("ordinary_provisioning_original_changed")
                return False
            if p.parent == self.receipt and self.abort_final:
                raise OSError('injected crash after retaining backing health')
            with p.open('xb') as dst:
                dst.write(payload)
            self.events.append(p.parent.name)
            return True

        for k,v in [('protected_record',read_input),('_protected_directory',guarded),
                    ('_read_record_at',read_at),('_publish_at',publish_at),
                    ('bind_control_systemd_identity',lambda _:self.control_identity)]:
            q=patch('uif.stokowski_foo_independent_probe_owner.'+k, side_effect=v)
            q.start(); self.addCleanup(q.stop)
        for name,value in [('getresuid',(0,0,0)),('getpid',self.control_identity.return_value.pid)]:
            q=patch('uif.stokowski_foo_independent_probe_owner.os.'+name, return_value=value)
            setattr(self,'mock_'+name,q.start())
            self.addCleanup(q.stop)
        self.args = dict(owner_unit='probe.service', probe_enrollment_sha256='9'*64,
             publisher_enrollment_sha256='7'*64,input_root=self.input,journal_root=self.journal,
             receipt_root=self.receipt,health_root=self.health,prepare=self.health_check,
             confirm_retained_current=self.confirm, observe_current_claim=self.current_claim)
        self.publish = bind_foo_protected_probe_owner(**self.args)

    def test_crash_recovery_same_original_does_not_reprobe(self):
        self.abort_final = True
        with self.assertRaisesRegex(OSError,'injected crash'):
            self.publish(self.loc)
        self.assertEqual(self.events,['journal','journal','health'])
        self.assertEqual(self.health_check.call_count,1)
        self.assertEqual(self.f.health.call_count,1)
        self.assertEqual(list(self.receipt.iterdir()), [])
        self.abort_final = False
        old_owner = self.control_identity.return_value
        new_owner = ControlProcessIdentity(4, '4'*32)
        self.control_identity.return_value = new_owner
        self.mock_getpid.return_value = new_owner.pid
        first = self.publish(self.loc)
        self.assertEqual(self.publish(self.loc),first)
        result = decode((self.receipt/first['probe_leaf']).read_bytes())
        backing = decode((self.health/first['health_leaf']).read_bytes())
        self.assertEqual(backing['owner'],asdict(old_owner))
        self.assertEqual(result['probe']['receipt_sha256'],digest(backing))
        self.assertEqual(self.events,['journal','journal','health','out'])
        self.assertEqual(self.health_check.call_count,1)
        self.assertEqual(self.f.health.call_count,1)

    def test_wrong_owner_and_wrong_enrollment_refuse_before_effects(self):
        self.mock_getpid.return_value = 42
        with self.assertRaisesRegex(Hold,'probe_owner_current'):
            self.publish(self.loc)
        self.assertFalse(self.proof_reads)
        self.mock_getpid.return_value = self.control_identity.return_value.pid
        self.protected_input['publisher_enrollment_sha256'] = '6'*64
        with self.assertRaisesRegex(Hold,'probe_owner_input'):
            self.publish(self.loc)
        self.assertFalse(self.events)
        self.health_check.assert_not_called()

    def test_mismatched_locator_never_uses_caller_paths(self):
        with self.assertRaisesRegex(Hold,'probe_owner_operation'):
            ProbeOriginalLocator('../other-owner',self.loc.continuation_sha256)
        with self.assertRaisesRegex(Hold,'probe_owner_input'):
            self.publish(ProbeOriginalLocator(self.loc.operation,'0'*64))
        self.assertEqual(len(self.proof_reads),1)
        self.assertFalse(self.events)

    def test_conflicting_pending_and_output_refuse(self):
        output = self.publish(self.loc)
        leaf = self.receipt/output['probe_leaf']
        leaf.write_bytes(b'{}')
        with self.assertRaisesRegex(Hold,'ordinary_provisioning_original_changed'):
            self.publish(self.loc)
        self.assertEqual(leaf.read_bytes(),b'{}')
        pending = next(self.journal.glob("pending-*.json"))
        value = decode(pending.read_bytes())
        value['locator']['continuation_sha256'] = 'e'*64
        pending.write_bytes(wire(value))
        with self.assertRaisesRegex(Hold,'probe_owner_conflicting_original'):
            self.publish(self.loc)
        self.assertEqual(self.health_check.call_count,1)
        self.assertEqual(self.f.health.call_count,1)

    def test_stale_resume_does_not_publish_or_measure_again(self):
        self.abort_final = True
        with self.assertRaisesRegex(OSError,'injected crash'):
            self.publish(self.loc)
        self.abort_final = False
        self.f.live.return_value = self.f.previous, '3'*64, '5'*64
        with self.assertRaisesRegex(Hold,'foo_independent_probe_live'):
            self.publish(self.loc)
        self.assertFalse(list(self.receipt.iterdir()))
        self.assertEqual(self.health_check.call_count,1)
        self.assertEqual(self.f.health.call_count,1)

    def test_custody_and_owner_roots_cannot_overlap(self):
        with self.assertRaisesRegex(Hold,'probe_owner_custody_roots'):
            bind_foo_protected_probe_owner(**dict(self.args,health_root=self.journal/'inside'))
        with self.assertRaisesRegex(Hold,'probe_owner_enrollment'):
            bind_foo_protected_probe_owner(**dict(self.args,publisher_enrollment_sha256='9'*64))

    def test_stale_authority_claim_never_persists_a_probe(self):
        self.current_claim.return_value = None
        with self.assertRaisesRegex(Hold,'foo_probe_owner_publish_fence'):
            self.publish(self.loc)
        self.assertFalse(self.events)
        self.health_check.assert_not_called()
