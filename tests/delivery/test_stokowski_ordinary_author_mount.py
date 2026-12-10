import io
import json
from pathlib import Path
import stat
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from uif.stokowski_ordinary_author_mount import inspect_bound_ingress, render_mount_bundle
from uif.stokowski_trial_author_transport import OrdinaryAuthorEndpoint


class OrdinaryAuthorMountTests(unittest.TestCase):
    issue = "00000000-0000-4000-8000-000000000004"
    target = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author") / issue / "owner.sock",
                                    0, 1000, issue, "a" * 64)

    def test_bundle_requires_exact_protected_scope_and_never_starts_or_copies_data(self):
        output = io.BytesIO()
        files = {
            "configuration": Path("/opt/uif-stokowski/ordinary-author") / self.issue / "owner.py",
            "configuration_sha256": "1" * 64,
            "package": Path("/opt/uif-stokowski/exact/runtime.zip"),
            "package_sha256": "2" * 64,
            "publication_source": Path("/opt/uif-stokowski/exact/publication.py"),
            "publication_sha256": "3" * 64,
        }
        with (
            patch("uif.stokowski_ordinary_author_mount.grp.getgrnam", return_value=SimpleNamespace(gr_gid=1000)),
            patch("uif.stokowski_ordinary_author_mount._protected_read", return_value=b"private artefact bytes") as read,
        ):
            render_mount_bundle(self.target, **files, group="user", output=output)
            self.assertEqual(read.call_count, 3)
            with self.assertRaises(ValueError):
                render_mount_bundle(self.target, **{**files, "configuration": Path("/opt/other/owner.py")},
                                    group="user", output=io.BytesIO())
        with ZipFile(output, "r") as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(manifest["issue"], self.issue)
            self.assertEqual(manifest["socket"], str(self.target.path))
            self.assertEqual(
                set(archive.namelist()),
                {"manifest.json", "receiver.py", f"uif-ordinary-author-{self.issue}.socket",
                 f"uif-ordinary-author-{self.issue}@.service"},
            )
            self.assertNotIn(b"private artefact bytes", output.getvalue())
            self.assertNotIn(b"[Install]", output.getvalue())
            compile(archive.read("receiver.py"), "receiver.py", "exec")

    def test_listener_readback_requires_exact_root_socket_not_an_accepted_stream(self):
        parents = set(self.target.path.parents)
        socket = SimpleNamespace(st_mode=stat.S_IFSOCK | 0o660, st_uid=0, st_gid=1000)
        parent = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0, st_gid=0)
        table = Mock()
        table.read_text.return_value = (
            "header\n"
            f"ab: 00000002 00000000 00010000 0001 01 1234 {self.target.path}\n"
            f"bc: 00000003 00000000 00000000 0001 03 5678 {self.target.path}\n"
        )

        def lstat(path):
            if path == self.target.path:
                return socket
            if path in parents:
                return parent
            raise FileNotFoundError

        with patch.object(Path, "lstat", autospec=True, side_effect=lstat):
            self.assertEqual(inspect_bound_ingress(self.target, unix_table=table)["status"], "listener-bound")
            table.read_text.return_value = table.read_text.return_value.replace("00010000 0001 01", "00000000 0001 03")
            self.assertEqual(inspect_bound_ingress(self.target, unix_table=table)["status"], "not-listening")
            socket.st_gid = 123
            self.assertEqual(inspect_bound_ingress(self.target, unix_table=table)["status"], "invalid-socket")
