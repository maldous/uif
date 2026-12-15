from dataclasses import replace
import io
import logging
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_role_launch as launch
from uif.stokowski_cloudflare.ordinary_completion_recovery import CompletionRecoveryPage
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly
import test_ordinary_review_evidence as review_evidence


def native_assembly(role='native', guarded=False):
    peers = (('workspace', 983), ('workspace-read', 983), ('review-read', 883),
             ('control-read', 983))
    if guarded:
        peers += (('guard-source', 879),)
    return EnrolledAssembly(role, 1000, 1000, 'a' * 64, 'b' * 64, (),
        'uif.ordinary-role-assembly/4' if guarded else 'uif.ordinary-role-assembly/3', peers)


class RoleLaunchTest(unittest.TestCase):
    def test_control_observation_logger_is_info_visible_and_idempotent(self):
        logger = logging.getLogger(launch._OBSERVATION_LOGGER)
        before_handlers, before_level, before_propagate = list(logger.handlers), logger.level, logger.propagate
        before_marker = getattr(logger, launch._CONTROL_HANDLER, None)
        try:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
            if hasattr(logger, launch._CONTROL_HANDLER):
                delattr(logger, launch._CONTROL_HANDLER)
            output = io.StringIO()
            with patch.object(launch.sys, 'stderr', output):
                configured = launch._enable_control_observation_logging()
                again = launch._enable_control_observation_logging()
                configured.info('{"event":"control-observation"}')
            self.assertIs(configured, logger)
            self.assertIs(again, logger)
            self.assertEqual(configured.level, logging.INFO)
            self.assertFalse(configured.propagate)
            self.assertEqual(len(configured.handlers), 1)
            self.assertEqual(output.getvalue(), '{"event":"control-observation"}\n')
        finally:
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
            logger.handlers[:] = before_handlers
            logger.setLevel(before_level)
            logger.propagate = before_propagate
            if before_marker is None:
                if hasattr(logger, launch._CONTROL_HANDLER):
                    delattr(logger, launch._CONTROL_HANDLER)
            else:
                setattr(logger, launch._CONTROL_HANDLER, before_marker)

    def test_control_role_enables_only_its_observation_logger(self):
        def drive(**binding):
            self.assertEqual(binding['on_bound'].__name__, 'on_bound')

        with (patch.object(launch, 'drive_enrolled_role', side_effect=drive),
              patch.object(launch, '_enable_control_observation_logging') as enable):
            launch.run_role(role='control', manifest='/protected/assembly.json',
                            manifest_sha256='a' * 64, site='/protected/role_site.py',
                            site_sha256='b' * 64, recovery_interval=15, stop=Event())
        enable.assert_called_once_with()

    def test_role_reports_driver_failure_without_exception_payload(self):
        def drive(**binding):
            binding['on_failure']('workspace', 'ValueError')

        with (patch.object(launch, 'drive_enrolled_role', side_effect=drive),
              patch.object(launch, '_report') as report):
            launch.run_role(role='native', manifest='/protected/assembly.json',
                            manifest_sha256='a' * 64, site='/protected/role_site.py',
                            site_sha256='b' * 64, recovery_interval=15, stop=Event())
        report.assert_called_once_with(event='listener_failed', role='native', lane='workspace',
                                       exception_type='ValueError')

    def test_native_mounts_distinct_readers_and_skips_paused_root(self):
        roots = {'UIF': Path('/private/uif'), 'OffMenu': Path('/private/offmenu'),
                 'CIX': Path('/private/cix')}
        with (patch.object(launch, 'bind_evidenced_workspace') as prepare,
              patch.object(launch, 'bind_evidenced_native_workspace_read') as observe,
              patch.object(launch, 'bind_native_completion_recovery_source') as read,
              patch.object(launch, 'bind_native_completion_page_ingress',
                           side_effect=[Mock(), Mock()]) as ingress):
            ports, tick = launch.build_native_role_ports(
                assembly=native_assembly(), evidence=Mock(), journal_root=Path('/private/journal'),
                workspace_roots=roots, projects=('UIF', 'OffMenu'), composition=Mock(),
                read_current=Mock())
        self.assertEqual(set(ports), {'workspace', 'workspace-read', 'review-read', 'control-read'})
        self.assertIsNone(tick)
        self.assertEqual(set(prepare.call_args.kwargs['workspace_roots']), {'UIF', 'OffMenu'})
        self.assertEqual(observe.call_args.kwargs['workspace_roots'],
                         prepare.call_args.kwargs['workspace_roots'])
        self.assertEqual([call.kwargs['owner_uid'] for call in ingress.call_args_list], [883, 983])
        self.assertTrue(all(call.kwargs['read_native'] is read.return_value
                            for call in ingress.call_args_list))

    def test_native_mounts_pinned_normal_workspace_pair_only(self):
        from uif import stokowski_foo_normal_owner_configuration as normal
        from uif.stokowski_cloudflare.ordinary_admission_evidence import OrdinaryAdmissionEvidence

        roots = {'UIF': Path('/private/uif'), 'CIX': Path('/private/cix')}
        evidence = OrdinaryAdmissionEvidence(authorization=Mock(), observe_issue=Mock(),
                                             observe_source=Mock(), observe_workspace=Mock())
        path, pin, source = Path('/private/site.json'), 'f' * 64, Mock()
        prepare, observe, review, control = Mock(), Mock(), Mock(), Mock()
        assembly, ingress = native_assembly(), Mock()
        with (patch.object(normal, 'read_foo_normal_owner_configuration') as config,
              patch.object(normal, 'build_foo_configured_native_workspace',
                           return_value={'workspace': prepare, 'workspace-read': observe}) as mount,
              patch.object(evidence, 'workspace_for_mount') as fallback,
              patch.object(launch, 'bind_evidenced_workspace') as incumbent,
              patch.object(launch, 'bind_native_completion_recovery_source'),
              patch.object(launch, 'bind_native_completion_page_ingress',
                           side_effect=[review, control])):
            ports, tick = launch.build_native_role_ports(
                assembly=assembly, evidence=evidence, journal_root=Path('/private/journal'),
                workspace_roots=roots, projects=('UIF',), composition=Mock(), read_current=Mock(),
                evidence_ingress=ingress, normal_workspace=(path, pin, source))
            config.assert_called_once_with(path, pin)
            bound = mount.call_args.kwargs
            self.assertIs(bound['config'], config.return_value)
            self.assertIs(bound['assembly'], assembly)
            self.assertIs(bound['observe_source'], source)
            self.assertIs(bound['evidence_ingress'], ingress)
            self.assertIs(bound['ordinary_resolve']('ordinary'), fallback.return_value)
            fallback.assert_called_once_with('ordinary', {'UIF': roots['UIF']})
            incumbent.assert_not_called()
        self.assertEqual(ports, {'workspace': prepare, 'workspace-read': observe,
                                 'review-read': review, 'control-read': control})
        self.assertIsNone(tick)

    def test_native_normal_workspace_rejects_untyped_evidence(self):
        with self.assertRaisesRegex(Hold, 'ordinary_native_normal_workspace_binding'):
            launch.build_native_role_ports(
                assembly=native_assembly(), evidence=Mock(), journal_root=Path('/private/journal'),
                workspace_roots={'UIF': Path('/private/uif')}, projects=('UIF',),
                composition=Mock(), normal_workspace=(Path('/private/site.json'), 'f' * 64, Mock()))

    def test_guarded_native_mounts_result_only_controller_source(self):
        roots = {'UIF': Path('/private/uif'), 'OffMenu': Path('/private/offmenu')}
        composition, result = Mock(), Mock()
        composition.resolve_current_ordinary_result = result
        with (patch.object(launch, 'bind_evidenced_workspace'),
              patch.object(launch, 'bind_evidenced_native_workspace_read'),
              patch.object(launch, 'bind_live_native_completion_source'),
              patch.object(launch, 'bind_native_completion_page_ingress', side_effect=[Mock(), Mock()]),
              patch.object(launch, 'bind_native_completion_result_ingress', return_value=Mock()) as guard):
            ports, _ = launch.build_native_role_ports(
                assembly=native_assembly(guarded=True), evidence=Mock(),
                journal_root=Path('/private/journal'), workspace_roots=roots,
                projects=('UIF', 'OffMenu'), composition=composition)
        self.assertEqual(set(ports), {'workspace', 'workspace-read', 'review-read', 'control-read',
                                      'guard-source'})
        self.assertEqual(guard.call_args.kwargs['owner_uid'], 879)
        self.assertIs(guard.call_args.kwargs['read_result'], result)

    def test_guarded_native_rejects_an_unenrolled_guard_identity(self):
        assembly = EnrolledAssembly('native', 1000, 1000, 'a'*64, 'b'*64, (),
            'uif.ordinary-role-assembly/4', (('workspace',983), ('workspace-read',983),
            ('review-read',883), ('control-read',983), ('guard-source',878)))
        with self.assertRaisesRegex(Hold, 'ordinary_native_guard_source'):
            launch.build_native_role_ports(assembly=assembly, evidence=Mock(),
                journal_root=Path('/private/journal'), workspace_roots={'UIF':Path('/private/uif')},
                projects=('UIF',), composition=Mock())

    def test_historical_input_never_replaces_normal_pages_or_pool(self):
        example = review_evidence.OrdinaryReviewEvidenceTest()
        example.setUp()
        historical = example.signal
        normal = replace(historical, attempt_id='normal-original')
        normal_result = Mock(side_effect=lambda notice: 'normal' if notice == normal else None)
        normal_page = Mock(return_value=CompletionRecoveryPage((normal,)))
        historical_page = Mock(return_value=CompletionRecoveryPage((historical,)))
        historical_result, historical_prepare = Mock(return_value='historical'), Mock()
        active_preparation = Mock()
        assembly = EnrolledAssembly('native', 1000, 1000, 'a'*64, 'b'*64, (),
            'uif.ordinary-role-assembly/5', (*native_assembly(guarded=True).peer_uids, ('review-pool', 879)))
        profile = 'f'*64
        with (patch.object(launch, 'bind_evidenced_workspace'),
              patch.object(launch, 'bind_evidenced_native_workspace_read'),
              patch.object(launch, 'bind_live_native_completion_source', return_value=normal_page),
              patch.object(launch, 'bind_native_completion_page_ingress') as ingress,
              patch.object(launch, 'bind_native_completion_result_ingress'),
              patch.object(launch, 'bind_native_pool_review_ingress') as pool):
            launch.build_native_role_ports(
                assembly=assembly, evidence=Mock(), journal_root=Path('/private/journal'),
                workspace_roots={'UIF':Path('/private/uif')}, projects=('UIF',),
                composition=Mock(prepare_current_ordinary_review=active_preparation),
                read_result=normal_result, review_pool=(profile, Mock(), Mock()),
                historical_review={'signal':historical,'read_native':historical_page,
                    'read_result':historical_result,'prepare':historical_prepare,'profile_sha256':profile})
        page, read = (ingress.call_args.kwargs[key] for key in ('read_native','read_result'))
        self.assertEqual(page(2).items, (normal,historical))
        full = page(1)
        self.assertEqual(full.items, (normal,))
        self.assertEqual(page(1,full.next_cursor).items, (historical,))
        historical_page.side_effect = Hold('stale historical custody')
        self.assertEqual(page(2), CompletionRecoveryPage((normal,), None, 1))
        self.assertEqual(read(normal), 'normal')
        historical_result.assert_not_called()
        self.assertEqual(read(historical), 'historical')
        prepare = pool.call_args.kwargs['prepare']
        normal_request, historical_request = Mock(signal=normal), Mock(signal=historical)
        prepare(normal_request)
        prepare(historical_request)
        active_preparation.assert_called_once_with(normal, normal_request)
        historical_prepare.assert_called_once_with(historical_request)

    def test_wrong_role_is_rejected_before_loading_site_code(self):
        def drive(**binding):
            binding['make_ports'](native_assembly('control'))

        with (patch.object(launch, 'drive_enrolled_role', side_effect=drive),
              patch.object(launch, '_load_site_inputs') as load):
            with self.assertRaisesRegex(Hold, 'ordinary_role_launch_manifest_role'):
                launch.run_role(role='native', manifest='/protected/assembly.json',
                                manifest_sha256='a' * 64, site='/protected/role_site.py',
                                site_sha256='b' * 64, recovery_interval=15, stop=Event())
        load.assert_not_called()
