import asyncio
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
    def _context(self, cwd, *, stdout=4096, stderr=4096, grace=1):
        return OpenCodeExecutionContext(
            Path(cwd), os.getuid(), (("BOUND_VALUE", "exact"),), stdout, stderr, grace,
        )

    @staticmethod
    def _command(*arguments, timeout=2):
        return OpenCodeCommand(
            (sys.executable, "-c", *arguments), "openrouter", "fixture:free",
            "https://openrouter.ai/api/v1/chat/completions", timeout, "a" * 64,
            "fixture-account", 32,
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
                self._command(code), context=self._context(directory),
            )
        self.assertTrue(result.started)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {
            "cwd": directory, "bound": "exact", "leaked": None,
        })

    async def test_os_error_is_proved_pre_start(self):
        with tempfile.TemporaryDirectory() as directory:
            command = OpenCodeCommand(
                ("/definitely/not/an-opencode-binary",), "openrouter", "fixture:free",
                "https://openrouter.ai/api/v1/chat/completions", 2, "a" * 64,
                "fixture-account", 32,
            )
            result = await execute_opencode_process(command, context=self._context(directory, stderr=1))
        self.assertFalse(result.started)
        self.assertIsNone(result.returncode)
        self.assertLessEqual(len(result.stderr.encode()), 1)

    async def test_timeout_is_started_uncertain_and_child_is_stopped(self):
        with tempfile.TemporaryDirectory() as directory:
            result = await execute_opencode_process(
                self._command("import time; time.sleep(60)", timeout=1),
                context=self._context(directory),
            )
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)
        self.assertIn("timed out after start", result.stderr)

    async def test_output_overflow_is_started_uncertain(self):
        with tempfile.TemporaryDirectory() as directory:
            result = await execute_opencode_process(
                self._command("print('x' * 1024)"), context=self._context(directory, stdout=64),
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
                self._command("import sys; sys.stderr.write('x' * 1024)"),
                context=self._context(directory, stderr=32),
            )
        self.assertTrue(result.started)
        self.assertIsNone(result.returncode)
        self.assertLessEqual(len(result.stderr.encode()), 32)

    async def test_invalid_utf8_and_diagnostic_caps_are_byte_exact(self):
        with tempfile.TemporaryDirectory() as directory:
            result = await execute_opencode_process(
                self._command("import sys; sys.stdout.buffer.write(b'\\xff'); sys.stderr.buffer.write(b'\\xff')"),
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
                self._command(code, timeout=2), context=self._context(directory),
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
                self._command(parent_code, timeout=1), context=self._context(workspace, grace=0.05),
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
                self._command(leader_code), context=self._context(workspace, grace=0.05),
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
            invalid_result = await execute_opencode_process(self._command("print('never')"), context=invalid)
            self.assertFalse(invalid_result.started)
            self.assertLessEqual(len(invalid_result.stderr.encode()), 1)

            invalid_limit = OpenCodeExecutionContext(
                workspace, os.getuid() + 1, (("BOUND_VALUE", "exact"),), 1, 0, 1,
            )
            no_limit_result = await execute_opencode_process(self._command("print('never')"), context=invalid_limit)
            self.assertEqual(no_limit_result.stderr, "")

            sleeper = self._command("import time; time.sleep(60)")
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
            result = await execute_opencode_process(self._command("print('never')"), context=context)
            with self.assertRaises(ValueError):
                supervised_opencode_executor(context)
        self.assertFalse(result.started)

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
            route = Route("openrouter", "fixture/model:free", "a" * 64,
                          "fixture-account", "fixture-upstream")
            evidence = FreeEvidence(route, now, now + timedelta(seconds=30), True, True)
            transport = OpenCodeTransport(
                str(executable), "a" * 64, "b" * 64, "openrouter", route.model,
                "https://openrouter.ai/api/v1/chat/completions", 1, "fixture-router",
                route.account, 32,
            )
            turn = TurnKey("fixture-issue", "investigate", 2, 0, "f" * 32,
                           "opencode", route.model)
            with self.assertRaises(UnconfirmedTurn):
                await run_opencode_turn(
                    turn, original=turn, selected=("opencode", route.model), route=route,
                    evidence=evidence, now=now, observed_binary_sha256="a" * 64,
                    observed_configuration_sha256="b" * 64, prompt="fixture", max_output_tokens=32,
                    transport=transport, execute=supervised_opencode_executor(self._context(workspace)),
                )
            self.assertEqual(count.read_text(), "one")
