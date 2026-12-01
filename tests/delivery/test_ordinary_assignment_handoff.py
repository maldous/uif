from dataclasses import asdict
import os
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare import ordinary_assignment_writer as writer
from uif.stokowski_cloudflare import ordinary_provisioning as store
from uif.stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryProvisioning
import test_ordinary_provisioning as fixture


class AssignmentHandoffTest(unittest.TestCase):
    def setUp(self):
        self.fx = fx = fixture.OrdinaryProvisioningTest()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        uid = 901
        self.enterContext(patch.object(writer,'os',Mock(wraps=os,
            getuid=Mock(return_value=uid),geteuid=Mock(return_value=uid))))
        self.hint = writer.OrdinaryAdmissionCandidate(fx.plan.project,
            fx.plan.attempt.scope.key.issue_id, fx.plan.attempt.scope_sha256)
        self.reviewed = ReviewedOrdinaryProvisioning(fx.plan, fx.original, wire(fx.observed),
            digest({'plan':asdict(fx.plan), 'grant':fx.original.body(), 'workspace':fx.observed}))
        self.record = store.provisioning_record(fx.plan,fx.original,fx.observed,
            identity=fx.native,installation=fx.realm,root=fx.workspace)

        def submit():
            fx.known = {'grant_sha256':self.record['grant_sha256']}
            return fx.known
        fx.submit = submit
        self.notify = Mock(side_effect=self.publish_then_lose_ack)
        self.action = writer.bind_split_assignment_publication(control_uid=uid,
            journal_root=fx.journal,identity=fx.native,control_identity=fx.control,
            installation_sha256=fx.realm,workspace_roots={'UIF':fx.workspace},
            transport=fx.writer._grant_caller._transport,notify_writer=self.notify)

    def publish_then_lose_ack(self, hint):
        self.assertEqual(hint,self.hint)
        with store._protected_directory(store.PROVISIONING_ROOT,0) as fd:
            store._publish_at(fd,hint.issue_id+'.json',wire(self.record),0)
        raise OSError('reply lost')

    def test_lost_ack_observes_assignment_without_a_second_notice_or_grant(self):
        expected = {'provisioning_sha256':digest(self.record),'observed':True}
        self.assertEqual(self.action(self.hint,self.reviewed),expected)
        self.assertEqual(self.action(self.hint,self.reviewed),expected)
        self.notify.assert_called_once_with(self.hint)
        self.assertEqual(self.fx.calls.count('/v1/grant'),1)
        key = digest({'scope':asdict(self.fx.original.scope), 'attempt':self.fx.original.attempt_id})
        receipt = decode((self.fx.journal / key / writer._GRANT_RECEIPT).read_bytes())
        self.assertEqual(receipt['grant_receipt'], {'grant_sha256':self.record['grant_sha256']})
        self.assertEqual(receipt['reviewed']['grant'], self.fx.original.body())

    def test_ack_without_destination_does_not_prove_publication_or_retry(self):
        self.notify.side_effect = None
        for _ in range(2):
            with self.assertRaisesRegex(Hold,'outcome_unknown'):
                self.action(self.hint,self.reviewed)
        self.notify.assert_called_once_with(self.hint)
        self.assertEqual(self.fx.calls.count('/v1/grant'),1)
        self.assertFalse(self.fx.filename.exists())
