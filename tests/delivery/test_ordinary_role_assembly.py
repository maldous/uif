from contextlib import contextmanager
from pathlib import Path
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
