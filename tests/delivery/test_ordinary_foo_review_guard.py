from pathlib import Path
from tempfile import TemporaryDirectory
import os
import unittest

from uif.handoff_store import digest, wire
from uif.stokowski_cloudflare.ordinary_foo_review_guard import FixedReviewGuard, TypedRoleHelper
from uif.stokowski_cloudflare.ordinary_review_worker import ReviewEvaluationRequest
import test_ordinary_review_evidence as fixtures


class FixedReviewGuardTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        slot = self.root / 'slot-1'; slot.mkdir()
        self.case = fixtures.OrdinaryReviewEvidenceTest(); self.case.setUp()
        self.request = ReviewEvaluationRequest('1'*64, '2'*64, self.case.signal,
                                               self.case.reviewer, '3'*64)
        self.launch = {'key': {'role':'review'}, 'slot':'slot-1', 'admission_sha256':'4'*64,
                       'request_sha256':'5'*64, 'projection_sha256':'6'*64,
                       'policy_sha256':'a'*64}
        self.manifest = {'workspace_sha256':'6'*64,
                         'artifacts':{'stdout.jsonl':'7'*64, 'stderr.log':'8'*64}}
        self.terminal = {'request':digest(self.launch), 'state':'exited-clean',
                         'output_sha256':digest(self.manifest)}
        for path, value in ((slot/'launch.json',self.launch), (slot/'terminal.json',self.terminal),
                            (slot/'manifest.json',self.manifest)):
            path.write_bytes(wire(value)); path.chmod(0o600)
        self.guard = FixedReviewGuard(self.root, 'a'*64, 'b'*64, 'c'*64, 'd'*64,
                                      {'runner':'protected'})
        self.runner = {'schema':'uif.foo-stock-review-guard/1','slot':'slot-1',
                       'launch_sha256':digest(self.launch),'lease_id':'lease1',
                       'terminal_path':str(slot/'terminal.json'),'manifest_path':str(slot/'manifest.json'),
                       'projection_sha256':'6'*64,'evaluator_session':'session1'}

    def test_reads_only_clean_exact_launch_terminal_and_manifest(self):
        proof = self.guard.projection(self.request, self.runner)
        self.assertEqual(proof.launch.launch_sha256, digest(self.launch))
        self.assertEqual(proof.stopped.terminal_sha256, digest(self.terminal))
        self.assertTrue(proof.stopped.no_write_scope_verified)

    def test_refuses_nonclean_or_unpinned_terminal(self):
        (self.root/'slot-1'/'terminal.json').write_bytes(wire({**self.terminal, 'state':'running'}))
        (self.root/'slot-1'/'terminal.json').chmod(0o600)
        with self.assertRaisesRegex(Exception, 'review_guard_projection'):
            self.guard.projection(self.request, self.runner)

    def test_typed_helper_is_controller_only(self):
        helper = TypedRoleHelper(Path('/usr/local/libexec/uif-typed-role-helper'), 'a'*64, os.geteuid()+1)
        with self.assertRaisesRegex(Exception, 'helper_principal'):
            helper.call('observe', '0'*64)
