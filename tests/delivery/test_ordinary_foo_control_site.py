from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from uif.effect_authority import AuthorityIdentity
from uif.stokowski_cloudflare import ordinary_foo_control_site as site
from uif.stokowski_cloudflare.ordinary_control_inputs import ApprovedPolicyHead
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.ordinary_review_journal import ReviewCustody


class FooControlSiteTest(unittest.TestCase):
    def setUp(self):
        self.installation = '1' * 64
        self.native = AuthorityIdentity('authority', '2' * 64, '3' * 64, 'native')
        self.control = AuthorityIdentity('authority', '2' * 64, '3' * 64, 'control')
        self.material = site.FooControlMaterial(
            release_binding_sha256='4' * 64, installation_sha256=self.installation,
            coordinator_epoch=7, native_uid=1000, control_uid=1001,
            identity=self.native, control_identity=self.control,
            authority_origin='https://uif-shared-authority.uif-black-brook-8df3.workers.dev',
            credential_file=Path('/run/credentials/uif-control.service/authority-access.json'),
            systemd_credential_unit='uif-control.service',
            workspace_roots={'UIF': Path('/private/uif')},
            native_prepare_endpoint=OwnerEndpoint(Path('/run/uif/workspace.sock'), 1000),
            native_workspace_endpoint=OwnerEndpoint(Path('/run/uif/workspace-read.sock'), 1000),
            native_completion_endpoint=OwnerEndpoint(Path('/run/uif/control-read.sock'), 1000),
            reviewer_verdict_endpoint=OwnerEndpoint(Path('/run/uif/verdict-read.sock'), 1002),
            writer_endpoint=OwnerEndpoint(Path('/run/uif/assignment.sock'), 0),
            writer_journal_root=Path('/private/control/writer-journal'),
            decision_root=Path('/private/control/decision'), completion_root=Path('/private/control/completion'),
            standing_policy_snapshot=Path('/protected/control/standing.json'),
            baseline=ApprovedPolicyHead(self.installation, 1, '5' * 64), projects=('UIF',),
            custody=ReviewCustody(Path('/private/reviewer'), self.native, 1002, 1000))
        self.sources = site.FooControlSources(Mock(), Mock(), Mock())

    def test_composes_real_completion_and_recovery_from_typed_sources(self):
        completion, reconcile, read, result, verdict, recover = Mock(), Mock(), Mock(), Mock(), Mock(), Mock()
        sources = replace(self.sources, resolve_approved=Mock(), prepare_candidate=Mock(),
                          prepare_candidates=Mock())
        with patch.object(site, 'bind_control_approved_plan_completion_ingress', return_value=completion) as bind_completion, \
             patch.object(site, 'bind_completion_reconciliation', return_value=reconcile), \
             patch.object(site, 'bind_native_completion_page_client', return_value=read), \
             patch.object(site, 'bind_native_completion_result_client', return_value=result) as result_client, \
             patch.object(site, 'bind_reviewer_verdict_read_client', return_value=verdict) as reader, \
             patch.object(site, 'bind_control_completion_recovery', return_value=recover):
            binding = site.build_control_binding(material=self.material, sources=sources)
        self.assertIs(binding.completion_ingress, completion)
        self.assertIsNot(binding.recovery_tick, recover)
        self.assertTrue(hasattr(binding.recovery_tick, 'wake_event'))
        self.assertIs(binding.prepare_candidates, sources.prepare_candidates)
        self.assertIsInstance(binding.transport, site.AccessTransport)
        self.assertEqual(binding.transport.host, 'uif-shared-authority.uif-black-brook-8df3.workers.dev')
        self.assertEqual(bind_completion.call_args.kwargs['control_uid'], 1001)
        self.assertEqual(bind_completion.call_args.kwargs['native_uid'], 1000)
        self.assertTrue(callable(bind_completion.call_args.kwargs['read_approved']))
        self.assertEqual(bind_completion.call_args.kwargs['projects'], ('UIF',))
        self.assertEqual(reader.call_args.kwargs['endpoint'], self.material.reviewer_verdict_endpoint)
        self.assertEqual(reader.call_args.kwargs['control_uid'], 1001)
        self.assertEqual(result_client.call_args.kwargs['endpoint'], self.material.native_completion_endpoint)

    def test_sources_cannot_be_replaced_by_status_data(self):
        with self.assertRaisesRegex(Exception, 'site_sources'):
            site.FooControlSources({}, Mock(), Mock())

    def test_optional_native_completion_wake_is_directional_and_review_wake_is_enqueued(self):
        ready = OwnerEndpoint(Path('/run/uif/native-completion-ready.sock'), 1000)
        material = replace(self.material, native_completion_ready_endpoint=ready)
        completion, reconcile, read, result, verdict, recover = (Mock() for _ in range(6))
        completion_port, review_ingress = Mock(), Mock()
        with patch.object(site, 'bind_control_approved_plan_completion_ingress', return_value=completion), \
             patch.object(site, 'bind_completion_reconciliation', return_value=reconcile) as bind_reconcile, \
             patch.object(site, 'bind_native_completion_page_client', return_value=read), \
             patch.object(site, 'bind_native_completion_result_client', return_value=result), \
             patch.object(site, 'bind_reviewer_verdict_read_client', return_value=verdict), \
             patch.object(site, 'bind_control_completion_recovery', return_value=recover), \
             patch.object(site, 'settlement_wake_port', return_value=completion_port) as wake_port, \
             patch.object(site, 'settlement_wake_ingress', return_value=review_ingress) as wake_ingress:
            binding = site.build_control_binding(material=material, sources=self.sources)
        wake_port.assert_called_once_with(endpoint=ready,
            release_sha256=material.release_binding_sha256, kind=site.CONTROL_OUTCOME_WAKE)
        wake_ingress.assert_called_once()
        self.assertEqual(wake_ingress.call_args.kwargs['kind'], site.REVIEWER_DECISION_WAKE)
        self.assertEqual(wake_ingress.call_args.kwargs['sender_uid'], material.reviewer_verdict_endpoint.uid)
        self.assertIs(binding.review_ready_ingress, review_ingress)
        signal = Mock()
        bind_reconcile.call_args.kwargs['on_retained_completion'](Mock(signal=signal))
        completion_port.assert_called_once_with(signal)

    def test_control_never_opens_the_reviewer_private_journal(self):
        """Only the reviewer verdict socket may cross the custody boundary."""
        with patch('uif.stokowski_cloudflare.ordinary_review_journal.observe_review_verdict') as direct, \
             patch.object(site, 'bind_control_approved_plan_completion_ingress'), \
             patch.object(site, 'bind_completion_reconciliation'), \
             patch.object(site, 'bind_native_completion_page_client'), \
             patch.object(site, 'bind_native_completion_result_client'), \
             patch.object(site, 'bind_reviewer_verdict_read_client'), \
             patch.object(site, 'bind_control_completion_recovery'):
            site.build_control_binding(material=self.material, sources=self.sources)
        direct.assert_not_called()

    def test_startup_preflight_reads_authenticated_status_and_empty_snapshot(self):
        transport = Mock()
        transport.request.return_value = {
            'authority_id': 'authority', 'deployment_sha256': '2' * 64,
            'policy_sha256': '3' * 64, 'session_id': 'control', 'role': 'control',
            'installation_sha256': self.installation, 'commissioned_sha256': self.installation,
            'coordinator_epoch': 7, 'stopped': False,
        }
        head = ApprovedPolicyHead(self.installation, 1, '5' * 64)
        with patch.object(site, '_transport', return_value=transport), \
             patch.object(site, 'bind_standing_policy_snapshot', return_value=lambda: (head, {'entries': []})), \
             patch.object(site.os, 'getuid', return_value=1001), \
             patch.object(site.os, 'geteuid', return_value=1001):
            result = site.verify_control_startup(self.material)
        self.assertEqual(result['approved_entries'], 0)
        transport.request.assert_called_once_with('/v1/status')
