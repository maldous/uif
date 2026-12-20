"""Offline contract tests. No models, tokens or live services required."""
import json
from pathlib import Path
import runpy
import unittest

LOCAL = Path(__file__).resolve().parents[2] / "tools/delivery/local"
checked = runpy.run_path(str(LOCAL / "opencode"))["checked_args"]


class LocalInferenceTest(unittest.TestCase):
    def test_current_wire_format(self):
        for suffix in ([], ["--session", "ses_A123"]):
            for mode in ([], ["--auto"]):
                model, args = checked(["run", "--format", "json", *suffix, *mode])
                self.assertEqual(model, "qwen")
                self.assertEqual(checked(["run", "--model", "local/qwen8", "--format",
                                          "json", *suffix, *mode]), ("qwen8", args))
                self.assertEqual(args, ["run", "--standalone", "--format", "json",
                                        "--model", "local/qwen", *suffix])

    def test_fixed_model_selection(self):
        self.assertEqual(checked(["--version"]), ("qwen", ["--version"]))
        for flags in (["--model", "other"], ["--model", "local/../../other"],
                      ["--model", "local/qwen8"] * 2, ["--model=local/qwen8"]):
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                checked(["run", *flags, "--format", "json"])
        with self.assertRaises(SystemExit):
            checked(["run", "--format", "json", "--model", "local/qwen8"])

    def test_no_route_or_shell_override(self):
        for suffix in (["--server", "https://example.org"], ["--model", "other"],
                       ["--session", "../../other"], ["--auto", "--auto"],
                       ["--session", "ses_a;id"], ["--continue"]):
            with self.subTest(suffix=suffix), self.assertRaises(SystemExit):
                checked(["run", "--format", "json", *suffix])

    def test_only_loopback_allowed(self):
        config = json.loads((LOCAL / "local-provider.json").read_text())
        self.assertEqual(config["enabled_providers"], ["local"])
        self.assertEqual(config["model"], config["small_model"])
        self.assertEqual(config["provider"]["local"]["options"],
                         {"baseURL": "http://127.0.0.1:11434/v1"})
        self.assertEqual(config["permission"], {"*": "deny", "read": "allow", "edit": "allow"})

    def test_refuse_agent_configuration_links_and_sockets(self):
        import socket
        import tempfile
        validate = runpy.run_path(str(LOCAL / "opencode"))["validate_tree"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "file").write_text("safe")
            validate(root)
            for name in (".opencode", "opencode.json", "opencode.jsonc"):
                (root / name).touch()
                with self.assertRaises(SystemExit):
                    validate(root)
                (root / name).unlink()
            (root / "link").hardlink_to(root / "file")
            with self.assertRaises(SystemExit):
                validate(root)
            (root / "link").unlink()
            (root / "link").symlink_to(root / "missing")
            with self.assertRaises(SystemExit):
                validate(root)
            (root / "link").unlink()
            with socket.socket(socket.AF_UNIX) as sock:
                sock.bind(str(root / "socket"))
                with self.assertRaises(SystemExit):
                    validate(root)

    def test_missing_model_stops_before_any_session(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / ".local/share/uif/local-inference"
            workspace = root / "workspaces/test"
            workspace.mkdir(parents=True)
            (root / "sessions").mkdir()
            (root / "SHA256SUMS").write_text("0" * 64 + "  qwen.gguf\n")
            result = subprocess.run([str(LOCAL / "opencode"), "run", "--format", "json"],
                                    cwd=workspace, input=b"no inference", env={"HOME": tmp},
                                    capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertIn(b"Local turn refused", result.stderr)
            self.assertEqual(list((root / "sessions").iterdir()), [])
            self.assertEqual(list(workspace.iterdir()), [])
