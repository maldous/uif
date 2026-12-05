from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from uif.native_model_adapter import OpenCodeProcess, OpenCodeTransport
from uif.stokowski_opencode_systemd_credential import (
    SystemdOpenCodeBinding, SystemdOpenCodeCredentialUnavailable,
)
from uif.stokowski_trial_author_transport import OrdinaryAuthorEndpoint, TrialAuthorEndpoint, TrialAuthorOriginal
from uif.stokowski_trial_opencode_worker import TrialOpenCodeWorker, run_trial_opencode_worker


class ProtectedOpenCodeWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_pinned_worker_returns_only_approved_postimages(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            token = "b" * 32
            unit = "uif1374-author-" + token
            runtime = root / "run" / unit
            runtime.mkdir(parents=True)
            endpoint = TrialAuthorEndpoint(root / "author.sock", 0, 1000, "fixture", "a" * 64)
            source_commit = "c" * 40
            original = TrialAuthorOriginal("fixture", "a" * 64, 1, 0, token)
            transport = OpenCodeTransport(
                "/opt/pinned/opencode", "d" * 64, "e" * 64, "openrouter",
                "baidu/ernie-5.5-flash-preview:free", "https://openrouter.ai/api/v1/chat/completions",
                20, "openrouter-baidu", "fixture-key", 128,
            )
            credential = SystemdOpenCodeBinding(
                "fixture.service", "openrouter-api-key", "a" * 64, 1000, 1000, root, root,
                root / "config", "e" * 64, Path(transport.executable), "d" * 64,
                "/usr/bin:/bin", 4096, 4096, 1, "f" * 64,
            )
            config = TrialOpenCodeWorker(endpoint, credential, transport, root, source_commit)
            packet = {"original": asdict(original), "source": {
                "commit": source_commit, "preimages": [["approved.md", sha256(b"before").hexdigest()]],
            }, "prompt": "synthetic"}
            real_path = Path

            def local_path(value):
                return (root / "run") if value == "/run" else real_path(value)

            def snapshot(_config, _files, workspace):
                (workspace / "approved.md").write_bytes(b"before")

            async def execute(command):
                self.assertEqual(command.model, transport.model)
                self.assertEqual(command.permission_mode, "workspace-write")
                (command.workspace / "approved.md").write_bytes(b"after")
                return OpenCodeProcess(True, 0, "fixture report", "")

            prefix = "uif.stokowski_trial_opencode_worker"
            with (
                patch(prefix + ".Path", side_effect=local_path),
                patch(prefix + ".os.getuid", return_value=60001),
                patch.dict("os.environ", {"RUNTIME_DIRECTORY": str(runtime), "INVOCATION_ID": "d" * 32}),
                patch(prefix + "._snapshot", side_effect=snapshot),
                patch(prefix + ".bind_systemd_opencode_executor", return_value=execute) as bind,
            ):
                paid = replace(config, transport=replace(transport, model="fixture/paid"))
                with self.assertRaises(ValueError):
                    await run_trial_opencode_worker(paid, packet)
                bind.assert_not_called()
                result = await run_trial_opencode_worker(config, packet)
                self.assertEqual(result["postimages"], [{
                    "path": "approved.md", "before_sha256": sha256(b"before").hexdigest(),
                    "content_base64": "YWZ0ZXI=",
                }])
                self.assertEqual(bind.call_args.args[0].unit, unit + ".service")
                # A fresh runtime has no outputs after a binder refusal.
                from shutil import rmtree

                rmtree(runtime / "workspace")
                rmtree(runtime / "home")
                bind.side_effect = SystemdOpenCodeCredentialUnavailable
                refused = await run_trial_opencode_worker(config, packet)
                self.assertFalse(refused["process"]["started"])
                self.assertEqual(refused["original"], asdict(original))
                self.assertEqual(refused["postimages"], [])

    async def test_ordinary_author_refuses_the_direct_credential_executor(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            issue = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
            endpoint = OrdinaryAuthorEndpoint(Path("/run/uif-ordinary-author") / issue / "owner.sock",
                                              0, 1000, issue, "a" * 64)
            original = TrialAuthorOriginal(issue, "a" * 64, 3, 0, "b" * 32)
            transport = OpenCodeTransport(
                "/opt/pinned/opencode", "d" * 64, "e" * 64, "openrouter",
                "fixture/writer-20261205:free", "https://openrouter.ai/api/v1/chat/completions",
                20, "openrouter", "fixture-key", 128,
            )
            credential = SystemdOpenCodeBinding(
                "fixture.service", "openrouter-api-key", "a" * 64, 1000, 1000, root, root,
                root / "config", "e" * 64, Path(transport.executable), "d" * 64,
                "/usr/bin:/bin", 4096, 4096, 1, "f" * 64,
            )
            config = TrialOpenCodeWorker(endpoint, credential, transport, root, None)
            packet = {"original": asdict(original), "source": {
                "commit": "c" * 40, "preimages": [["approved.md", None]],
            }, "prompt": "synthetic", "offer": {}}
            runtime = "/run/uif1374-author-" + original.invocation
            prefix = "uif.stokowski_trial_opencode_worker"
            with (
                patch(prefix + ".os.getuid", return_value=60001),
                patch.dict("os.environ", {"RUNTIME_DIRECTORY": runtime, "INVOCATION_ID": "d" * 32}),
                patch(prefix + "._snapshot") as snapshot,
                patch(prefix + ".bind_systemd_opencode_executor") as bind,
            ):
                result = await run_trial_opencode_worker(config, packet)
            self.assertFalse(result["process"]["started"])
            self.assertEqual(result["original"], asdict(original))
            self.assertEqual(result["postimages"], [])
            snapshot.assert_not_called()
            bind.assert_not_called()
