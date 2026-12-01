from pathlib import Path
from threading import Event
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_role_launch as launch
from uif.stokowski_cloudflare.ordinary_role_assembly import EnrolledAssembly


def native_assembly(role='native', guarded=False):
    peers = (('workspace', 983), ('workspace-read', 983), ('review-read', 883),
             ('control-read', 983))
    if guarded:
        peers += (('guard-source', 879),)
    return EnrolledAssembly(role, 1000, 1000, 'a' * 64, 'b' * 64, (),
        'uif.ordinary-role-assembly/4' if guarded else 'uif.ordinary-role-assembly/3', peers)


class RoleLaunchTest(unittest.TestCase):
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
