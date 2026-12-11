from pathlib import Path
from dataclasses import replace
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_foo_native_host_binding as native_host
from uif.stokowski_cloudflare import ordinary_foo_native_pool as native_pool
from uif.stokowski_cloudflare import ordinary_foo_native_site as site
from uif.stokowski_cloudflare import ordinary_foo_reviewer_host_binding as reviewer_host
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint
from uif.stokowski_cloudflare.remote_authority import AccessTransport


class FooNativeSiteTest(unittest.TestCase):
    def test_build_installs_live_broker_and_returns_fixed_role_inputs(self):
        material = site.FooNativeMaterial(
            release_binding_sha256='1' * 64, installation_sha256='2' * 64,
            native_uid=1000, control_uid=983, projects=('UIF',),
            workspace_roots={'UIF': Path('/work/uif')}, journal_root=Path('/journal'),
            control_workspace_endpoint=OwnerEndpoint(Path('/run/control-workspace.sock'), 983))
        sources = site.FooNativeSources(Mock(), Mock(), Mock())
        broker = Mock(observe_native_scope=Mock(), observe_authority_issue=Mock(),
                      observe_source=Mock())
        composition = Mock()
        composition.install_ordinary_native_broker.return_value = broker
        result = site.build_native_inputs(material=material, sources=sources,
                                          composition=composition)
        self.assertEqual(set(result), {'evidence', 'journal_root', 'workspace_roots', 'projects',
                                       'evidence_ingress', 'settlement_wake'})
        composition.install_ordinary_native_broker.assert_called_once()
        self.assertEqual(result['projects'], ('UIF',))
        self.assertTrue(callable(result['evidence_ingress']))
        broker.install_raw_candidate_batch.assert_not_called()
        self.assertIsNone(result['settlement_wake'])

        composition.remote.transport = AccessTransport.__new__(AccessTransport)
        composition.installation.return_value = {'coordinator_epoch': 7}
        with patch.object(site, 'bind_native_control_evidence_ingress') as bind_ingress:
            site.build_native_inputs(material=replace(material, candidate_batch=True),
                                     sources=sources, composition=composition)
        self.assertIs(bind_ingress.call_args.kwargs['observe_raw_candidates'],
                      broker.observe_raw_ordinary_candidates)
        self.assertEqual(broker.install_raw_candidate_batch.call_args.kwargs, {
            'installation_sha256': material.installation_sha256, 'coordinator_epoch': 7})

    def test_selected_site_supplies_record_and_only_the_enrolled_source_observer(self):
        pin = 'a' * 64
        reference = {'path': '/private/shared-normal.json', 'sha256': pin}
        assembly, composition = Mock(schema='uif.ordinary-role-assembly/3'), Mock()
        sources = site.FooNativeSources(Mock(), Mock(), Mock())
        material, evidence_ingress = Mock(), Mock()
        for config in ({}, {'normal_workspace': reference}):
            with (self.subTest(config=config),
                  patch.object(native_host, '_config', return_value=config),
                  patch.object(native_host, 'load_native_host_binding',
                               return_value=(material, sources)) as load,
                  patch.object(site, 'build_native_inputs',
                               return_value={'evidence_ingress': evidence_ingress})):
                result = site.get_inputs(assembly=assembly, stop=Mock(), composition=composition)
                load.assert_called_once_with(assembly=assembly, config=config)
                self.assertIs(result['evidence_ingress'], evidence_ingress)
                if config:
                    self.assertEqual(result['normal_workspace'],
                                     (Path(reference['path']), pin, sources.observe_source))
                else:
                    self.assertNotIn('normal_workspace', result)

    def test_selected_site_rejects_malformed_reference_before_assembling_broker(self):
        for record in (None, {'path': 'relative.json', 'sha256': 'a' * 64},
                       {'path': '/private/shared.json', 'sha256': 'a' * 64, 'source': 'injected'},
                       {'path': '/private/shared.json', 'sha256': 'wrong'}):
            with (self.subTest(record=record),
                  patch.object(native_host, '_config', return_value={'normal_workspace': record}),
                  patch.object(native_host, 'load_native_host_binding') as load):
                with self.assertRaises((Hold, ValueError)):
                    site.get_inputs(assembly=Mock(), stop=Mock(), composition=Mock())
                load.assert_not_called()

    def test_rejects_other_historical_packet_before_exposing_any_signal(self):
        root = reviewer_host._HISTORICAL_ROOT
        config = {'historical_review_bootstrap': {
            'native_input': '/protected/different-original.json',
            'control_proof': str(root / 'control-verified-proof.json'),
            'lease': str(root / 'native-historical-lease.json'),
            'request': str(root / 'reviewer-verified-intent.json'),
            'assignment': '/protected/assignment.json',
            'first_guarded_sha256': 'f'*64}}
        with (patch.object(native_host, '_config', return_value=config),
              patch.object(native_host, 'load_native_host_binding', return_value=(Mock(),Mock())),
              patch.object(site, 'build_native_inputs', return_value={}),
              patch.object(native_pool, 'bind_foo_native_pool', return_value=('a' * 64, Mock(), Mock())),
              patch.object(reviewer_host, 'read_foo_historical_review_packet') as read_packet):
            with self.assertRaisesRegex(Hold,'ordinary_foo_native_historical_packet_path'):
                site.get_inputs(assembly=Mock(schema='uif.ordinary-role-assembly/5'),
                                stop=Mock(), composition=Mock())
        read_packet.assert_not_called()

    def test_schema_six_binds_the_existing_pool_before_settlement_wake(self):
        material = Mock(projects=('UIF',), installation_sha256='a' * 64)
        config = {'review_pool': {}}
        pool = ('b' * 64, Mock(), Mock())
        with (patch.object(native_host, '_config', return_value=config),
              patch.object(native_host, 'load_native_host_binding', return_value=(material, Mock())),
              patch.object(site, 'build_native_inputs', return_value={}) as build,
              patch.object(native_pool, 'bind_foo_native_pool', return_value=pool) as bind):
            result = site.get_inputs(assembly=Mock(schema='uif.ordinary-role-assembly/6'),
                                     stop=Mock(), composition=Mock())

        self.assertEqual(result['review_pool'], pool)
        bind.assert_called_once_with(config=config['review_pool'],
                                     composition=build.call_args.kwargs['composition'],
                                     projects=material.projects)
