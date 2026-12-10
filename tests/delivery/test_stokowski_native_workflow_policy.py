"""Exercise the installed Core parser/loader boundary without live effects."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
import tempfile

from uif.native_model_adapter import Unavailable
from uif.stokowski_native_provider_runner import NATIVE_STAGE_POLICIES, NativeStagePolicy
from uif.stokowski_native_workflow_policy import install_managed_workflow_policies

try:
    from stokowski.orchestrator import Orchestrator
except ModuleNotFoundError:
    Orchestrator = None


@skipUnless(Orchestrator is not None, "Installed Core parser dependencies unavailable")
class WorkflowPolicyTests(TestCase):
    def test_real_loader_validates_every_reload_and_alternative_workflow(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict("os.environ", {"LINEAR_API_KEY": "synthetic-test"}):
            root = Path(directory)
            (root / "prompt.md").write_text("Synthetic stage prompt")
            states = {"investigate": {"type": "agent", "prompt": "prompt.md", "transitions": {"complete": "done"}},
                      "done": {"type": "terminal"}}
            config = {"projects": [{"name": "UIF", "tracker": {"project_slug": "test"}}], "states": states}
            path = root / "workflow.yaml"
            path.write_text(json.dumps(config))

            class Core:
                _load_workflow = Orchestrator._load_workflow
                _project_view = Orchestrator._project_view

                async def _run_worker(self, *args, **kwargs):
                    return "legacy worker entered"

            module = SimpleNamespace(Orchestrator=Core)
            binding = install_managed_workflow_policies(module)
            owner = Core()
            owner.workflow_path, owner.project_name = path, "UIF"
            owner.workflow = owner.project = None
            self.assertEqual(owner._load_workflow(), [])
            accepted = owner.workflow
            with self.assertRaisesRegex(Unavailable, "installation is incomplete"):
                asyncio.run(owner._run_worker())
            # Real parser resolves alternative files, including a pinned workflow
            # that need not be selected by the current unlabelled issue.
            (root / "workflows").mkdir()
            (root / "workflows/alternate.yaml").write_text(json.dumps({
                "states": {"undocumented": {"type": "agent", "prompt": "prompt.md", "transitions": {"complete": "done"}},
                           "done": {"type": "terminal"}},
            }))
            errors = owner._load_workflow()
            self.assertIn("undocumented", " ".join(errors))
            self.assertIs(owner.workflow, accepted)
            # Explicit policy is required, rather than inference from the name.
            second_module = SimpleNamespace(Orchestrator=type("SecondCore", (), {
                "_load_workflow": Orchestrator._load_workflow,
                "_project_view": Orchestrator._project_view,
                "_run_worker": Core._run_worker.__wrapped__,
            }))
            second = install_managed_workflow_policies(second_module, policies={
                **NATIVE_STAGE_POLICIES, "undocumented": NativeStagePolicy("author", frozenset({"tool-calls"})),
            })
            second_owner = second_module.Orchestrator()
            second_owner.workflow_path, second_owner.project_name = path, "UIF"
            second_owner.workflow = second_owner.project = None
            self.assertEqual(second_owner._load_workflow(), [])
            second.activate()
            self.assertTrue(second.ready)

    def test_managed_release_refuses_legacy_policy(self):
        with self.assertRaisesRegex(ValueError, "non-legacy"):
            install_managed_workflow_policies(SimpleNamespace(), policies={
                "investigate": NativeStagePolicy("author", legacy=True),
            })
