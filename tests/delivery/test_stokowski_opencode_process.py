import asyncio
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from uif import stokowski_opencode_process as process_port
from uif.native_model_adapter import (
    OpenCodeCommand, OpenCodeTransport, TurnKey, UnconfirmedTurn, run_opencode_turn,
)
from uif.opencode_admission import FreeEvidence, Route
from uif.stokowski_opencode_process import (
    OpenCodeExecutionContext,
    execute_opencode_process,
    supervised_opencode_executor,
)


class OpenCodeProcessTests(unittest.IsolatedAsyncioTestCase):
    config = json.dumps({"agent": {
        "uif-plan": {"mode": "primary", "permission": {
            "*": "deny", "read": "allow", "grep": "allow", "glob": "allow", "list": "allow",
        }},
        "uif-workspace": {"mode": "primary", "permission": {
            "*": "deny", "read": "allow", "grep": "allow", "glob": "allow", "list": "allow", "edit": "allow",
        }},
    }})
    config_sha = sha256(config.encode()).hexdigest()

    def setUp(self):
        binary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(binary_directory.cleanup)
        self.binary = Path(binary_directory.name) / "opencode-fixture"
        self.binary.write_text(f"#!{sys.executable}\nimport sys\nexec(sys.argv[-1])\n")
        self.binary.chmod(0o700)

    def _context(self, cwd, *, stdout=4096, stderr=4096, grace=1):
        return OpenCodeExecutionContext(
            Path(cwd), os.getuid(), (
                ("BOUND_VALUE", "exact"),
                ("OPENCODE_DISABLE_PROJECT_CONFIG", "true"),
                ("OPENCODE_CONFIG_CONTENT", self.config),
            ), stdout, stderr, grace,
        )

    def _command(self, workspace, code, *, timeout=2):
        return OpenCodeCommand(
            (str(self.binary), "--standalone", "run", "--format", "json", "--model",
             "fixture/fixture:free", "--agent", "uif-plan", "--title", "UIF native turn",
             "--archived", "--", code),
            "openrouter", "fixture:free", "https://openrouter.ai/api/v1/chat/completions",
            timeout, self.config_sha, "fixture-account", 32,
            sha256(self.binary.read_bytes()).hexdigest(), "fixture", Path(workspace), "plan",
        )

    async def test_uses_exact_isolated_environment_and_supplied_cwd(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(
            os.environ, {"INHERITED_SHOULD_NOT_LEAK": "no"}, clear=False,
        ):
            code = (
                "import json, os; print(json.dumps({'cwd': os.getcwd(), "
                "'bound': os.environ.get('BOUND_VALUE'), "
                "'leaked': os.environ.get('INHERITED_SHOULD_NOT_LEAK')}))"
            )
            result = await execute_opencode_process(
                self._command(directory, code), context=self._context(directory),
            )
        self.assertTrue(result.started)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {
            "cwd": directory, "bound": "exact", "leaked": None,
        })

    async def test_writable_execution_without_sandbox_refuses_before_spawn(self):
        with tempfile.TemporaryDirectory() as directory:
            command = self._command(directory, "print('never')")
            argv = (*command.argv[:8], "uif-workspace", *command.argv[9:])
            result = await execute_opencode_process(
                replace(command, argv=argv, permission_mode="workspace-write"),
                context=self._context(directory),
            )
            self.assertFalse(result.started)
            self.assertIn("sandbox unavailable", result.stderr)

    async def test_os_error_is_proved_pre_start(self):
        with tempfile.TemporaryDirectory() as directory:
            command = self._command(directory, "print('never')")
            self.binary.chmod(0o600)
            result = await execute_opencode_process(command, context=self._context(directory, stderr=1))
        self.assertFalse(result.started)
        self.assertIsNone(result.returncode)
        self.assertLessEqual(len(result.stderr.encode()), 1)

    async def test_timeout_is_started_uncertain_and_child_is_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            result = await execute_opencode_process(
                self._command(directory, "import time; time.sleep(60)", timeout=1),
                context=self._context(directory),
            )
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)
        self.assertIn("timed out after start", result.stderr)

    async def test_output_overflow_is_started_uncertain(self):
        with tempfile.TemporaryDirectory() as directory:
            result = await execute_opencode_process(
                self._command(directory, "print('x' * 1024)"), context=self._context(directory, stdout=64),
            )
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)
        self.assertLessEqual(len(result.stdout.encode()), 64)
        self.assertIn("exceeded retained bound", result.stderr)

    async def test_late_stderr_overflow_after_clean_exit_is_never_terminal(self):
        async def delayed_capture(stream, limit, overflow):
            value = await stream.read()
            await asyncio.sleep(0.02)
            if len(value) > limit:
                overflow.set()
                return value[:limit]
            return value

        with tempfile.TemporaryDirectory() as directory, patch.object(
            process_port, "_capture", side_effect=delayed_capture,
        ):
            result = await execute_opencode_process(
                self._command(directory, "import sys; sys.stderr.write('x' * 1024)"),
                context=self._context(directory, stderr=32),
            )
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)
        self.assertLessEqual(len(result.stderr.encode()), 32)

    async def test_invalid_utf8_and_diagnostic_caps_are_byte_exact(self):
        with tempfile.TemporaryDirectory() as directory:
            result = await execute_opencode_process(
                self._command(directory, "import sys; sys.stdout.buffer.write(b'\\xff'); sys.stderr.buffer.write(b'\\xff')"),
                context=self._context(directory, stdout=1, stderr=1),
            )
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)
        self.assertLessEqual(len(result.stdout.encode()), 1)
        self.assertLessEqual(len(result.stderr.encode()), 1)

    async def test_cancellation_stops_started_child_without_substitution(self):
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / "child.pid"
            code = (
                "import os, pathlib, time; pathlib.Path(%r).write_text(str(os.getpid())); "
                "time.sleep(60)" % str(pid_file)
            )
            task = asyncio.create_task(execute_opencode_process(
                self._command(directory, code, timeout=2), context=self._context(directory),
            ))
            for _ in range(100):
                if pid_file.exists():
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(pid_file.exists())
            pid = int(pid_file.read_text())
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    async def test_timeout_stops_entire_dedicated_child_group(self):
        async def dead(pid):
            for _ in range(100):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
                await asyncio.sleep(0.01)
            return False

        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            parent_file, child_file = workspace / "parent.pid", workspace / "child.pid"
            child_code = f"import os,pathlib,time; pathlib.Path({str(child_file)!r}).write_text(str(os.getpid())); time.sleep(60)"
            parent_code = (
                "import os,pathlib,subprocess,sys,time; "
                f"pathlib.Path({str(parent_file)!r}).write_text(str(os.getpid())); "
                f"subprocess.Popen([sys.executable, '-c', {child_code!r}]); time.sleep(60)"
            )
            result = await execute_opencode_process(
                self._command(workspace, parent_code, timeout=1), context=self._context(workspace, grace=0.05),
            )
            self.assertTrue(child_file.exists())
            self.assertTrue(await dead(int(parent_file.read_text())))
            self.assertTrue(await dead(int(child_file.read_text())))
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)

    async def test_clean_leader_exit_with_devnull_descendant_is_uncertain_and_stopped(self):
        async def dead(pid):
            for _ in range(100):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
                await asyncio.sleep(0.01)
            return False

        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            child_file = workspace / "devnull-child.pid"
            child_code = f"import os,pathlib,time; pathlib.Path({str(child_file)!r}).write_text(str(os.getpid())); time.sleep(60)"
            leader_code = (
                "import subprocess,sys,time; "
                f"subprocess.Popen([sys.executable, '-c', {child_code!r}], "
                "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); time.sleep(.1)"
            )
            result = await execute_opencode_process(
                self._command(workspace, leader_code), context=self._context(workspace, grace=0.05),
            )
            self.assertTrue(child_file.exists())
            self.assertTrue(await dead(int(child_file.read_text())))
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)

    async def test_every_early_return_is_byte_bounded(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            invalid = OpenCodeExecutionContext(
                workspace, os.getuid() + 1, (("BOUND_VALUE", "exact"),), 1, 1, 1,
            )
            invalid_result = await execute_opencode_process(self._command(workspace, "print('never')"), context=invalid)
            self.assertFalse(invalid_result.started)
            self.assertLessEqual(len(invalid_result.stderr.encode()), 1)

            invalid_limit = OpenCodeExecutionContext(
                workspace, os.getuid() + 1, (("BOUND_VALUE", "exact"),), 1, 0, 1,
            )
            no_limit_result = await execute_opencode_process(self._command(workspace, "print('never')"), context=invalid_limit)
            self.assertEqual(no_limit_result.stderr, "")

            sleeper = self._command(workspace, "import time; time.sleep(60)")
            with patch.object(process_port.os, "getpgid", side_effect=lambda pid: pid + 1):
                group_result = await execute_opencode_process(
                    sleeper, context=self._context(workspace, stderr=1, grace=0.05),
                )
            self.assertTrue(group_result.started)
            self.assertLessEqual(len(group_result.stderr.encode()), 1)

    async def test_invalid_bound_context_never_starts(self):
        with tempfile.TemporaryDirectory() as directory:
            context = OpenCodeExecutionContext(
                Path(directory), os.getuid() + 1, (("BOUND_VALUE", "exact"),), 64, 64, 1,
            )
            result = await execute_opencode_process(self._command(directory, "print('never')"), context=context)
            with self.assertRaises(ValueError):
                supervised_opencode_executor(context)
        self.assertFalse(result.started)

    def test_context_representation_omits_child_environment(self):
        context = replace(self._context("/tmp"), environment=(("OWNER_KEY", "synthetic-secret"),))
        self.assertNotIn("synthetic-secret", repr(context))

    async def test_drift_or_mismatched_stage_configuration_never_spawns(self):
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            command = self._command(workspace, "print('never')")
            context = self._context(workspace)
            permissive = self.config.replace('"*": "deny"', '"*": "allow"')
            permissive_environment = tuple(
                (name, permissive if name == "OPENCODE_CONFIG_CONTENT" else value)
                for name, value in context.environment
            )
            mixed_mode = command.argv[:8] + ("uif-workspace",) + command.argv[9:]
            with patch.object(process_port.asyncio, "create_subprocess_exec") as spawn:
                for bad_command, bad_context in (
                    (replace(command, binary_sha256="0" * 64), context),
                    (replace(command, configuration_sha256="0" * 64), context),
                    (replace(command, argv=mixed_mode), context),
                    (replace(command, provider_id="other"), context),
                    (replace(command, workspace=workspace / "other"), context),
                    (command, replace(context, environment=context.environment + (
                        ("OPENCODE_CONFIG", "/unverified-config"),
                    ))),
                    (replace(command, configuration_sha256=sha256(permissive.encode()).hexdigest()),
                     replace(context, environment=permissive_environment)),
                ):
                    with self.subTest(command=bad_command):
                        result = await execute_opencode_process(bad_command, context=bad_context)
                        self.assertFalse(result.started)
                spawn.assert_not_called()

    async def test_started_timeout_is_uncertain_at_existing_adapter_without_fallback(self):
        from datetime import UTC, datetime, timedelta

        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            count = workspace / "invocations"
            executable = workspace / "opencode-stub"
            executable.write_text(
                f"#!{sys.executable}\nimport pathlib, time\n"
                f"pathlib.Path({str(count)!r}).write_text('one')\ntime.sleep(60)\n"
            )
            executable.chmod(0o700)
            now = datetime(2026, 12, 4, tzinfo=UTC)
            binary_sha = sha256(executable.read_bytes()).hexdigest()
            route = Route("openrouter", "fixture/model:free", binary_sha,
                          "fixture-account", "fixture-upstream")
            evidence = FreeEvidence(route, now, now + timedelta(seconds=30), True, True)
            transport = OpenCodeTransport(
                str(executable), binary_sha, self.config_sha, "openrouter", route.model,
                "https://openrouter.ai/api/v1/chat/completions", 1, "fixture-router",
                route.account, 32,
            )
            turn = TurnKey("fixture-issue", "investigate", 2, 0, "f" * 32,
                           "opencode", route.model)
            with self.assertRaises(UnconfirmedTurn):
                await run_opencode_turn(
                    turn, original=turn, selected=("opencode", route.model), route=route,
                    evidence=evidence, now=now, observed_binary_sha256=binary_sha,
                    observed_configuration_sha256=self.config_sha, prompt="fixture", max_output_tokens=32,
                    permission_mode="plan", workspace=workspace,
                    transport=transport, execute=supervised_opencode_executor(self._context(workspace)),
                )
            self.assertEqual(count.read_text(), "one")
