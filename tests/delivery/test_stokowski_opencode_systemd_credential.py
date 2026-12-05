from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from uif.native_model_adapter import OpenCodeCommand
from uif import stokowski_opencode_systemd_credential as credential
from uif.stokowski_opencode_systemd_credential import (
    SystemdOpenCodeBinding,
    SystemdOpenCodeCredentialUnavailable,
    bind_systemd_opencode_executor,
)


class SystemdOpenCodeCredentialTests(unittest.IsolatedAsyncioTestCase):
    DUMMY = "synthetic-openrouter-credential-never-live"
    UNIT = "stokowski-fixture.service"
    NAME = "openrouter-api-key"

    @staticmethod
    def _root_info(info):
        return SimpleNamespace(
            st_mode=info.st_mode & ~0o022,
            st_uid=0,
            st_gid=0,
            st_nlink=1,
            st_size=info.st_size,
        )

    def setUp(self):
        sandbox = patch.object(credential, "_SANDBOX", Path("/usr/bin/true"))
        sandbox.start()
        self.addCleanup(sandbox.stop)

    def test_sandbox_digest_mismatch_refuses_before_credential_access(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            _, _, config = self._fixture(root)
            binding = replace(self._binding(root, config), sandbox_sha256="0" * 64)
            with patch.object(credential, "_credential") as read_credential:
                with self.assertRaises(SystemdOpenCodeCredentialUnavailable):
                    bind_systemd_opencode_executor(binding)
                read_credential.assert_not_called()

    def _binding(self, root: Path, config: Path, dummy: str | None = None):
        return SystemdOpenCodeBinding(
            self.UNIT,
            self.NAME,
            hashlib.sha256((dummy or self.DUMMY).encode()).hexdigest(),
            os.getuid(),
            os.getgid(),
            root / "workspace",
            root / "home",
            config,
            hashlib.sha256(config.read_bytes()).hexdigest(),
            config.parent / "opencode",
            hashlib.sha256((config.parent / "opencode").read_bytes()).hexdigest(),
            "/usr/local/bin:/usr/bin:/bin",
            4096,
            4096,
            0.1,
            sandbox_sha256=hashlib.sha256(Path("/usr/bin/true").read_bytes()).hexdigest(),
        )

    def _fixture(self, root: Path, *, child_source="pass"):
        mount = root / "credentials" / self.UNIT
        mount.mkdir(parents=True)
        mounted = mount / self.NAME
        mounted.write_text(self.DUMMY, encoding="ascii")
        mounted.chmod(0o400)
        workspace = root / "workspace"
        workspace.mkdir()
        home = root / "home"
        for path in (
            home,
            home / ".config",
            home / ".local" / "share",
            home / ".cache",
            home / ".local" / "state",
        ):
            path.mkdir(parents=True, exist_ok=True)
        config = root / "installed" / "opencode.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"agent": {"uif-plan": {
            "mode": "primary",
            "permission": {"*": "deny", "read": "allow", "grep": "allow", "glob": "allow", "list": "allow"},
        }}}), encoding="ascii")
        config.chmod(0o400)
        executable = config.parent / "opencode"
        executable.write_text("#!/usr/bin/python3\n" + child_source + "\n", encoding="ascii")
        executable.chmod(0o500)
        return mount, mounted, config

    @staticmethod
    def _command(binding, *, executable=None, config_digest=None):
        provider_id, model = "fixture-router", "fixture/model:free"
        argv = (
            executable or str(binding.opencode_executable), "--standalone", "run", "--format", "json",
            "--model", f"{provider_id}/{model}", "--agent", "uif-plan", "--title", "UIF native turn",
            "--archived", "--", "synthetic credential environment test",
        )
        return OpenCodeCommand(
            argv, "openrouter", model, "https://openrouter.ai/api/v1/chat/completions", 2,
            config_digest or binding.configuration_sha256, "fixture-account", 32,
            binding.opencode_executable_sha256, provider_id, binding.workspace, "plan",
        )

    def _assert_secret_free_refusal(self, exception, *forbidden):
        self.assertIsNone(exception.__cause__)
        self.assertIsNone(exception.__context__)
        rendered = repr(exception)
        for value in forbidden:
            self.assertNotIn(value, rendered)

    def _custody(self, root: Path, *, credential_owner=(0, 0), readonly=True):
        original_fstat = os.fstat
        original_lstat = os.lstat

        def fstat(fd):
            info = original_fstat(fd)
            target = Path(os.readlink(f"/proc/self/fd/{fd}"))
            owner = credential_owner if (
                target == root / "credentials"
                or root / "credentials" in target.parents
            ) else (0, 0)
            value = self._root_info(info)
            value.st_uid, value.st_gid = owner
            return value

        return (
            patch.object(
                credential, "_fstat",
                side_effect=fstat,
            ),
            patch.object(
                credential, "_lstat",
                side_effect=lambda path: self._root_info(original_lstat(path)),
            ),
            patch.object(
                credential, "_fstatvfs",
                return_value=SimpleNamespace(f_flag=os.ST_RDONLY if readonly else 0),
            ),
        )

    async def test_exact_mount_builds_minimal_hidden_environment(self):
        expected = hashlib.sha256(self.DUMMY.encode()).hexdigest()
        code = (
            "import hashlib,json,os; value=os.environ['OPENROUTER_API_KEY']; "
            "print(json.dumps({'keys':sorted(os.environ), "
            f"'match':hashlib.sha256(value.encode()).hexdigest()=={expected!r}, "
            "'home':os.environ.get('HOME'), 'path':os.environ.get('PATH'), "
            "'inline':os.environ.get('OPENCODE_CONFIG_CONTENT'), "
            "'project_disabled':os.environ.get('OPENCODE_DISABLE_PROJECT_CONFIG'), "
            "'ambient':os.environ.get('AMBIENT_SECRET_SHOULD_NOT_LEAK'), "
            "'forbidden':[name for name in ('OPENCODE_CONFIG','OPENCODE_CONFIG_DIR',"
            "'OPENCODE_PERMISSION') if name in os.environ]}))"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            mount, mounted, config = self._fixture(root, child_source=code)
            binding = self._binding(root, config)
            custody = self._custody(root)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                custody[0], custody[1], custody[2],
                patch.dict(os.environ, {
                    "CREDENTIALS_DIRECTORY": str(mount),
                    "AMBIENT_SECRET_SHOULD_NOT_LEAK": "ambient",
                }, clear=False),
            ):
                before = (mounted.read_bytes(), config.read_bytes())
                executor = bind_systemd_opencode_executor(binding)
                self.assertNotIn(self.DUMMY, repr(binding))
                self.assertNotIn(self.DUMMY, repr(executor))
                result = await executor(self._command(binding))
                after = (mounted.read_bytes(), config.read_bytes())

            self.assertTrue(result.started)
            self.assertEqual(result.returncode, 0)
            observed = json.loads(result.stdout)
            self.assertTrue(observed["match"])
            self.assertEqual(observed["home"], str(binding.isolated_home))
            self.assertEqual(observed["path"], binding.executable_path)
            self.assertEqual(observed["inline"], config.read_text())
            self.assertEqual(observed["project_disabled"], "true")
            self.assertIsNone(observed["ambient"])
            self.assertEqual(observed["forbidden"], [])
            self.assertEqual(observed["keys"], [
                "HOME", "LANG", "OPENCODE_CONFIG_CONTENT",
                "OPENCODE_DISABLE_PROJECT_CONFIG", "OPENROUTER_API_KEY", "PATH",
                "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME",
            ])
            self.assertEqual(before, after)
            self.assertNotIn(self.DUMMY, result.stdout)
            self.assertNotIn(self.DUMMY, result.stderr)

    async def test_exact_credential_echo_is_suppressed_and_uncertain(self):
        code = ("import os,sys; value=os.environ['OPENROUTER_API_KEY']; "
                "print(value); print(value,file=sys.stderr)")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            mount, _mounted, config = self._fixture(root, child_source=code)
            binding = self._binding(root, config)
            custody = self._custody(root)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                custody[0], custody[1], custody[2],
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(mount)}, clear=False),
            ):
                executor = bind_systemd_opencode_executor(binding)
                result = await executor(self._command(binding))
            self.assertTrue(result.started)
            self.assertIsNone(result.returncode)
            self.assertEqual(result.stdout, "")
            self.assertEqual(result.stderr, "credential output suppressed")
            self.assertNotIn(self.DUMMY, repr(result))

    async def test_command_pin_mismatch_refuses_before_child_start(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            marker = root / "child-started"
            code = f"from pathlib import Path; Path({str(marker)!r}).touch()"
            mount, _mounted, config = self._fixture(root, child_source=code)
            binding = self._binding(root, config)
            custody = self._custody(root)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                custody[0], custody[1], custody[2],
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(mount)}, clear=False),
            ):
                executor = bind_systemd_opencode_executor(binding)
                result = await executor(self._command(binding, config_digest="0" * 64))
                wrong_executable = await executor(self._command(binding, executable="/definitely/not/opencode"))
            self.assertFalse(result.started)
            self.assertIsNone(result.returncode)
            self.assertFalse(wrong_executable.started)
            self.assertIsNone(wrong_executable.returncode)
            self.assertFalse(marker.exists())
            self.assertNotIn(self.DUMMY, repr(result))
            self.assertNotIn(self.DUMMY, repr(wrong_executable))

    def test_wrong_digest_and_wrong_mount_refuse_without_secret(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            mount, _mounted, config = self._fixture(root)
            binding = self._binding(root, config, dummy="different-synthetic-value")
            custody = self._custody(root)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                custody[0], custody[1], custody[2],
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(mount)}, clear=False),
            ):
                with self.assertRaises(SystemdOpenCodeCredentialUnavailable) as mismatch:
                    bind_systemd_opencode_executor(binding)
            self.assertNotIn(self.DUMMY, repr(mismatch.exception))

            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                patch.dict(
                    os.environ,
                    {"CREDENTIALS_DIRECTORY": str(root / "other")},
                    clear=False,
                ),
            ):
                with self.assertRaises(SystemdOpenCodeCredentialUnavailable) as wrong_mount:
                    bind_systemd_opencode_executor(self._binding(root, config))
            self.assertNotIn(self.DUMMY, repr(wrong_mount.exception))

            malformed = replace(self._binding(root, config), executable_path=None)
            with self.assertRaises(SystemdOpenCodeCredentialUnavailable) as invalid:
                bind_systemd_opencode_executor(malformed)
            self.assertNotIn(self.DUMMY, repr(invalid.exception))

    def test_service_uid_fallback_requires_the_same_read_only_mount(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            mount, _mounted, config = self._fixture(root)
            binding = self._binding(root, config)
            owner = (binding.uid, binding.gid)
            custody = self._custody(root, credential_owner=owner)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                custody[0], custody[1], custody[2],
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(mount)}, clear=False),
            ):
                executor = bind_systemd_opencode_executor(binding)
            self.assertNotIn(self.DUMMY, repr(executor))

            writable = self._custody(root, credential_owner=owner, readonly=False)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                writable[0], writable[1], writable[2],
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(mount)}, clear=False),
            ):
                with self.assertRaises(SystemdOpenCodeCredentialUnavailable) as refused:
                    bind_systemd_opencode_executor(binding)
            self.assertNotIn(self.DUMMY, repr(refused.exception))

    def test_malformed_pinned_bytes_have_no_exception_chain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            mount, mounted, config = self._fixture(root)
            custody = self._custody(root)

            malformed_config = b'{"synthetic":"\xff"}'
            config.chmod(0o600)
            config.write_bytes(malformed_config)
            config.chmod(0o400)
            binding = self._binding(root, config)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                custody[0], custody[1], custody[2],
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(mount)}, clear=False),
            ):
                with self.assertRaises(SystemdOpenCodeCredentialUnavailable) as invalid_config:
                    bind_systemd_opencode_executor(binding)
            self._assert_secret_free_refusal(
                invalid_config.exception, repr(malformed_config), "\\xff",
            )

            config.chmod(0o600)
            config.write_text('{"synthetic":true}', encoding="ascii")
            config.chmod(0o400)
            malformed_credential = b"synthetic-invalid-credential-\xff"
            mounted.chmod(0o600)
            mounted.write_bytes(malformed_credential)
            mounted.chmod(0o400)
            binding = replace(
                self._binding(root, config),
                credential_sha256=hashlib.sha256(malformed_credential).hexdigest(),
            )
            custody = self._custody(root)
            with (
                patch.object(credential, "_CREDENTIALS_ROOT", root / "credentials"),
                custody[0], custody[1], custody[2],
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": str(mount)}, clear=False),
            ):
                with self.assertRaises(SystemdOpenCodeCredentialUnavailable) as invalid_credential:
                    bind_systemd_opencode_executor(binding)
            self._assert_secret_free_refusal(
                invalid_credential.exception, repr(malformed_credential), "\\xff",
            )


if __name__ == "__main__":
    unittest.main()
