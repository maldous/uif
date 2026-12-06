import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

from uif import stokowski_trial_hosted_worker as worker
from uif import stokowski_trial_openrouter_readback as metadata
from uif.native_model_adapter import UnconfirmedTurn
from uif.stokowski_trial_author_transport import TrialAuthorEndpoint, _encode
from uif.stokowski_trial_hosted_capture import CompletionCapture
from uif.stokowski_trial_hosted_transport import (
    OrdinaryHostedEndpoint, OrdinaryHostedReviewBinding, serve_hosted_trial,
)


class HostedCaptureTests(unittest.TestCase):
    def test_ordinary_worker_reserves_original_before_a_lost_completion(self):
        from uif.stokowski_trial_hosted_site import render_worker_unit

        from dataclasses import asdict
        from uif.stokowski_ordinary_openrouter import ExactOpenRouterOffer
        from uif.handoff_store import digest
        from uif.provider_pool import ProviderRoute

        model = "fixture/assess-20261205:free"
        endpoint = OrdinaryHostedEndpoint(Path("/run/uif-ordinary-hosted/assess/worker.sock"), "assess")
        prompt = "synthetic ordinary assess"
        packet = {
            "turn": {"issue_id": "00000000-0000-0000-0000-000000000001", "stage": "assess",
                     "run": 1, "attempt": 0, "invocation": "a" * 32,
                     "runner": "opencode", "model": model},
            "scope": "b" * 64, "prompt": prompt, "prompt_sha256": sha256(prompt.encode()).hexdigest(),
            "offer": asdict(ExactOpenRouterOffer(
                model, model.removesuffix(":free"), "Fixture", "fixture", "assess-eid",
                "assess", "c" * 64, 1, 10,
            )),
        }
        route = ProviderRoute(
            "ordinary-review", "openrouter", "opencode", model,
            "d" * 64, "e" * 64, "f" * 64,
            digest({"model": model, "canonical": model.removesuffix(":free"), "upstream": "Fixture",
                    "provider_slug": "fixture", "endpoint_id": "assess-eid", "role": "review"}),
            "foo", "uif", "maldous/uif", frozenset({"review"}),
        )
        # The ordinary assessment retains its historical route.  An enrolled
        # reviewer must carry an authenticated binding and cannot reuse it.
        review_binding = OrdinaryHostedReviewBinding(route, "0" * 64)
        rendered = render_worker_unit("assess", "/opt/uif-stokowski/disposable/runtime.zip", ordinary=True)
        self.assertIn(b"InaccessiblePaths=-/var/lib/uif-stokowski/native-core-workspaces", rendered)
        self.assertIn(b"RuntimeDirectory=uif-ordinary-hosted/assess", rendered)

        class Peer:
            def __init__(self, server):
                self.server = server

            def __getattr__(self, name):
                return getattr(self.server, name)

            def getsockopt(self, *args):
                return struct.pack("iII", os.getpid(), 1000, 1000)

        def exchange(request, root):
            client, server = socket.socketpair()
            with client, server:
                client.sendall(_encode(request))
                client.shutdown(socket.SHUT_WR)
                serve_hosted_trial(Peer(server), endpoint, "assess", model, os.getpid,
                                   lambda: True, capture=CompletionCapture(root))

        with TemporaryDirectory() as tmp, patch(
            "uif.stokowski_trial_hosted_transport.run_ordinary_readonly",
            side_effect=UnconfirmedTurn("hosted-http-unconfirmed"),
        ) as submit:
            root = Path(tmp)
            with self.assertRaisesRegex(UnconfirmedTurn, "hosted-http-unconfirmed"):
                exchange(packet, root)
            self.assertTrue((root / ("a" * 32 + ".intent")).is_file())
            with self.assertRaisesRegex(UnconfirmedTurn, "hosted-original-already-captured"):
                exchange(packet, root)
            submit.assert_called_once()
        self.assertFalse(review_binding.current_for("review", ExactOpenRouterOffer(
            model, model.removesuffix(":free"), "Other", "fixture", "assess-eid", "review", "c" * 64, 1, 10,
        ), 1))

    def test_retained_socket_result_uses_no_second_post_and_loads_in_real_core(self):
        try:
            from stokowski import publication
            from stokowski.models import RunAttempt
            from stokowski.orchestrator import Orchestrator
            from stokowski.report import admission_event, load
        except ImportError:
            self.skipTest("requires installed native Core on PYTHONPATH")

        model = metadata.EXACT_MODEL
        operation = "a" * 32
        prompt = "disposable evidence"
        packet = {
            "turn": {"issue_id": "fixture", "stage": "assess", "run": 8, "attempt": 0,
                     "invocation": operation, "runner": "opencode", "model": model},
            "scope": "b" * 64, "prompt": prompt, "prompt_sha256": sha256(prompt.encode()).hexdigest(),
        }
        source = {"repo": "maldous/uif", "ref": "refs/heads/develop", "commit": "c" * 40}
        report = {
            "summary": "Disposable assessment", "verdict": "complete",
            "claims": [{"claim": "fixture", "evidence": "fixture file", "source": "disposable repo"}],
            "routing": {"issue": "FIXTURE", "state": "assess", "run": 8, "actionable": True,
                        "ownership_clear": True, "deferred": False, "owner_pause": False,
                        "uncertain_effects": False, "missing_inputs": [],
                        "continuation": "investigate", "working_source": source},
        }
        content = "```json\n" + json.dumps(report) + "\n```"
        generation = {"id": "gen-capture", "model": model, "provider_name": "Baidu", "total_cost": 0}
        response = {"id": generation["id"], "model": model, "provider": "Baidu", "usage": {"cost": 0},
                    "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": content}}]}
        endpoint = TrialAuthorEndpoint(Path("/unused"), 883, os.getuid(), "fixture", "b" * 64)
        key = b"fixture"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "openrouter-api-key").write_bytes(key)
            with (
                patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": tmp}),
                patch.object(worker, "_READONLY_UID", os.geteuid()),
                patch.object(worker, "KEY_SHA256", sha256(key).hexdigest()),
                patch.object(metadata, "KEY_SHA256", sha256(key).hexdigest()),
                patch.object(worker, "eligible", return_value=True),
                patch.object(worker, "observe"),
                patch.object(worker, "HTTPSConnection") as connect,
                patch.object(metadata.time, "sleep"),
                patch.object(metadata, "_get", side_effect=[
                    metadata.MetadataStatus(404), metadata.MetadataStatus(404), generation,
                ]),
            ):
                client_http = connect.return_value
                client_http.getresponse.return_value.status = 200
                client_http.getresponse.return_value.read.return_value = json.dumps(response).encode()

                def exchange(request, capture):
                    client, server = socket.socketpair()
                    with client, server:
                        client.sendall(_encode(request))
                        client.shutdown(socket.SHUT_WR)
                        serve_hosted_trial(server, endpoint, "assess", model, os.getpid,
                                           lambda: True, capture=capture)
                        return json.loads(client.recv(64 * 1024))

                with self.assertRaisesRegex(UnconfirmedTurn, "hosted-generation-unconfirmed"):
                    exchange(packet, CompletionCapture(root))
                self.assertTrue((root / (operation + ".json")).is_file())
                with self.assertRaisesRegex(UnconfirmedTurn, "hosted-original-already-captured"):
                    exchange(packet, CompletionCapture(root))
                result = exchange({**packet, "action": "completion-readback"}, CompletionCapture(root))
                self.assertEqual(result["generation"], generation)
                parsed = load(root, result["response"]["choices"][0]["message"]["content"])
                self.assertEqual(admission_event(parsed, issue="FIXTURE", state="assess", run=8), "complete")
                self.assertEqual(parsed["routing"]["working_source"], source)
                client_http.request.assert_called_once()

                issue = NS(id="fixture", identifier="FIXTURE", title="Disposable", description="Fixture",
                           state="Blocked", blocked_by=[])
                attempt = RunAttempt(issue_id=issue.id, issue_identifier=issue.identifier,
                                     state_name="assess", status="succeeded")
                attempt.result_text = result["response"]["choices"][0]["message"]["content"]
                attempt.session_id = result["generation"]["id"]
                attempt.settlement_record = {"phase": "report-unknown"}
                attempt.admission_context = publication.human_context([])
                attempt.admission_state = "blocked"
                stage_cfg = NS(publication=None, admission_review=True,
                               transitions={"complete": "investigate", "report-blocked": "delivery-exception"})
                target = Path(".stokowski/settlement.json")
                posted = []

                async def post_comment(issue_id, body):
                    self.assertEqual(issue_id, issue.id)
                    self.assertEqual(publication.read(root, target)["expected_report_body"], body)
                    posted.append({"id": "disposable-comment", "body": body})
                    return "disposable-comment"

                core = NS(
                    _ensure_linear_client=lambda: NS(post_comment=post_comment),
                    _issue_state_runs={issue.id: 8}, _states_for=lambda _: {"assess": stage_cfg},
                    _workflow_name_for=lambda _: "default", project_name="UIF",
                    _publication_current_issue=AsyncMock(return_value=issue),
                    _publication_comments=AsyncMock(return_value=[]),
                    cfg=NS(terminal_linear_states=lambda: ["Done"], delivery={"repo": "maldous/uif"}),
                    ledger=NS(record_stage=lambda **_: None), _publication_receipts={},
                    _save_settlement=lambda _, row: publication.save(root, target, row),
                    _apply_classification_label=AsyncMock(),
                )
                core._completion_event = Orchestrator._completion_event.__get__(core)
                asyncio.run(Orchestrator._publish_run_report(core, issue, attempt, root, "assess"))
                frozen = publication.read(root, target)
                self.assertEqual(frozen["post_disposition"]["event"], "complete", attempt.error)
                self.assertEqual(frozen["post_disposition"]["target"], "investigate")
                working = publication._read_working_source(root)
                self.assertEqual(working["selection"], source)
                self.assertEqual(publication.working_source_readback(working, posted), "disposable-comment")


                blocked_root = root / "unknown-dependency"
                blocked_root.mkdir()
                locator = {"identifier": "FIXTURE-DEPENDENCY", "comment_id": "disposable-source"}
                unknown = {**locator, "known": False}
                attempt.report_posted = False
                attempt.settlement_record = {"phase": "report-unknown"}
                attempt.assessed_input = {
                    "dependency_sources": [locator], "dependency_observations": [unknown],
                }
                core._dependency_input_snapshot = AsyncMock(return_value=([unknown], []))
                core._save_settlement = lambda _, row: publication.save(blocked_root, target, row)

                async def post_blocked(_issue_id, body):
                    self.assertEqual(publication.read(blocked_root, target)["expected_report_body"], body)
                    self.assertNotIn(publication.WORKING_SOURCE_MARKER, body)
                    return "disposable-blocked-comment"

                core._ensure_linear_client = lambda: NS(post_comment=post_blocked)
                asyncio.run(Orchestrator._publish_run_report(core, issue, attempt, blocked_root, "assess"))
                frozen_blocked = publication.read(blocked_root, target)
                self.assertEqual(frozen_blocked["post_disposition"]["event"], "report-blocked")
                self.assertIn("Explicit dependency input unavailable", attempt.error)
                self.assertFalse((blocked_root / publication.WORKING_SOURCE).exists())
