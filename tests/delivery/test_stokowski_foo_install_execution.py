"""Real handoff, protected-input/original readers and writer; synthetic I/O only."""
from dataclasses import asdict, replace
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from test_stokowski_foo_normal_install_handoff import Regression
from test_stokowski_foo_deployment_evidence_writer import DeploymentEvidenceWriter
from uif.handoff_store import Hold, digest, wire
from uif.stokowski_foo_install_execution import bind_foo_install_execution
from uif.stokowski_foo_independent_probe import InstalledSourceObservation
from uif.stokowski_foo_independent_probe_owner import ProbeOriginalLocator
from uif.stokowski_foo_normal_install_handoff import bind_foo_normal_install_handoff, OutcomeUnknown
from uif.stokowski_foo_release_owner import bind_dynamic_publish_installer, ReleaseInputs
from uif.stokowski_normal_delivery_transport import continuation_document
from uif.stokowski_normal_terminal_completion import continuation_fingerprint


class InstallExecution(TestCase):
    def setUp(self):
        self.r = r = Regression()
        r.addCleanup = self.addCleanup
        r.setUp()
        self.w = w = DeploymentEvidenceWriter()
        w.addCleanup = self.addCleanup
        w.setUp()
        self.locator = ProbeOriginalLocator(r.op, continuation_fingerprint(r.proof))
        self.input = dict(schema='uif.foo-protected-publish-probe-input/1',
            publisher_enrollment_sha256='7'*64, operation=r.op,
            continuation_sha256=self.locator.continuation_sha256,
            continuation=continuation_document(r.proof))
        self.records = {}
        self.claim = Mock(return_value=r.proof.claim)
        self.trigger = Mock(side_effect=self.trigger_probe)
        self.lost_reply = False
        self.no_receipt = False
        self.source = Mock(side_effect=self.read_source)
        def protected(path):
            if path.parent == r.path:
                return json.loads(path.read_text())
            if path.parent == Path('/synthetic/input'):
                return json.loads(wire(self.input))
            if path in self.records:
                return self.records[path]
            raise FileNotFoundError(path)
        for mod in ('stokowski_foo_independent_probe_owner', 'stokowski_foo_deployment_owner_originals'):
            self.enterContext(patch('uif.'+mod+'.protected_record', side_effect=protected))
        self.enterContext(patch('uif.stokowski_foo_install_execution.bind_foo_probe_publish_client',
                               return_value=self.trigger))
        self.enterContext(patch('uif.stokowski_foo_production_readbacks.bind_foo_live_destination_observer',
            return_value=lambda d:(r.active.process,r.active.argv_sha256,r.active.entry_sha256)))
        self.enterContext(patch('uif.stokowski_foo_production_readbacks.bind_foo_systemd_active_deployment',
                               return_value=w.verify))
        r.ports = replace(r.ports, observe_activation_original=lambda i: r.target if r.active == r.target else None)
        real_install = bind_foo_normal_install_handoff(enrollment_sha256='f'*64, ports=r.ports)
        # Use the actual dynamic binder result, substituting only host enrollment.
        with patch('uif.stokowski_foo_install_owner_ports.bind_enrolled_publish_installer',
                   return_value=real_install):
            from uif.stokowski_foo_install_owner_ports import ProtectedInstallOriginals
            install = bind_dynamic_publish_installer(
                inputs=ReleaseInputs(r.path/'apply_foo_dynamic_release.py','1'*64,r.path/'bundle','2'*64,r.path/'baseline','3'*64),
                verify_release_inputs=lambda *a:True, originals=ProtectedInstallOriginals(r.path),
                fence=Mock(), read_current=lambda l:r.proof, observe_active=lambda:r.active)
        self.execute = bind_foo_install_execution(install=install, input_root=Path('/synthetic/input'),
            publisher_enrollment_sha256='7'*64, install_root=r.path, probe_root=Path('/synthetic/probe'),
            install_enrollment_sha256='f'*64, probe_enrollment_sha256='d'*64,
            profile_path=Path('/synthetic/site'), profile_sha256='e'*64,
            destination=w.dest, evidence_root=w.paths[2], observe_current_claim=self.claim,
            observe_installed_source=self.source, observe_canonical=lambda p,o:r.canonical, clock=lambda:r.now)

    def read_source(self, destination):
        r, w = self.r, self.w
        row = json.loads((r.path/('install-'+r.op+'.json')).read_text())
        w.formation = row['formation']
        return InstalledSourceObservation(r.active.process, destination.repository,
            r.active.source_commit,r.active.release_sha256,r.active.entry_sha256,digest(row))

    def trigger_probe(self, locator):
        self.assertEqual(locator,self.locator)
        self.assertFalse(self.w.dest.selection_path.exists())
        # Independent probe owner output retained in its synthetic shelf.
        if not self.no_receipt:
            r,w = self.r,self.w
            row=json.loads((r.path/('install-'+r.op+'.json')).read_text())
            receipt=dict(schema='uif.foo-destination-install-receipt/1',formation=row['formation'],
                destination_unit=w.dest.unit,invocation_id=r.target.process.invocation,
                argv_sha256=r.target.argv_sha256,entry_sha256=r.target.entry_sha256)
            deployed=dict(installation_sha256=r.proof.installation_sha256,
                release_sha256=r.target.release_sha256,source_commit=r.target.source_commit,
                verification_sha256=digest(receipt))
            pin=digest(deployed)
            probe=dict(schema='uif.native-issue-readback/1',issue_id=r.proof.candidate.binding.issue_id,
                candidate=r.proof.candidate.binding.candidate,source_commit=r.target.source_commit,
                outcome='passed',model_calls=0,live_effects=False,receipt_sha256='6'*64,deployment_sha256=pin)
            self.records[Path('/synthetic/probe')/('probe-'+pin+'.json')]=dict(
                schema='uif.foo-enrolled-probe-original/1',enrollment_sha256='d'*64,
                continuation_sha256=locator.continuation_sha256,deployment_sha256=pin,probe=probe)
        if self.lost_reply:
            raise TimeoutError('synthetic lost reply')

    def test_real_join_duplicate_notice_installs_and_triggers_once(self):
        first=self.execute(self.locator)
        self.assertEqual(self.execute(self.locator),first)
        self.assertEqual(self.r.installs,1)
        self.trigger.assert_called_once_with(self.locator)
        self.assertTrue(self.w.dest.selection_path.exists())

    def test_lost_probe_reply_reconciles_retained_original(self):
        self.lost_reply=True
        self.execute(self.locator)
        self.execute(self.locator)
        self.assertEqual(self.r.installs,1)
        self.trigger.assert_called_once()

    def test_unknown_probe_preserves_same_install_for_reconcile(self):
        self.lost_reply=self.no_receipt=True
        with self.assertRaises(OutcomeUnknown):self.execute(self.locator)
        self.assertFalse(self.w.dest.selection_path.exists())
        self.no_receipt=False
        self.execute(self.locator)
        self.assertEqual(self.r.installs,1)
        self.assertEqual(self.trigger.call_count,2)

    def test_stale_claim_and_substituted_proof_refuse_before_install(self):
        self.claim.return_value=None
        with self.assertRaises(Hold):self.execute(self.locator)
        self.claim.return_value=self.r.proof.claim
        wrong=replace(self.locator,continuation_sha256='0'*64)
        with self.assertRaises(Hold):self.execute(wrong)
        self.assertEqual(self.r.installs,0)
        self.trigger.assert_not_called()

    def test_wrong_installed_original_refuses_before_probe(self):
        self.source.side_effect=lambda d:replace(self.read_source(d),install_original_sha256='0'*64)
        with self.assertRaisesRegex(Hold,'execution_source'):self.execute(self.locator)
        self.trigger.assert_not_called()
        self.assertFalse(self.w.dest.selection_path.exists())

    def test_expired_claim_refuses(self):
        self.r.now=self.r.proof.claim.lease.expires_at
        with self.assertRaises(Hold):self.execute(self.locator)
        self.assertEqual(self.r.installs,0)

    def test_lost_install_reply_reconciles_without_second_activation(self):
        self.r.lose_activation_response=True
        with self.assertRaises(OutcomeUnknown):self.execute(self.locator)
        self.trigger.assert_not_called()
        self.assertFalse(self.w.dest.selection_path.exists())
        self.execute(self.locator)
        self.assertEqual(self.r.installs,1)
        self.trigger.assert_called_once()

    def test_source_claim_change_before_probe_refuses(self):
        def changed(destination):
            source=self.read_source(destination)
            self.claim.return_value=None
            return source
        self.source.side_effect=changed
        with self.assertRaises(Hold):self.execute(self.locator)
        self.trigger.assert_not_called()

    def test_malformed_probe_original_is_not_retriggered(self):
        original=self.trigger.side_effect
        def corrupt(locator):
            original(locator)
            next(iter(self.records.values()))['enrollment_sha256']='f'*64
        self.trigger.side_effect=corrupt
        with self.assertRaises(Hold):self.execute(self.locator)
        with self.assertRaises(Hold):self.execute(self.locator)
        self.trigger.assert_called_once()
        self.assertEqual(self.r.installs,1)
