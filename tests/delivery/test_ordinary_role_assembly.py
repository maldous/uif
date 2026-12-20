from contextlib import contextmanager
from pathlib import Path
from threading import Event
import unittest
from unittest.mock import Mock, patch

from uif.handoff_store import Hold, digest
from uif.stokowski_cloudflare import ordinary_role_assembly as role


class RoleAssemblyTest(unittest.TestCase):
    def setUp(self):
        self.manifest = {'schema':'uif.ordinary-role-assembly/1','role':'reviewer',
            'uid':883,'gid':883,'release_sha256':'a'*64,'installation_sha256':'b'*64,
            'endpoints':{'review':'/run/fixture/review.sock',
                         'terminal-receipt':'/run/fixture/terminal.sock'}}
        self.path = Path('/etc/fixture/review.json')
        self.enterContext(patch.object(role.os,'getuid',return_value=883))
        self.enterContext(patch.object(role.os,'geteuid',return_value=883))
        self.enterContext(patch.object(role.os,'getegid',return_value=883))
        self.enterContext(patch.object(role,'protected_record',return_value=self.manifest))

    def test_actual_guarded_role_manifest_binds_only_exact_listener_names(self):
        loaded = role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.assertEqual(loaded.uid,883)
        self.assertEqual(tuple(dict(loaded.endpoints)),('review','terminal-receipt'))
        with self.assertRaisesRegex(Hold, 'assembly_pin'):
            role.load_enrolled_assembly(self.path, expected_sha256='f'*64)
        with patch.object(role.os,'geteuid',return_value=1000), self.assertRaisesRegex(Hold,'identity'):
            role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.manifest['endpoints']['terminal-receipt'] = self.manifest['endpoints']['review']
        with self.assertRaisesRegex(Hold,'endpoints'):
            role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))

    def test_activate_keeps_separate_listener_and_bounded_recovery_callback(self):
        loaded = role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        submitted, released = [], []

        @contextmanager
        def listener(*, endpoint, group_id):
            self.assertEqual((endpoint.uid,group_id),(883,883))
            submitted.append(endpoint.path)
            try:
                yield endpoint.path
            finally:
                released.append(endpoint.path)

        ports, tick = {name:Mock() for name,_ in loaded.endpoints}, Mock()
        with patch.object(role,'open_enrolled_listener',listener):
            with self.assertRaisesRegex(Hold,'ports'):
                with role.activate_enrolled_assembly(loaded,make_ports=lambda _:(ports,None)):
                    self.fail('missing owner recovery')
            self.assertEqual(submitted,[])
            with role.activate_enrolled_assembly(loaded,make_ports=lambda _:(ports,tick)) as (opened,recover):
                self.assertIs(opened['review'][1],ports['review'])
                self.assertEqual(len(submitted),2)
                self.assertIs(recover('next'),tick.return_value)
                tick.assert_called_once_with(limit=role.COMPLETION_READ_LIMIT,cursor='next')
        self.assertEqual(released,list(reversed(submitted)))

    def test_split_manifest_accepts_separate_reviewer_read_and_root_only_file_writer(self):
        self.manifest['schema'] = role._SPLIT_SCHEMA
        with self.assertRaisesRegex(Hold,'endpoints'):
            role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.manifest['endpoints']['verdict-read'] = '/run/fixture/verdict.sock'
        enrolled = role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.assertIn('verdict-read', dict(enrolled.endpoints))
        self.manifest.update(role='writer', endpoints={'assignment':'/run/fixture/assignment.sock'})
        with self.assertRaisesRegex(Hold,'identity'):
            role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.manifest.update(uid=0,gid=0)
        with patch.object(role.os,'getuid',return_value=0), \
             patch.object(role.os,'geteuid',return_value=0), \
             patch.object(role.os,'getegid',return_value=0):
            writer = role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
            with patch.object(role,'open_enrolled_listener') as opened:
                with self.assertRaisesRegex(Hold,'ports'):
                    with role.activate_enrolled_assembly(writer,make_ports=lambda _:({'assignment':Mock()},Mock())):
                        self.fail('file writer must not run an authority tick')
                opened.assert_not_called()

    def test_acl_manifest_passes_only_pinned_caller_for_each_listener(self):
        self.manifest['schema'] = role._ACL_SCHEMA
        self.manifest['endpoints'] = {
            'review':{'path':'/run/fixture/review.sock','peer_uid':1000},
            'terminal-receipt':{'path':'/run/fixture/terminal.sock','peer_uid':883},
            'verdict-read':{'path':'/run/fixture/verdict.sock','peer_uid':983},
        }
        loaded = role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.assertEqual(dict(loaded.peer_uids),
                         {'review':1000,'terminal-receipt':883,'verdict-read':983})
        calls = []

        @contextmanager
        def opened(*, endpoint, group_id, approved_peer_uid):
            calls.append((endpoint.path.name,group_id,approved_peer_uid))
            yield endpoint.path

        with patch.object(role,'open_enrolled_listener',opened):
            ports = {name:Mock() for name,_ in loaded.endpoints}
            with role.activate_enrolled_assembly(loaded,make_ports=lambda _:(ports,Mock())):
                pass
        self.assertEqual(calls,[('review.sock',883,1000),('terminal.sock',883,883),
                                ('verdict.sock',883,983)])
        self.manifest['endpoints']['verdict-read']['peer_uid'] = 883
        with self.assertRaisesRegex(Hold,'peer'):
            role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))

    def test_guard_schema_adds_native_only_result_source_listener(self):
        self.manifest.update(schema=role._GUARD_SCHEMA, role='native', uid=1000, gid=1000,
            endpoints={
                'workspace': {'path':'/run/fixture/workspace.sock','peer_uid':983},
                'workspace-read': {'path':'/run/fixture/workspace-read.sock','peer_uid':983},
                'review-read': {'path':'/run/fixture/review-read.sock','peer_uid':883},
                'control-read': {'path':'/run/fixture/control-read.sock','peer_uid':983},
                'guard-source': {'path':'/run/fixture/guard-source.sock','peer_uid':879},
            })
        with (patch.object(role.os, 'getuid', return_value=1000),
              patch.object(role.os, 'geteuid', return_value=1000),
              patch.object(role.os, 'getegid', return_value=1000)):
            loaded = role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.assertEqual(loaded.schema, role._GUARD_SCHEMA)
        self.assertEqual(dict(loaded.peer_uids)['guard-source'], 879)
        self.assertIn('guard-source', dict(loaded.endpoints))

    def test_settlement_wake_schema_requires_the_established_paired_role_uids(self):
        self.manifest.update(schema=role._SETTLEMENT_WAKE_SCHEMA, role='native', uid=1000, gid=1000,
            endpoints={
                'workspace': {'path':'/run/fixture/workspace.sock','peer_uid':983},
                'workspace-read': {'path':'/run/fixture/workspace-read.sock','peer_uid':983},
                'review-read': {'path':'/run/fixture/review-read.sock','peer_uid':883},
                'control-read': {'path':'/run/fixture/control-read.sock','peer_uid':983},
                'guard-source': {'path':'/run/fixture/guard-source.sock','peer_uid':879},
                'review-pool': {'path':'/run/fixture/review-pool.sock','peer_uid':879},
                'completion-ready': {'path':'/run/fixture/completion-ready.sock','peer_uid':983},
            })
        with (patch.object(role.os, 'getuid', return_value=1000),
              patch.object(role.os, 'geteuid', return_value=1000),
              patch.object(role.os, 'getegid', return_value=1000)):
            loaded = role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))
        self.assertEqual(dict(loaded.peer_uids)['completion-ready'], 983)
        self.manifest['endpoints']['completion-ready']['peer_uid'] = 882
        with (patch.object(role.os, 'getuid', return_value=1000),
              patch.object(role.os, 'geteuid', return_value=1000),
              patch.object(role.os, 'getegid', return_value=1000),
              self.assertRaisesRegex(Hold, 'assembly_peer')):
            role.load_enrolled_assembly(self.path, expected_sha256=digest(self.manifest))

    def test_schema_six_control_exposes_only_an_explicit_wake_event_to_recovery(self):
        assembly = role.EnrolledAssembly('control', 983, 975, 'a' * 64, 'b' * 64,
            (('admission', role.OwnerEndpoint(Path('/run/fixture/admission.sock'), 983)),
             ('completion', role.OwnerEndpoint(Path('/run/fixture/completion.sock'), 983)),
             ('review-ready', role.OwnerEndpoint(Path('/run/fixture/review-ready.sock'), 983))),
            role._SETTLEMENT_WAKE_SCHEMA,
            (('admission', 1000), ('completion', 1000), ('review-ready', 883)))
        event, tick = Event(), Mock()
        tick.wake_event = event
        ports = {name: Mock() for name, _ in assembly.endpoints}

        @contextmanager
        def listener(**_):
            yield None

        with (patch.object(role.os, 'getuid', return_value=983),
              patch.object(role.os, 'geteuid', return_value=983),
              patch.object(role.os, 'getegid', return_value=975),
              patch.object(role, 'open_enrolled_listener', side_effect=listener)):
            with role.activate_enrolled_assembly(assembly, make_ports=lambda _: (ports, tick)) as (_, recover):
                self.assertIs(recover.wake_event, event)
                recover('cursor')
                recover('cursor', wake_only=True)
        self.assertEqual(tick.call_args_list[0].kwargs,
                         {'limit': role.COMPLETION_READ_LIMIT, 'cursor': 'cursor'})
        self.assertEqual(tick.call_args_list[1].kwargs,
                         {'limit': role.COMPLETION_READ_LIMIT, 'cursor': 'cursor', 'wake_only': True})
        with (patch.object(role.os, 'getuid', return_value=983),
              patch.object(role.os, 'geteuid', return_value=983),
              patch.object(role.os, 'getegid', return_value=975),
              self.assertRaisesRegex(Hold, 'wake_event')):
            with role.activate_enrolled_assembly(assembly, make_ports=lambda _: (ports, Mock(spec=[]))):
                self.fail('schema six Control needs an explicit Event')
