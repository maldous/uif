from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

from tools.delivery.launch_native_publication_recovery import install_pause_polling


class NativePausedPollingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.original_tick = AsyncMock()
        self.original_cleanup = AsyncMock()
        orchestrator = type("FixtureOrchestrator", (), {
            "_tick": self.original_tick,
            "_startup_cleanup": self.original_cleanup,
        })
        install_pause_polling(orchestrator)

        self.owner = orchestrator()
        self.paused = {"CIX"}
        self.owner.project_name = "CIX"
        self.owner.pool = SimpleNamespace(is_paused=self.paused.__contains__)
        self.owner.running = {}
        self.owner._load_workflow = Mock()
        self.owner._reconcile = AsyncMock()

    async def test_enabled_tick_and_startup_cleanup_delegate(self):
        self.owner.project_name = "UIF"
        await self.owner._startup_cleanup()
        await self.owner._tick()
        self.original_cleanup.assert_awaited_once_with(self.owner)
        self.original_tick.assert_awaited_once_with(self.owner)
        self.owner._load_workflow.assert_not_called()

    async def test_paused_idle_skips_cleanup_and_ordinary_linear_reads(self):
        await self.owner._startup_cleanup()
        await self.owner._tick()
        self.original_cleanup.assert_not_awaited()
        self.original_tick.assert_not_awaited()
        self.owner._reconcile.assert_not_awaited()
        self.owner._load_workflow.assert_not_called()

    async def test_paused_running_reconciles_original_then_resume_delegates(self):
        original = object()
        self.owner.running["issue"] = original
        await self.owner._tick()
        self.owner._reconcile.assert_awaited_once_with()
        self.owner._load_workflow.assert_called_once_with()
        self.original_tick.assert_not_awaited()
        self.assertIs(self.owner.running["issue"], original)

        self.paused.clear()
        await self.owner._tick()
        self.original_tick.assert_awaited_once_with(self.owner)

    async def test_single_project_without_shared_pool_keeps_native_behavior(self):
        self.owner.pool = None
        await self.owner._startup_cleanup()
        await self.owner._tick()
        self.original_cleanup.assert_awaited_once_with(self.owner)
        self.original_tick.assert_awaited_once_with(self.owner)


class NativeLauncherEntrypointTests(unittest.TestCase):
    def test_cli_keeps_stock_default_and_passes_the_exact_enrolled_installer(self):
        from hashlib import sha256
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from tools.delivery import launch_native_publication_recovery as launcher

        with TemporaryDirectory() as directory, patch.object(launcher, "main") as main:
            release = Path(directory) / "runner.py"
            raw = b"def install_model_runner(orchestrator, publication):\n    return orchestrator, publication\n"
            release.write_bytes(raw)
            launcher.cli([])
            main.assert_called_once_with(install_model_runner=None)
            main.reset_mock()
            launcher.cli(["--model-runner", str(release), sha256(raw).hexdigest()])
            installer = main.call_args.kwargs["install_model_runner"]
            self.assertEqual(installer("native", "publisher"), ("native", "publisher"))
            main.reset_mock()
            release.write_bytes(b"raise AssertionError('must not execute')")
            with self.assertRaises(SystemExit):
                launcher.cli(["--model-runner", str(release), sha256(raw).hexdigest()])
            main.assert_not_called()

    def test_cli_preflight_and_native_workflow_argument(self):
        from hashlib import sha256
        from pathlib import Path
        import sys
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from tools.delivery import launch_native_publication_recovery as launcher

        with TemporaryDirectory() as directory, patch.object(launcher, "main") as main:
            release = Path(directory) / "runner.py"
            raw = b"def install_model_runner(orchestrator, publication): pass\n"
            release.write_bytes(raw)
            options = ["--model-runner", str(release), sha256(raw).hexdigest()]
            launcher.cli([*options, "--model-runner-preflight"])
            self.assertTrue(main.call_args.kwargs["preflight"])
            main.side_effect = lambda **_: self.assertEqual(sys.argv[1:], ["/workflow.yaml"])
            launcher.cli([*options, "/workflow.yaml"])
