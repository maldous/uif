from errno import EACCES, EPERM
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
import unittest

from uif.handoff_store import Hold
from uif.stokowski_cloudflare import ordinary_role_listener as mount
from uif.stokowski_cloudflare.ordinary_owner_transport import OwnerEndpoint, _peer_equals


class EnrolledListenerTest(unittest.TestCase):
    def test_wrong_process_uid_does_not_open_listener(self):
        with self.assertRaisesRegex(Hold, 'listener_identity'):
            with mount.open_enrolled_listener(endpoint=OwnerEndpoint(Path('/fixture/wrong.sock'), os.geteuid()+1),
                                              group_id=os.getegid()):
                self.fail('foreign role')

    def test_kernel_peer_and_owned_inode_without_replacing_stale_path(self):
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM):
                pass
        except OSError as exc:
            if exc.errno in (EACCES, EPERM):
                self.skipTest('environment denies Unix sockets; verify on Foo')
            raise
        with TemporaryDirectory(dir=Path.home()) as temp:
            parent = Path(temp)
            parent.chmod(0o750)
            if parent.stat().st_gid != os.getegid():
                self.skipTest('home fixture inherits a different group')
            endpoint = OwnerEndpoint(parent/'role.sock', os.geteuid())
            endpoint.path.write_bytes(b'occupied original')
            with self.assertRaises(OSError):
                with mount.open_enrolled_listener(endpoint=endpoint, group_id=os.getegid()):
                    self.fail('occupied')
            self.assertEqual(endpoint.path.read_bytes(), b'occupied original')
            endpoint.path.unlink()
            mask = os.umask(0o007)
            try:
                with mount.open_enrolled_listener(endpoint=endpoint, group_id=os.getegid()) as listener:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                        client.connect(str(endpoint.path))
                        _peer_equals(client, endpoint.uid)
                        conn, _ = listener.accept()
                        with conn:
                            _peer_equals(conn, endpoint.uid)
            finally:
                os.umask(mask)
            self.assertFalse(endpoint.path.exists())

    def test_named_acl_round_trips_on_fresh_socket_when_supported(self):
        if not all(os.access(p,os.X_OK) for p in ('/usr/bin/setfacl','/usr/bin/getfacl')):
            self.skipTest('host ACL tools unavailable')
        try:
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError as exc:
            if exc.errno in (EACCES, EPERM):
                self.skipTest('environment denies Unix sockets; verify on Foo')
            raise
        with listener, TemporaryDirectory(dir=Path.home()) as directory:
            path = Path(directory)/'role.sock'
            listener.bind(str(path))
            mount._apply_exact_peer_acl(path, os.geteuid()+1)
            mount._apply_exact_peer_acl(path, os.geteuid())

    def test_named_acl_is_read_back_exactly(self):
        from unittest.mock import patch
        endpoint = Path('/fixture/owned.sock')
        expected = b'user::rwx\nuser:983:rw-\ngroup::---\nmask::rw-\nother::---\n'
        with patch.object(mount.os,'geteuid',return_value=883), \
             patch.object(mount.subprocess,'run') as apply, \
             patch.object(mount.subprocess,'check_output',return_value=expected) as read:
            mount._apply_exact_peer_acl(endpoint,983)
            self.assertEqual(apply.call_args.args[0][-2:],['--',str(endpoint)])
            self.assertIn('user:983:rw-',apply.call_args.args[0][2])
            read.return_value = expected.replace(b'other::---',b'other::rw-')
            with self.assertRaisesRegex(Hold,'acl_readback'):
                mount._apply_exact_peer_acl(endpoint,983)

    def test_owner_only_umask_requires_a_pinned_socket_peer(self):
        if not all(os.access(path, os.X_OK) for path in ('/usr/bin/setfacl', '/usr/bin/getfacl')):
            self.skipTest('host ACL tools unavailable')
        with TemporaryDirectory(dir=Path.home()) as directory:
            parent = Path(directory)
            parent.chmod(0o750)
            if parent.stat().st_gid != os.getegid():
                self.skipTest('home fixture inherits a different group')
            endpoint = OwnerEndpoint(parent / 'role.sock', os.geteuid())
            mask = os.umask(0o077)
            try:
                with self.assertRaisesRegex(Hold, 'listener_socket'):
                    with mount.open_enrolled_listener(endpoint=endpoint, group_id=os.getegid()):
                        self.fail('legacy listener requires a group-writable socket')
                with mount.open_enrolled_listener(endpoint=endpoint, group_id=os.getegid(),
                                                  approved_peer_uid=os.geteuid() + 1):
                    self.assertEqual(endpoint.path.stat().st_mode & 0o777, 0o760)
                self.assertFalse(endpoint.path.exists())
            except OSError as exc:
                if exc.errno in (EACCES, EPERM):
                    self.skipTest('environment denies Unix sockets; verify on Foo')
                raise
            finally:
                os.umask(mask)
