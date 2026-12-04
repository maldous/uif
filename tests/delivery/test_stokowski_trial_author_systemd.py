from dataclasses import asdict
from hashlib import sha256
import json
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from uif.native_model_adapter import UnconfirmedTurn
from uif.stokowski_trial_author_owner import TrialAuthorSource
from uif.stokowski_trial_author_systemd import TrialAuthorSystemd, _trusted, bind_trial_author_systemd
from uif.stokowski_trial_author_transport import TrialAuthorOriginal


class TrialAuthorSystemdTests(unittest.TestCase):
    def test_fixed_unit_uses_credential_locator_and_checks_exact_original(self):
        original = TrialAuthorOriginal("fixture", "a" * 64, 2, 1, "b" * 32)
        source = TrialAuthorSource("c" * 40, (("checked.md", None),))
        unit = "uif1374-author-" + original.invocation
        with TemporaryDirectory() as directory:
            worker = Path(directory) / "worker"
            worker.write_bytes(b"synthetic executable")
            credential = Path(directory) / "encrypted"
            package = Path(directory) / "release.zip"
            package.write_bytes(b"pinned package")
            binding = TrialAuthorSystemd(
                worker, sha256(worker.read_bytes()).hexdigest(), credential, 30,
                ((package, sha256(package.read_bytes()).hexdigest()),),
            )
            with (
                patch("uif.stokowski_trial_author_systemd._trusted", return_value=True),
                patch("uif.stokowski_trial_author_systemd.os.geteuid", return_value=0),
                patch("uif.stokowski_trial_author_systemd.subprocess.run") as execute,
            ):
                launch = bind_trial_author_systemd(binding)

                def respond(argv, *, input, stdout, stderr, **kwargs):
                    self.assertIn("--property=DynamicUser=yes", argv)
                    self.assertIn("--property=ExitType=cgroup", argv)
                    self.assertIn(f"--property=LoadCredentialEncrypted=openrouter-api-key:{credential}", argv)
                    self.assertEqual(argv[-2:], ("--", str(worker)))
                    self.assertNotIn("test prompt", argv)
                    self.assertEqual(json.loads(input)["original"], asdict(original))
                    stdout.write(json.dumps({
                        "unit": unit, "original": asdict(original),
                        "process": {"started": True, "returncode": 0, "stdout": "report", "stderr": ""},
                        "unit_invocation": "d" * 32, "author_uid": 65534,
                        "source_commit": source.commit,
                        "postimages": [{"path": "checked.md", "before_sha256": None, "content_base64": "b2s="}],
                    }).encode())
                    return SimpleNamespace(returncode=0)

                execute.side_effect = respond
                result = launch(original, source, "test prompt")
                self.assertTrue(result.child_tree_gone)
                self.assertEqual(result.postimages[0].content, b"ok")
                execute.side_effect = None
                execute.return_value = SimpleNamespace(returncode=1)
                with self.assertRaises(UnconfirmedTurn):
                    launch(original, source, "test prompt")
                package.write_bytes(b"package drift")
                self.assertFalse(launch(original, source, "test prompt").started)
                worker.write_bytes(b"drift")
                self.assertFalse(launch(original, source, "test prompt").started)
                self.assertEqual(execute.call_count, 2)


    def test_kernel_mode_checks_for_unknown_dynamic_uid(self):
        root = Path("/opt/protected")
        package = root / "release.zip"
        worker = root / "worker"
        mode = {}

        def read_mode(path):
            default = stat.S_IFDIR | 0o755
            return SimpleNamespace(st_mode=mode.get(path, default), st_uid=0, st_nlink=1)

        with patch.object(Path, "resolve", lambda path, **_: path), patch.object(Path, "stat", read_mode):
            mode[package] = stat.S_IFREG | 0o600
            mode[worker] = stat.S_IFREG | 0o700
            self.assertFalse(_trusted(package, public=True))
            self.assertFalse(_trusted(worker, executable=True))
            mode[package] = stat.S_IFREG | 0o444
            mode[worker] = stat.S_IFREG | 0o555
            mode[root] = stat.S_IFDIR | 0o700
            self.assertFalse(_trusted(package, public=True))
            self.assertFalse(_trusted(worker, executable=True))
            mode[root] = stat.S_IFDIR | 0o711
            self.assertTrue(_trusted(package, public=True))
            self.assertTrue(_trusted(worker, executable=True))
