import asyncio
from dataclasses import replace
import json
from pathlib import Path
import unittest

from uif.native_model_adapter import ModelResult, TurnKey, Unavailable, UnconfirmedTurn
from uif.stokowski_llamacpp_sender import LlamaCppSender
from uif.stokowski_native_provider_runner import ModelCall, NativeStage


MODEL = "local-model"
STAGE = NativeStage("issue", "UIF-1", "investigate", "author", 1, 0, "scope", "plan", Path("."))
TURN = TurnKey("issue", "investigate", 1, 0, "operation", "llama.cpp", MODEL)
CALL = ModelCall(TURN, STAGE, "Synthetic prompt", None, None)


def response(*, model=MODEL, finish="stop", status="200 OK", **message):
    body = json.dumps({
        "id": "chatcmpl-fixture", "model": model, "choices": [{
            "finish_reason": finish,
            "message": {"role": "assistant", "content": "fixture result", **message},
        }],
    }).encode()
    return f"HTTP/1.1 {status}\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body


class LocalLlamaCppSenderTests(unittest.IsolatedAsyncioTestCase):
    async def exchange(self, wire, *, timeout=1):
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
            sender = LlamaCppSender("127.0.0.1", server.sockets[0].getsockname()[1],
                                    MODEL, "author", 32, timeout)
            try:
                return await sender(CALL), requests
            finally:
                await asyncio.wait_for(finished.wait(), 1)

    async def test_one_exact_request_and_correlated_terminal(self):
        result, requests = await self.exchange(response())

        self.assertEqual(result, ModelResult(TURN, "chatcmpl-fixture", "fixture result"))
        self.assertEqual(len(requests), 1)
        header, body = requests[0]
        self.assertTrue(header.startswith(b"POST /v1/chat/completions HTTP/1.1\r\n"))
        self.assertEqual(body, {
            "model": MODEL, "messages": [{"role": "user", "content": "Synthetic prompt"}],
            "max_tokens": 32, "stream": False,
        })

    async def test_invalid_selection_refuses_before_connecting(self):
        sender = LlamaCppSender("127.0.0.1", 1, MODEL, "author", 32, 1)
        for invalid_sender, call in (
            (replace(sender, host="localhost"), CALL),
            (replace(sender, host="192.0.2.1"), CALL),
            (replace(sender, max_tokens=4097), CALL),
            (replace(sender, timeout_seconds=float("inf")), CALL),
            (sender, replace(CALL, turn=replace(TURN, model="another-model"))),
            (sender, replace(CALL, stage=replace(STAGE, permission_mode="accept-edits"))),
            (replace(sender, role="publish"),
             replace(CALL, stage=replace(STAGE, stage="publish", role="publish"),
                     turn=replace(TURN, stage="publish"))),
        ):
            with self.subTest(sender=invalid_sender, stage=call.stage):
                with self.assertRaisesRegex(Unavailable, "Inputs do not identify"):
                    await invalid_sender(call)

    async def test_post_send_failures_remain_uncertain(self):
        for wire in (
            response(status="429 Too Many Requests"),
            b"HTTP/1.1 302 Found\r\nLocation: http://192.0.2.1/\r\nContent-Length: 0\r\n\r\n",
            b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{",
            b"HTTP/1.1 200 OK\r\nContent-Length: 99999999\r\n\r\n",
            response(model="different-model"),
            response(finish="length"),
            response(tool_calls=[{"id": "tool"}]),
        ):
            with self.subTest(wire=wire[:50]):
                with self.assertRaises(UnconfirmedTurn):
                    await self.exchange(wire)

    async def test_response_timeout_closes_connection_and_is_uncertain(self):
        with self.assertRaises(UnconfirmedTurn):
            await self.exchange(None, timeout=0.1)
