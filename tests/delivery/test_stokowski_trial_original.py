from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from uif.provider_pool import ProviderRoute
from uif.stokowski_native_author_receipt import (
    AuthorFileState, NativeAuthorReceipt, encode_native_author_receipt,
)
from uif.native_model_adapter import Unavailable
from uif.stokowski_trial_original import ORDINARY_FIELD, retain_dynamic_ordinary_original, retain_trial_original

_CORE = Path("/opt/uif-stokowski/native-core-20261113-a1/python")


class DynamicOriginalTests(unittest.TestCase):
    def test_multiple_owners_use_one_save_and_preserve_unknown_original(self):
        workspace = Path("/fixture/attempt")
        issue = SimpleNamespace(id="issue")
        route = ProviderRoute("one", "openrouter", "opencode", "sample:free", "b" * 64,
                              "c" * 64, "d" * 64, "e" * 64, "workspace", "project",
                              "maldous/uif", frozenset({"author"}))
        scope = "a" * 64
        initial = dict(issue_id="issue", identifier="FIX-1", scope_sha256=scope, run=1,
                       state="investigate", provider_intent={
                           "route_id": route.route_id, "client": route.client,
                           "model": route.model, "role": "author", "invocation": "f" * 32,
                           "selected_route": {**asdict(route), "roles": ["author"]},
                       })
        saves = []
        selected = [route]

        class Core:
            def _settlement_path(self, _issue):
                return workspace

            def _save_settlement(self, _issue, record):
                saves.append(record.copy())

        orchestrator = SimpleNamespace(Orchestrator=Core)
        publication = object()
        retain_dynamic_ordinary_original(orchestrator, publication,
            lambda *_: (issue.id, workspace, None, None))
        retain_dynamic_ordinary_original(orchestrator, publication,
            lambda *_: (issue.id, workspace, scope, selected[0]) if selected else None)
        owner = Core()
        with patch("uif.stokowski_trial_original.read_settlement",
                   side_effect=lambda *_: saves[-1] if saves else {}) as read:
            owner._save_settlement(issue, initial.copy())
            self.assertEqual(read.call_count, 1)
            self.assertEqual(saves[-1][ORDINARY_FIELD]["disposition"], "unresolved")
            with self.assertRaisesRegex(Unavailable, "original differs"):
                owner._save_settlement(issue, {**initial, "attempt": 1, "provider_intent": {
                    **initial["provider_intent"], "invocation": "1" * 32}})
            self.assertEqual(len(saves), 1)
            retain_dynamic_ordinary_original(orchestrator, publication,
                lambda *_: (issue.id, workspace, scope, replace(route, route_id="other")))
            with self.assertRaisesRegex(Unavailable, "conflicting"):
                owner._save_settlement(issue, initial.copy())
            self.assertEqual(len(saves), 1)


@unittest.skipUnless((_CORE / "stokowski/publication.py").is_file(), "requires pinned Foo Core")
class TrialOriginalTests(unittest.TestCase):
    def test_fresh_process_sees_original_after_successor_writes(self):
        script = '''
import importlib, json, sys
from pathlib import Path
from uif.native_model_adapter import Unavailable
from uif.provider_pool import ProviderRoute
from uif.stokowski_native_provider_runner import NativeStage
from uif.stokowski_trial_original import original_for_stage, permits_author_retry
workspace, action, route_json = sys.argv[1:]
route = json.loads(route_json)
route["roles"] = frozenset(route["roles"])
route = ProviderRoute(**route)
publication = importlib.import_module("stokowski.publication")
stage = NativeStage("issue", "FIX-1", "publish", "publish", 2, 0, "a" * 64, "plan", Path(workspace))
try:
    original = original_for_stage(publication, stage, route)
except Unavailable:
    assert action == "mismatch"
else:
    assert action != "mismatch"
    assert original["run"] == 2 and original["disposition"] == action
    if action == "not-invoked":
        assert permits_author_retry(original, 2, 1, "f" * 32)
        assert not permits_author_retry(original, 2, 0, "f" * 32)
        assert not permits_author_retry(original, 3, 1, "f" * 32)
        assert not permits_author_retry(original, 2, 1, "0" * 32)
    else:
        assert not permits_author_retry(original, 2, 2, "1" * 32)
    if action == "complete":
        assert original["attempt"] == 1
        assert original["not_invoked"][0]["intent"]["invocation"] == "0" * 32
'''
        sys.path.insert(0, str(_CORE))
        self.addCleanup(sys.path.remove, str(_CORE))
        from stokowski import publication

        route = ProviderRoute("route", "openrouter", "opencode", "sample:free", "b" * 64,
                              "c" * 64, "d" * 64, "e" * 64, "workspace", "project",
                              "maldous/uif", frozenset({"author"}))
        with TemporaryDirectory() as directory:
            workspace = Path(directory)
            (workspace / ".stokowski").mkdir()
            issue = SimpleNamespace(id="issue")

            class Core:
                def _settlement_path(self, _issue):
                    return workspace

                def _save_settlement(self, _issue, record):
                    publication.save(workspace, Path(".stokowski/settlement.json"), record)

            retain_trial_original(SimpleNamespace(Orchestrator=Core), publication,
                                  issue_id="issue", workspace=workspace, scope="a" * 64, route=route)
            owner = Core()
            intent = {"route_id": "route", "client": "opencode", "model": "sample:free",
                      "role": "author", "invocation": "f" * 32}
            original = {"issue_id": "issue", "identifier": "FIX-1", "scope_sha256": "a" * 64,
                        "run": 2, "attempt": 1, "state": "investigate", "phase": "report-unknown",
                        "provider_intent": intent}
            denied = {**original, "attempt": 0, "provider_intent": {**intent, "invocation": "0" * 32}}
            owner._save_settlement(issue, denied)
            env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(Path("src").resolve()), str(_CORE))))
            route_json = json.dumps({**vars(route), "roles": sorted(route.roles)})

            def read_fresh(disposition, binding=route_json):
                subprocess.run([sys.executable, "-c", script, directory, disposition, binding],
                               env=env, check=True, timeout=10)

            read_fresh("unresolved")
            denied.update(phase="complete", provider_outcome="not-invoked")
            owner._save_settlement(issue, denied)
            read_fresh("not-invoked")
            owner._save_settlement(issue, original)
            read_fresh("unresolved")
            before = AuthorFileState("file.md", None, None, None)
            after = AuthorFileState("file.md", "100644", "1" * 64, "2" * 40)
            receipt = NativeAuthorReceipt(
                "issue", "FIX-1", "a" * 64, "investigate", "author", 2, 1, "f" * 32,
                "route", "opencode", "sample:free", "session", route, "f" * 32, "3" * 40,
                (4, 5), (before,), (after,), 4096, True, True,
            )
            original.update(phase="complete", target="independent-review", report_posted=True,
                            session_id="session", provider_receipt={
                                **intent, "session_id": "session",
                                "author_workspace_receipt": encode_native_author_receipt(receipt).decode("ascii"),
                            })
            owner._save_settlement(issue, original)
            for stage in ("independent-review", "publish"):
                owner._save_settlement(issue, {"issue_id": "issue", "state": stage, "run": 2})
                read_fresh("complete")
            read_fresh("mismatch", route_json.replace("sample:free", "other:free"))
