from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uif.handoff_store import Hold
from uif import stokowski_foo_retirement_closure as closure


class FooRetirementClosureTest(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.proc = self.folder / 'proc' / '123'
        self.proc.mkdir(parents=True)
        (self.proc / 'root').symlink_to('/')
        self.source = self.folder / 'installed'
        self.source.mkdir()
        self.pin = 'a' * 64
        self.socket = Path('/run/selected-authority/native.sock')
        self.enterContext(patch.object(closure, '_protected_ancestors'))
        self.enterContext(patch.object(closure, '_root_protected',
            side_effect=lambda info: info.st_uid == os.geteuid() and not info.st_mode & 0o022))

    def write_entry(self, name, contents, command=None):
        path = self.source / name
        path.write_bytes(contents)
        path.chmod(0o644)
        argv = command or [b'/usr/bin/python3.12', b'-I', b'-S', b'-B', os.fsencode(path)]
        (self.proc / 'cmdline').write_bytes(b'\0'.join(argv) + b'\0')
        return path

    def verify(self, role, paths):
        members = {str(path): sha256(path.read_bytes()).hexdigest() for path in paths}
        return closure.verify_retirement_closure(role=role, proc=self.proc, members=members,
            native_pin=self.pin, native_socket=self.socket)

    def modules(self, role):
        package = self.source / 'uif'
        paths = [package / name for name in (closure._FENCE_MODULE, *closure._ROLE_MODULES[role])]
        for path in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'pass\n')
            path.chmod(0o644)
        return paths

    def test_authority_requires_launched_receiver_and_relative_engine_files(self):
        entry = self.write_entry('receiver.py', b'pass\n')
        bridge, authority = self.source / 'engine-bridge.mjs', self.source / 'authority.mjs'
        bridge.write_bytes(b'// bridge\n')
        authority.write_bytes(b'// authority\n')
        bridge.chmod(0o644)
        authority.chmod(0o644)
        self.assertTrue(self.verify('candidate', [entry, bridge, authority]))
        with self.assertRaisesRegex(Hold, 'closure_entry'):
            self.verify('standby', [entry, bridge])

    def test_native_checks_both_literal_pins_and_local_socket(self):
        launch = f'''import os
import os as _ordinary_role_os
os.environ['UIF_FOO_NATIVE_CONFIG_SHA256'] = '{self.pin}'
_ordinary_role_os.environ['UIF_FOO_NATIVE_CONFIG_SHA256'] = '{self.pin}'
install(expected_local_socket=({str(self.socket)!r}, 0, 0))
'''.encode()
        modules = self.modules('native')
        self.assertTrue(self.verify('native', [self.write_entry('launch.py', launch), *modules]))
        for old, new, expected in (
                (b'_ordinary_role_os.environ', b'os.environ', 'native_pin'),
                (os.fsencode(self.socket), b'/run/other/native.sock', 'native_socket'),
                (b', 0, 0', b', False, 0', 'native_socket')):
            with self.subTest(expected=expected), self.assertRaisesRegex(Hold, expected):
                self.verify('native', [self.write_entry('launch.py', launch.replace(old, new)), *modules])

    def test_rejects_unapproved_contents_unsafe_mode_and_different_namespace_inode(self):
        entry = self.write_entry('control.py', b'pass\n')
        modules = self.modules('control')
        with self.assertRaisesRegex(Hold, 'closure_digest'):
            members = {str(path): sha256(path.read_bytes()).hexdigest() for path in modules}
            closure.verify_retirement_closure(role='control', proc=self.proc,
                members=members | {str(entry): 'b' * 64}, native_pin=None, native_socket=None)
        entry.chmod(0o666)
        with self.assertRaisesRegex(Hold, 'closure_member'):
            self.verify('control', [entry, *modules])
        entry.chmod(0o644)
        alternate = self.folder / 'alternate'
        impostor = alternate / entry.relative_to('/')
        impostor.parent.mkdir(parents=True)
        impostor.write_bytes(entry.read_bytes())
        (self.proc / 'root').unlink()
        (self.proc / 'root').symlink_to(alternate)
        with self.assertRaisesRegex(Hold, 'closure_namespace'):
            self.verify('control', [entry, *modules])

    def test_python_roles_reject_entry_and_fence_without_their_effect_modules(self):
        entry = self.write_entry('launch.py', b'pass\n')
        for role in ('control', 'native', 'publisher', 'source'):
            with self.subTest(role=role):
                with self.assertRaisesRegex(Hold, 'closure_package'):
                    self.verify(role, [entry])
                modules = self.modules(role)
                with self.assertRaisesRegex(Hold, 'closure_entry'):
                    self.verify(role, [entry, *modules[:-1]])

    def test_complete_closure_supports_512_members_and_refuses_513_before_reading(self):
        entry = self.write_entry('launch.py', b'pass\n')
        paths = [entry, *self.modules('control')]
        paths.extend(self.source / f'dependency_{index}.py' for index in range(512 - len(paths)))
        members = {str(path): self.pin for path in paths}
        options = dict(role='control', proc=self.proc, native_pin=None, native_socket=None)
        with patch.object(closure, '_read_member', return_value=b'pass\n') as read:
            self.assertTrue(closure.verify_retirement_closure(**options, members=members))
            self.assertEqual(read.call_count, 512)
            read.reset_mock()
            with self.assertRaisesRegex(Hold, 'closure_binding'):
                closure.verify_retirement_closure(**options, members=members | {'/extra.py': self.pin})
            read.assert_not_called()

    def test_does_not_treat_command_payload_as_a_python_entry(self):
        entry = self.write_entry('source.py', b'pass\n', [b'python3', b'-c', b'anything'])
        with self.assertRaises(Hold):
            self.verify('source', [entry])
