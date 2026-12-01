from dataclasses import asdict
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.handoff_store import digest
from uif.stokowski_cloudflare import ordinary_foo_writer_site as site
from uif.stokowski_cloudflare.ordinary_control_inputs import ApprovedPolicyHead
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_provisioning_caller import ReviewedOrdinaryProvisioning
from uif.stokowski_cloudflare import ordinary_assignment_writer as writer
import test_ordinary_provisioning as fixture


class WriterSiteTest(unittest.TestCase):
    def setUp(self):
        self.fx = fx = fixture.OrdinaryProvisioningTest()
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        self.hint = writer.OrdinaryAdmissionCandidate(fx.plan.project,
            fx.plan.attempt.scope.key.issue_id, fx.plan.attempt.scope_sha256)
        self.material = site.FooWriterMaterial(
            release_binding_sha256='4'*64, installation_sha256=fx.realm,
            control_uid=901, workspace_uid=1000, identity=fx.native,
            control_identity=fx.control, workspace_roots={'UIF':fx.workspace},
            writer_journal_root=Path('/private/control/writer'),
            standing_policy_snapshot=Path('/protected/standing.json'),
            baseline=ApprovedPolicyHead(fx.realm, 1, '5'*64), projects=('UIF',))
        self.entry = Mock(plan=fx.plan, grant=fx.original, installation_sha256=fx.realm)
        self.receipt = {
            'schema':'uif.ordinary-assignment-grant-receipt/1', 'hint':asdict(self.hint),
            'reviewed':{'plan':asdict(fx.plan),'grant':fx.original.body(),
                        'workspace':fx.observed,
                        'approved_sha256':digest({'plan':asdict(fx.plan),
                            'grant':fx.original.body(), 'workspace':fx.observed})},
            'control':asdict(fx.control), 'installation_sha256':fx.realm,
            'grant_receipt':{'grant_sha256':digest(fx.original.body()['grant'])}}

    def test_root_compares_snapshot_plan_to_control_receipt_without_transport(self):
        with patch.object(site.os, 'getuid', return_value=0), \
             patch.object(site.os, 'geteuid', return_value=0), \
             patch.object(site, 'bind_snapshot_policy_reader', return_value=lambda hint:self.entry), \
             patch.object(site, '_read_control_grant_receipt', return_value=self.receipt) as read:
            values = site.build_writer_inputs(material=self.material)
            reviewed = values['resolve_reviewed'](self.hint)
            self.assertIsInstance(reviewed, ReviewedOrdinaryProvisioning)
            self.assertEqual(values['observe_grant'](self.fx.original), self.receipt['grant_receipt'])
        self.assertEqual(read.call_count, 2)

    def test_control_receipt_cannot_change_approved_plan(self):
        changed = {**self.receipt, 'reviewed':{**self.receipt['reviewed'], 'plan':{}}}
        with patch.object(site.os, 'getuid', return_value=0), \
             patch.object(site.os, 'geteuid', return_value=0), \
             patch.object(site, 'bind_snapshot_policy_reader', return_value=lambda hint:self.entry), \
             patch.object(site, '_read_control_grant_receipt', return_value=changed):
            with self.assertRaisesRegex(Exception, 'receipt_changed'):
                site.build_writer_inputs(material=self.material)['resolve_reviewed'](self.hint)
