from hashlib import sha256
from io import BytesIO
from pathlib import Path
import runpy
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

_provision = runpy.run_path("tools/delivery/provision_uif1374_systemd_credential.py")["provision"]


class ProtectedCredentialProvisioningTests(unittest.TestCase):
    def test_same_key_is_encrypted_from_stdin_and_original_is_never_overwritten(self):
        original = b"synthetic-credential"
        expected = sha256(original).hexdigest()
        with TemporaryDirectory() as directory:
            target = Path(directory) / "test.cred"
            with (
                patch("os.geteuid", return_value=0),
                patch.object(Path, "stat", return_value=SimpleNamespace(
                    st_uid=0, st_mode=stat.S_IFDIR | 0o700)),
                patch("subprocess.run", return_value=SimpleNamespace(
                    returncode=0, stdout=b"synthetic-encrypted-envelope")) as encrypt,
            ):
                with self.assertRaises(ValueError):
                    _provision(BytesIO(b"wrong"), target, expected)
                encrypt.assert_not_called()
                digest = _provision(BytesIO(original), target, expected)
                argv = encrypt.call_args.args[0]
                self.assertEqual(argv, ("/usr/bin/systemd-creds", "encrypt",
                                        "--name=openrouter-api-key", "-", "-"))
                self.assertEqual(encrypt.call_args.kwargs["input"], original)
                with self.assertRaises(FileExistsError):
                    _provision(BytesIO(original), target, expected)
                self.assertEqual(encrypt.call_count, 1)
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o400)
            self.assertEqual(target.read_bytes(), b"synthetic-encrypted-envelope")
            self.assertEqual(digest, sha256(target.read_bytes()).hexdigest())
