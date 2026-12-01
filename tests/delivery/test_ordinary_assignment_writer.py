from dataclasses import asdict, replace
import os
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare import ordinary_assignment_writer as writer
from uif.stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryProvisioning
import test_ordinary_provisioning as fixture


class AssignmentWriterTest(unittest.TestCase):
    def setUp(self):
        self.fx = fx = fixture.OrdinaryProvisioningTest()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        self.hint = writer.OrdinaryAdmissionCandidate(fx.plan.project,
            fx.plan.attempt.scope.key.issue_id, fx.plan.attempt.scope_sha256)
        self.reviewed = ReviewedOrdinaryProvisioning(fx.plan, fx.original, wire(fx.observed),
            digest({'plan':asdict(fx.plan), 'grant':fx.original.body(), 'workspace':fx.observed}))
        self.resolve = Mock(return_value=self.reviewed)
        self.observe = Mock(return_value={'grant_sha256':digest(fx.original.body()['grant'])})
        self.enterContext(patch.object(writer,'os',Mock(getuid=Mock(return_value=0),geteuid=Mock(return_value=0))))
        with patch.object(writer,'owner_ingress',side_effect=lambda **params:params['receive']) as ingress:
            self.publish = writer.bind_protected_assignment_writer(release_sha256='9'*64,
                control_uid=901, workspace_uid=os.geteuid(), identity=fx.native,
                installation_sha256=fx.realm, workspace_roots={'UIF':fx.workspace},
                resolve_reviewed=self.resolve, observe_grant=self.observe)
        self.assertEqual(ingress.call_args.kwargs['native_uid'],901)

    def test_publish_exact_retained_grant_without_a_grant_call_or_replacement(self):
        first = self.publish(self.hint)
        self.assertTrue(first['created'])
        self.assertEqual(first['provisioning_sha256'],digest(decode(self.fx.filename.read_bytes())))
        self.assertEqual(self.publish(self.hint),{**first,'created':False})
        self.assertEqual(self.fx.calls,[])

    def test_missing_grant_or_changed_approval_cannot_publish(self):
        receipt = self.observe.return_value
        self.observe.return_value = None
        with self.assertRaisesRegex(Hold,'grant_unverified'):
            self.publish(self.hint)
        self.assertFalse(self.fx.filename.exists())
        self.observe.return_value = receipt
        self.resolve.side_effect = [self.reviewed,None]
        with self.assertRaisesRegex(Hold,'approval_changed'):
            self.publish(self.hint)
        self.assertFalse(self.fx.filename.exists())

    def test_foreign_hint_is_not_a_grant_or_file_location(self):
        with self.assertRaisesRegex(Hold,'writer_scope'):
            self.publish(replace(self.hint, scope_sha256='b'*64))
        self.observe.assert_not_called()
        self.assertFalse(self.fx.filename.exists())
