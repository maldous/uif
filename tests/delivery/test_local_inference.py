"""Offline contract tests. No models, tokens or live services required."""
import json
from pathlib import Path
import runpy
import unittest

LOCAL = Path(__file__).resolve().parents[2] / "tools/delivery/local"
checked = runpy.run_path(str(LOCAL / "opencode"))["checked_args"]


class LocalInferenceTest(unittest.TestCase):
    def test_parallel_merge_keeps_original_parent_only_after_pickup(self):
        from unittest.mock import Mock, patch
        scope = runpy.run_path(str(LOCAL / "opencode"))["patch_scope"]
        work = Path("/work/UIF-9")
        base, tip = "a" * 40, "b" * 40
        branch = "feature/uif-9"
        def observed():
            return ["origin", branch, base, str(work), "/stage", "", tip + "\trefs/heads/develop"]
        git = Mock(side_effect=observed() + ["author"] + observed() + ["", ""])
        with patch.dict(scope.__globals__, git=git, push_destination=lambda _: "/stage"):
            with self.assertRaises(SystemExit):
                scope(work)
            self.assertEqual(scope(work, pickup_base=base), (base, branch, "origin", base))
            git.assert_called_with("merge-base", "--is-ancestor", base, tip)

    def test_current_wire_format(self):
        for suffix in ([], ["--session", "ses_A123"]):
            for mode in ([], ["--auto"]):
                args = checked(["run", "--format", "json", *suffix, *mode])
                self.assertEqual(args, ["run", "--standalone", "--format", "json",
                                        *suffix])

    def test_no_route_or_shell_override(self):
        for suffix in (["--server", "https://example.org"], ["--model", "other"],
                       ["--session", "../../other"], ["--auto", "--auto"],
                       ["--session", "ses_a;id"], ["--continue"]):
            with self.subTest(suffix=suffix), self.assertRaises(SystemExit):
                checked(["run", "--format", "json", *suffix])

    def test_only_loopback_allowed(self):
        config = json.loads((LOCAL / "local-provider.json").read_text())
        self.assertEqual(config["enabled_providers"], ["pool"])
        self.assertEqual(config["model"], "pool/uif-tools")
        self.assertNotIn("small_model", config)
        self.assertTrue(config["agents"]["title"]["disabled"])
        for agent in config["agents"].values():
            self.assertNotIn("model", agent)
        self.assertEqual(config["provider"]["pool"]["options"],
                         {"baseURL": "http://127.0.0.1:11434/v1"})
        self.assertEqual(config["permission"], {"*": "deny", "read": "allow", "edit": "allow"})
        self.assertNotIn("-opencode.tool.write", config["plugins"])
        self.assertIn("-opencode.tools", config["plugins"])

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

    def test_shared_workers_exclude_only_the_same_workspace(self):
        from contextlib import ExitStack, chdir
        import socket
        import tempfile
        reserve = runpy.run_path(str(LOCAL / "opencode"))["shared_socket"]
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as server:
            root = Path(tmp)
            private = root / "shared"
            private.mkdir(mode=0o700)
            path = private / "pool.sock"
            server.bind(str(path))
            with ExitStack() as first, ExitStack() as second, ExitStack() as third:
                with chdir(root):
                    self.assertEqual(reserve(first, root), path)
                    with self.assertRaises(BlockingIOError):
                        reserve(second, root)
                with chdir(private):
                    self.assertEqual(reserve(second, root), path)
                self.assertEqual(reserve(third, root), path)
                first.close()
                with chdir(root):
                    self.assertEqual(reserve(third, root), path)

    def test_shared_socket_must_be_private(self):
        from contextlib import ExitStack
        import socket
        import tempfile
        reserve = runpy.run_path(str(LOCAL / "opencode"))["shared_socket"]
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as locks:
            root = Path(tmp)
            private = root / "shared"
            private.mkdir(mode=0o700)
            path = private / "pool.sock"
            with self.assertRaises(FileNotFoundError):
                reserve(locks, root)
            path.touch()
            with self.assertRaises(SystemExit):
                reserve(locks, root)
            path.unlink()
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(path))
                private.chmod(0o755)
                with self.assertRaises(SystemExit):
                    reserve(locks, root)

    def test_unenrolled_launch_stops_before_any_session(self):
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / ".local/share/uif/local-inference"
            workspace = root / "workspaces/test"
            workspace.mkdir(parents=True)
            (root / "sessions").mkdir()
            (root / "SHA256SUMS").write_text("0" * 64 + "  opencode\n")
            result = subprocess.run([str(LOCAL / "opencode"), "run", "--format", "json"],
                                    cwd=workspace, input=b"no inference", env={"HOME": tmp},
                                    capture_output=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertIn(b"fresh launcher requires an installed route enrollment", result.stderr)
            self.assertEqual(list((root / "sessions").iterdir()), [])
            self.assertEqual(list(workspace.iterdir()), [])
