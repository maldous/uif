import asyncio
from dataclasses import replace
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from uif.native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from uif import stokowski_llamacpp_sender as sender_module
from uif.stokowski_llamacpp_sender import LlamaCppSender
from uif.stokowski_native_provider_runner import ModelCall, NativeStage


MODEL = "local-model"
SCOPE = "a" * 64
ARTIFACT = "fixture-author-output.txt"
PINNED_REPORT = Path("/opt/uif-stokowski/native-core-20261113-a1/python/stokowski/report.py")
STAGE = NativeStage("issue", "UIF-1", "investigate", "author", 1, 0, SCOPE, "plan", Path("."))
TURN = TurnKey("issue", "investigate", 1, 0, "operation", "llama.cpp", MODEL)
CALL = ModelCall(TURN, STAGE, "Synthetic prompt", None, None)


def response(*, model=MODEL, finish="stop", status="200 OK", **message):
    body = json.dumps({"id": "chatcmpl-fixture", "model": model, "choices": [{
        "finish_reason": finish,
        "message": {"role": "assistant", "content": "fixture result", **message},
    }]}).encode()
    return f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body


def author_call(*, path="candidate.txt", content="candidate\n"):
    return {"id": "call-fixture", "type": "function", "function": {
        "name": "save_artifact", "arguments": json.dumps({"path": path, "content": content}),
    }}


class LocalLlamaCppSenderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.temp.name) / "workspace"
        self.workspace.mkdir()
        (self.workspace / ".stokowski").mkdir()
        self.stage = replace(STAGE, workspace=self.workspace)
        self.call = replace(CALL, stage=self.stage)

    async def asyncTearDown(self):
        self.temp.cleanup()

    def writable_call(self, assert_current):
        return replace(self.call, stage=replace(self.stage, permission_mode="auto"), assert_current=assert_current)

    async def exchange(self, wire, *, call=None, timeout=1, sender_kwargs=None):
        requests = []
        finished = asyncio.Event()

        async def peer(reader, writer):
            try:
                header = await reader.readuntil(b"\r\n\r\n")
                length = next(line for line in header.splitlines() if line.startswith(b"Content-Length: "))
                body = await reader.readexactly(int(length.split(b":", 1)[1]))
                requests.append((header, json.loads(body)))
                if wire is None:
                    await reader.read()
                else:
                    writer.write(wire)
                    await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()
                finished.set()

        server = await asyncio.start_server(peer, "127.0.0.1", 0)
        async with server:
            active_call = self.call if call is None else call
            sender = LlamaCppSender("127.0.0.1", server.sockets[0].getsockname()[1], MODEL, "author", 32, timeout)
            sender = replace(sender, role=active_call.stage.role, **(sender_kwargs or {}))
            try:
                return await sender(active_call), requests
            finally:
                await asyncio.wait_for(finished.wait(), 1)

    async def test_author_saves_one_fixed_artifact_and_immutable_receipt(self):
        checks = []
        async def current(): checks.append("current")
        content = "candidate\n"
        result, requests = await self.exchange(
            response(finish="tool_calls", content=None, tool_calls=[author_call(path=ARTIFACT, content=content)]),
            call=self.writable_call(current), sender_kwargs={"author_artifact_path": ARTIFACT, "author_scope_sha256": SCOPE})
        self.assertEqual(len(requests), 1)
        _, body = requests[0]
        self.assertEqual(body["tool_choice"], {"type": "function", "function": {"name": "save_artifact"}})
        self.assertEqual(body["tools"][0]["function"]["parameters"]["properties"]["path"], {"type": "string", "const": ARTIFACT})
        artifact = self.workspace / ARTIFACT
        receipt, = (self.workspace / ".stokowski").glob("*.author-receipt.json")
        self.assertEqual(artifact.read_text(), content)
        saved = json.loads(receipt.read_text())
        self.assertEqual(saved["scope_sha256"], SCOPE)
        self.assertEqual(saved["turn"]["invocation"], "operation")
        self.assertEqual(saved["artifact"], {"path": ARTIFACT, "sha256": sha256(content.encode()).hexdigest(), "size_bytes": len(content.encode())})
        self.assertEqual(json.loads(result.text), saved)
        report = json.loads((self.workspace / ".stokowski" / "report.json").read_text())
        self.assertEqual(report["routing"], {"issue": "UIF-1", "state": "investigate", "run": 1})
        self.assertEqual(report["verdict"], "complete")
        self.assertEqual(report["claims"][0]["source"], f".stokowski/{receipt.name}")
        self.assertEqual(report["claims"][0]["evidence"], saved["artifact"]["sha256"])
        self.assertEqual(checks, ["current", "current"])
        self.assertEqual(sorted(path.name for path in self.workspace.iterdir()), [".stokowski", ARTIFACT])
        with self.assertRaises(FileExistsError):
            artifact.open("x")

    @unittest.skipUnless(PINNED_REPORT.is_file(), "pinned Foo Core is unavailable")
    async def test_pinned_core_loads_receipt_derived_author_report_and_transitions(self):
        async def current(): return None
        result, _ = await self.exchange(
            response(finish="tool_calls", content=None, tool_calls=[author_call(path=ARTIFACT)]),
            call=self.writable_call(current), sender_kwargs={"author_artifact_path": ARTIFACT, "author_scope_sha256": SCOPE})
        spec = importlib.util.spec_from_file_location("pinned_stokowski_report", PINNED_REPORT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        loaded = module.load(self.workspace, result.text)
        stored = json.loads((self.workspace / ".stokowski" / "report.json").read_text())
        self.assertEqual(loaded, stored)
        self.assertEqual(module.transition_event(loaded, issue="UIF-1", state="investigate", run=1), "complete")
        self.assertEqual(module.admission_event(loaded, issue="UIF-1", state="investigate", run=1), "report-blocked")

    async def test_existing_artifact_refuses_before_connecting(self):
        async def current(): self.fail("must not call current after preflight refusal")
        (self.workspace / ARTIFACT).write_text("old\n")
        sender = LlamaCppSender("127.0.0.1", 1, MODEL, "author", 32, 1, ARTIFACT, SCOPE)
        with self.assertRaisesRegex(Unavailable, "workspace is unavailable"):
            await sender(self.writable_call(current))

    async def test_invalid_scope_refuses_before_connecting(self):
        async def current(): self.fail("must not call current after preflight refusal")
        sender = LlamaCppSender("127.0.0.1", 1, MODEL, "author", 32, 1, ARTIFACT, SCOPE)
        call = replace(self.writable_call(current), stage=replace(self.stage, permission_mode="auto", scope_sha256="not-a-hash"))
        with self.assertRaisesRegex(Unavailable, "workspace is unavailable"):
            await sender(call)

    async def test_author_rejects_path_escapes_and_multiple_calls_after_send(self):
        async def current(): return None
        for calls in ([author_call(path="../escape")], [author_call(), author_call()]):
            with self.subTest(calls=calls):
                with self.assertRaises(UnconfirmedTurn):
                    await self.exchange(response(finish="tool_calls", content=None, tool_calls=calls),
                                        call=self.writable_call(current), sender_kwargs={"author_artifact_path": ARTIFACT, "author_scope_sha256": SCOPE})

    async def test_plan_author_remains_text_only_and_never_writes(self):
        result, requests = await self.exchange(response())
        self.assertEqual(result, ModelResult(TURN, "chatcmpl-fixture", "fixture result"))
        self.assertNotIn("tools", requests[0][1])
        self.assertFalse((self.workspace / ARTIFACT).exists())

    async def test_revoked_custody_after_send_never_writes(self):
        checks = []
        async def current():
            checks.append("current")
            if len(checks) == 2: raise RuntimeError("custody revoked")
        with self.assertRaises(UnconfirmedTurn):
            await self.exchange(response(finish="tool_calls", content=None, tool_calls=[author_call(path=ARTIFACT)]),
                                call=self.writable_call(current), sender_kwargs={"author_artifact_path": ARTIFACT, "author_scope_sha256": SCOPE})
        self.assertEqual(checks, ["current", "current"])
        self.assertFalse((self.workspace / ARTIFACT).exists())

    async def test_replaced_workspace_after_send_never_writes(self):
        checks = []
        old = self.workspace.with_name("workspace-replaced")
        async def current():
            checks.append("current")
            if len(checks) == 2:
                self.workspace.rename(old)
                self.workspace.mkdir()
        with self.assertRaises(UnconfirmedTurn):
            await self.exchange(response(finish="tool_calls", content=None, tool_calls=[author_call(path=ARTIFACT)]),
                                call=self.writable_call(current), sender_kwargs={"author_artifact_path": ARTIFACT, "author_scope_sha256": SCOPE})
        self.assertEqual(checks, ["current", "current"])
        self.assertFalse((self.workspace / ARTIFACT).exists())
        self.assertFalse((old / ARTIFACT).exists())

    async def test_replaced_metadata_after_send_never_writes(self):
        checks = []
        metadata = self.workspace / ".stokowski"
        old = self.workspace / ".stokowski-replaced"
        async def current():
            checks.append("current")
            if len(checks) == 2:
                metadata.rename(old)
                metadata.mkdir()
        with self.assertRaises(UnconfirmedTurn):
            await self.exchange(response(finish="tool_calls", content=None, tool_calls=[author_call(path=ARTIFACT)]),
                                call=self.writable_call(current), sender_kwargs={"author_artifact_path": ARTIFACT, "author_scope_sha256": SCOPE})
        self.assertEqual(checks, ["current", "current"])
        self.assertFalse((self.workspace / ARTIFACT).exists())
        self.assertFalse(list(metadata.glob("*.author-receipt.json")))
        self.assertFalse(list(old.glob("*.author-receipt.json")))

    async def test_receipt_failure_is_uncertain_and_preserves_possible_artifact_effect(self):
        async def current(): return None
        original = sender_module._atomic_new_file
        def fail_receipt(directory, name, content, temporary):
            if name.endswith(".author-receipt.json"):
                raise OSError("synthetic receipt failure")
            return original(directory, name, content, temporary)
        with patch.object(sender_module, "_atomic_new_file", side_effect=fail_receipt):
            with self.assertRaises(UnconfirmedTurn):
                await self.exchange(response(finish="tool_calls", content=None, tool_calls=[author_call(path=ARTIFACT)]),
                                    call=self.writable_call(current), sender_kwargs={"author_artifact_path": ARTIFACT, "author_scope_sha256": SCOPE})
        self.assertTrue((self.workspace / ARTIFACT).is_file())
        self.assertFalse(list((self.workspace / ".stokowski").glob("*.author-receipt.json")))

    async def test_text_review_remains_tool_free(self):
        review_stage = replace(self.stage, stage="independent-review", role="review")
        review_turn = replace(TURN, stage="independent-review")
        review_call = replace(self.call, stage=review_stage, turn=review_turn)
        result, requests = await self.exchange(response(), call=review_call)
        self.assertEqual(result, ModelResult(review_turn, "chatcmpl-fixture", "fixture result"))
        self.assertNotIn("tools", requests[0][1])

    async def test_invalid_selection_refuses_before_connecting(self):
        sender = LlamaCppSender("127.0.0.1", 1, MODEL, "author", 32, 1)
        for invalid_sender, call in (
            (replace(sender, host="localhost"), self.call), (replace(sender, host="192.0.2.1"), self.call),
            (replace(sender, max_tokens=4097), self.call), (replace(sender, timeout_seconds=float("inf")), self.call),
            (sender, replace(self.call, turn=replace(TURN, model="another-model"))),
            (sender, replace(self.call, stage=replace(self.stage, permission_mode="accept-edits"))),
            (replace(sender, role="publish"), replace(self.call, stage=replace(self.stage, stage="publish", role="publish"), turn=replace(TURN, stage="publish"))),
        ):
            with self.subTest(sender=invalid_sender, stage=call.stage):
                with self.assertRaisesRegex(Unavailable, "Inputs do not identify"):
                    await invalid_sender(call)

    async def test_post_send_failures_remain_uncertain(self):
        for wire in (response(status="429 Too Many Requests"), b"HTTP/1.1 302 Found\r\nLocation: http://192.0.2.1/\r\nContent-Length: 0\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{", b"HTTP/1.1 200 OK\r\nContent-Length: 99999999\r\n\r\n", response(model="different-model"), response(finish="length"), response(tool_calls=[{"id": "tool"}])):
            with self.subTest(wire=wire[:50]):
                with self.assertRaises(UnconfirmedTurn):
                    await self.exchange(wire)

    async def test_response_timeout_closes_connection_and_is_uncertain(self):
        with self.assertRaises(UnconfirmedTurn):
            await self.exchange(None, timeout=0.1)
