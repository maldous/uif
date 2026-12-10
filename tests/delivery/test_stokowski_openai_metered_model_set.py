import asyncio
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import os
import json
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from uif.native_model_adapter import OpenAIAssessTerminalFailure, TurnKey, Unavailable
from uif.openai_quota_admission import ApiRoute
from uif import stokowski_openai_metered_assess as metered


class MeteredModelSetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        state = Path(self.temp.name) / "state"
        state.mkdir(mode=0o700)
        self.instant = datetime(2026, 12, 9, 23, 59, 50, tzinfo=timezone.utc)
        self.store = metered.MeteredResponsesLedger(state, now=lambda: self.instant)
        self.route = ApiRoute("org", "project", "a" * 64, "gpt-6-luna", "responses.create")
        self.path = Path(self.temp.name) / "owner.sock"

        self.key_available = True
        await self.mount(enrolled_route=self.route)

    async def mount(self, *, resolve_admitted=None, **scope):
        def effect(*args):
            self.fail("Readback must not request authorization")
        def credential(route):
            return "fixture_local_key_abcdefgh" if self.key_available else None

        self.handler = metered.bind_metered_owner_connection(
            core_uid=os.getuid(), current_core_pid=os.getpid, resolve_admitted=resolve_admitted or effect,
            store=self.store, resolve_owner_credential=credential, **scope,
        )
        self.server = await asyncio.start_unix_server(self.handler, self.path)
        self.addAsyncCleanup(self.server.wait_closed)
        self.addCleanup(self.server.close)

    def options(self, *, pid=os.getpid):
        return {"socket_path": self.path, "owner_uid": os.getuid(), "current_owner_pid": pid}

    async def test_complete_set_and_legacy_share_one_exact_cap_without_a_write(self):
        # A separately priced but unenrolled model has no owner sender.
        with patch.dict(metered.PRICE_BOUNDS, {"extra-priced": (1, 1, 1, 1)}):
            rows = await metered.read_metered_model_set(**self.options())
            singleton = await metered.read_metered_budget(**self.options())
        self.assertEqual(rows, (singleton,))
        self.assertEqual(singleton["models"], ["gpt-6-luna"])
        self.assertEqual(singleton["daily_limit_microusd"], 1_000_000)
        self.assertEqual(singleton["remaining_microusd"], 1_000_000)
        self.assertEqual(singleton["until"], self.instant.timestamp() + 10)
        self.assertTrue(singleton["usable"])
        with self.store._open() as db:
            self.assertEqual(db.execute("select count(*) from original").fetchone(), (0,))

    async def test_wrong_owner_process_is_refused(self):
        with self.assertRaises(Unavailable):
            await metered.read_metered_model_set(**self.options(pid=lambda: os.getpid() + 1))

    async def test_unready_credential_is_not_selectable(self):
        self.key_available = False
        self.assertFalse((await metered.read_metered_model_set(**self.options()))[0]["usable"])

    async def test_multiple_owner_approved_models_share_one_budget(self):
        second = ApiRoute("org", "project", "a" * 64, "extra-priced", "responses.create")
        with patch.dict(metered.PRICE_BOUNDS, {"extra-priced": (1, 1, 1, 1)}):
            self.server.close()
            await self.server.wait_closed()
            self.path.unlink(missing_ok=True)
            await self.mount(enrolled_routes=(self.route, second))
            rows = await metered.read_metered_model_set(**self.options())
            self.assertEqual([row["model"] for row in rows], ["extra-priced", "gpt-6-luna"])
            self.assertEqual({row["remaining_microusd"] for row in rows}, {1_000_000})
            self.assertEqual({row["observed_at"] for row in rows}, {rows[0]["observed_at"]})
            self.assertEqual(await metered.read_metered_budget(**self.options()), rows[1])
            for wrong in (ApiRoute("org", "project", "b" * 64, "extra-priced", "responses.create"),
                          ApiRoute("org", "other", "a" * 64, "extra-priced", "responses.create"),
                          self.route):
                with self.assertRaises(ValueError):
                    metered.bind_metered_owner_connection(
                        core_uid=os.getuid(), current_core_pid=os.getpid, resolve_admitted=lambda *_: None,
                        store=self.store, resolve_owner_credential=lambda *_: None,
                        enrolled_routes=(self.route, wrong))

    async def test_exact_digest_observe_only_returns_retained_report_without_prompt(self):
        turn = TurnKey("11111111-1111-1111-1111-111111111111", "assess", 1, 0,
                       "operation", "responses", self.route.model)
        req = metered.ResponsesRequest(turn, self.route, self.instant,
                                      metered.metered_body(self.route.model, "never retained here", 32))
        attempt, original = metered._ids(req)
        locator = {"schema": "uif.openai-metered-assess.original/1", "operation": turn.invocation,
                   "attempt_key": attempt, "original": original, "model": self.route.model,
                   "max_output_tokens": 32}
        async def lookup(handle=locator):
            return await metered.observe_metered_assess_original(**self.options(), locator=handle, turn=turn)
        self.assertIsNone(await lookup())
        body = json.dumps({"service_tier": "default", "object": "response", "model": self.route.model,
                           "status": "completed", "id": "resp_exact", "usage": {"output_tokens": 4},
                           "output": [{"type": "message", "role": "assistant", "status": "completed",
                                       "content": [{"type": "output_text", "text": '{"safe":true}'}]}]}).encode()
        with self.store._open() as db:
            db.execute("INSERT INTO original VALUES (?,?,?,?,?,?,'terminal',?,?,?)",
                       (attempt, original, "org", "project", self.instant.timestamp(), 55,
                        200, body, sha256(body).hexdigest()))
        self.key_available = False
        result = await lookup()
        self.assertEqual(result.session_id, "resp_exact")
        self.assertEqual(result.turn, turn)
        self.assertIsNone(await lookup(dict(locator, original="b" * 64)))
        with self.store._open() as db:
            self.assertEqual(db.execute("select count(*) from original").fetchone(), (1,))

    async def test_retired_model_readback_uses_persisted_binding_not_current_roster(self):
        turn = TurnKey("11111111-1111-1111-1111-111111111111", "assess", 1, 0,
                       "retired-operation", "responses", self.route.model)
        req = metered.ResponsesRequest(turn, self.route, self.instant + timedelta(seconds=5),
                                      metered.metered_body(self.route.model, "private fixture", 32))
        attempt, original = metered._ids(req)
        upper, _ = self.store.reserve_metered(req)
        self.assertTrue(self.store.mark_metered_entered(req, upper))
        body = json.dumps({"service_tier": "default", "object": "response", "model": self.route.model,
                           "status": "completed", "id": "resp_retired", "usage": {"output_tokens": 4},
                           "output": [{"type": "message", "role": "assistant", "status": "completed",
                                       "content": [{"type": "output_text", "text": '{"safe":true}'}]}]}).encode()
        self.store.retain_metered(metered.ResponsesReply(req, 200, body))
        other = ApiRoute("org", "project", "a" * 64, "extra-priced", "responses.create")
        self.server.close()
        await self.server.wait_closed()
        self.path.unlink(missing_ok=True)
        with patch.dict(metered.PRICE_BOUNDS, {"extra-priced": (1, 1, 1, 1)}, clear=True):
            await self.mount(enrolled_route=other)
            self.key_available = False
            locator = {"schema": "uif.openai-metered-assess.original/1", "operation": turn.invocation,
                       "attempt_key": attempt, "original": original, "model": self.route.model,
                       "max_output_tokens": 32}
            result = await metered.observe_metered_assess_original(
                **self.options(), locator=locator, turn=turn)
            self.assertEqual(result.session_id, "resp_retired")
            wrong_turn = TurnKey(turn.issue_id, turn.stage, turn.run, turn.attempt,
                                 turn.invocation, turn.runner, other.model)
            self.assertIsNone(await metered.observe_metered_assess_original(
                **self.options(), locator=dict(locator, model=other.model), turn=wrong_turn))
            with self.store._open() as db:
                # Emulate an exact legacy terminal row with no new metadata.
                db.execute("DELETE FROM metered_original_model WHERE attempt_key=?", (attempt,))
            self.assertEqual(await metered.observe_metered_assess_original(
                **self.options(), locator=locator, turn=turn), result)
        with self.store._open() as db:
            self.assertEqual(db.execute("select count(*) from original").fetchone(), (1,))

    async def test_exact_observe_distinguishes_terminal_failure_and_does_not_refund(self):
        cases = [(429, b'{"error":{"message":"fixture"}}', "http-error")]
        for reason in ("failed", "incomplete"):
            cases.append((200, json.dumps({"object": "response", "model": self.route.model,
                         "id": "resp_error", "status": reason, "service_tier": "default"}).encode(),
                          "provider-" + reason))
        for run, (status, body, reason) in enumerate(cases, start=1):
            with self.subTest(reason=reason):
                turn = TurnKey("11111111-1111-1111-1111-111111111111", "assess", run, 0,
                               "failed-operation", "responses", self.route.model)
                req = metered.ResponsesRequest(turn, self.route, self.instant + timedelta(seconds=5),
                                              metered.metered_body(self.route.model, "protected fixture", 32))
                attempt, original = metered._ids(req)
                # Different fixtures use independently entered operations; leave
                # the cumulative ledgers untouched after observing each one.
                with self.store._open() as db:
                    db.execute("INSERT INTO original VALUES (?,?,?,?,?,?,'terminal',?,?,?)",
                               (attempt, original, "org", "project", self.instant.timestamp(), 55,
                                status, body, sha256(body).hexdigest()))
                    db.execute("INSERT INTO metered_original_model VALUES (?,?)", (attempt, self.route.model))
                locator = {"schema": "uif.openai-metered-assess.original/1", "operation": turn.invocation,
                           "attempt_key": attempt, "original": original, "model": self.route.model,
                           "max_output_tokens": 32}
                before = self.store.budget(now=self.instant)
                result = await metered.observe_metered_assess_original(
                    **self.options(), locator=locator, turn=turn)
                self.assertEqual(result, OpenAIAssessTerminalFailure(turn, attempt, original, status,
                                                                    sha256(body).hexdigest(), reason))
                self.assertIsNone(await metered.observe_metered_assess_original(
                    **self.options(), locator=dict(locator, original="b" * 64), turn=turn))
                self.assertEqual(before, self.store.budget(now=self.instant))

    def test_unknown_200_envelopes_are_not_failure_evidence(self):
        turn = TurnKey("11111111-1111-1111-1111-111111111111", "assess", 1, 0,
                       "failure-check", "responses", self.route.model)
        for partial in (b"not-json", b'{"status":"failed"}', b'{"object":"response","status":"queued"}'):
            self.assertIsNone(metered._terminal_assess_failure(
                metered.ResponsesReply(None, 200, partial), {"model": self.route.model}, turn))

    async def test_credential_unavailable_never_reserves_after_valid_approval(self):
        self.server.close()
        await self.server.wait_closed()
        self.path.unlink(missing_ok=True)
        async def grant(req, proof):
            return metered.MeteredAssessAdmission(
                req, proof.claim_receipt_sha256, proof.scope_sha256, 32)
        await self.mount(enrolled_route=self.route, resolve_admitted=grant)
        self.key_available = False
        turn = TurnKey("11111111-1111-1111-1111-111111111111", "assess", 2, 0,
                       "approval-operation", "responses", self.route.model)
        req = metered.ResponsesRequest(turn, self.route, self.instant + timedelta(seconds=5),
                                      metered.metered_body(self.route.model, "approved fixture", 32))
        proof = metered.MeteredNativeProof("a" * 64, "b" * 64, "c" * 64)
        reader, writer = await asyncio.open_unix_connection(self.path)
        try:
            await metered._write(writer, {"action": "reserve-metered",
                                          "request": metered._request_wire(req),
                                          "proof": asdict(proof)})
            self.assertEqual(await reader.read(), b"")
        finally:
            writer.close()
            await writer.wait_closed()
        with self.store._open() as db:
            self.assertEqual(db.execute("select count(*) from original").fetchone(), (0,))
