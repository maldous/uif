"""Fresh clients, disposable real journal and injected HTTP responses only."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import time
import unittest

import test_recovery_policy as fixture
from test_route_allowlist import Reply, endpoint
from uif import service, worker
from uif.engine import InferenceAccountingPending


A, B = fixture.A, fixture.B
C = (A[0], B[1])


class DeliveryHistory(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        fx = self.fx = fixture.Recovery()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.recovery_only()
        fx.approval["recovery_only"]["pairs"].append([*C, "Second Vendor"])
        self.f = fx.f
        self.f.endpoints[C[0]].append(endpoint(C[1], provider_name="Second Vendor", model_id=C[0]))
        self.root = fx.grant.parent / "journal"
        self.journal = service.Journal(self.root, fx.cfg, bootstrap=True)
        self.addCleanup(lambda: self.journal.close())
        now = service.stamp()
        self.journal.activate(dict(server_time=now, cursor=now, existing_ids=[]))
        fx.identity["generation"] = self.journal.generation
        fx.save()
        fx.op.update(attempt=1, owner=self.journal.generation, building=True)
        with self.journal.db as db:
            db.execute("insert into operations values(?,?,?)", ("issue", "build", json.dumps(fx.op)))

    def client(self):
        fx = self.fx
        client = self.f.router(route_allowlist=fx.cfg["inference_routes"])
        client.record = lambda event: self.journal.event(fx.op, **event)
        service.restrict_delivery(client, self.journal, fx.source, fx.cfg, fx.cfg,
                                  fx.op, "example/source", {fixture.DOC})
        return client

    def reopen(self):
        self.journal.close()
        self.journal = service.Journal(self.root, self.fx.cfg)
        self.fx.op["attempt"] += 1
        self.journal.save(self.fx.op)
        self.f.sent.clear()

    def review_with_bad_reply(self, mismatch=False, *, spare=True):
        client = self.client()
        client.probe()
        self.assertEqual(self.f.sent, [A, B])
        original = self.f.capture

        def bad_tool(method, *args):
            original(method, *args)
            if method != "POST":
                return
            result = json.loads(self.f.reply.getvalue())
            fn = result["choices"][0]["message"]["tool_calls"][0]["function"]
            if fn["name"] == "review":
                fn["arguments"] = json.dumps({"findings": []})
                if self.f.sent[-1] == B:
                    fn.update({"name": "other"} if mismatch else {"arguments": "{"})
                self.f.reply = Reply(result)

        self.f.capture = bad_tool
        endpoints = self.f.endpoints[A[0]]
        if not spare:
            self.f.endpoints[A[0]] = [row for row in endpoints if row["tag"] != C[1]]
        try:
            if spare:
                self.assertEqual(client.ask("review", "fixture", {}, worker._REVIEW), {"findings": []})
            else:
                with self.assertRaises(worker.CapacityError):
                    client.ask("review", "fixture", {}, worker._REVIEW)
        finally:
            self.f.capture = original
            self.f.endpoints[A[0]] = endpoints
        self.assertEqual(self.f.sent, [A, B, B] + ([C, C] if spare else []))

    def failed_review(self, mismatch=False):
        # Exhaust this attempt, then restore the spare endpoint for the next one.
        self.review_with_bad_reply(mismatch, spare=False)

    def assert_same_attempt(self, failure):
        events = [json.loads(row[0]) for row in self.journal.db.execute(
            "select data from events order by seq")]
        self.assertEqual([e["outcome"] for e in events[1::2]], [
            "throttled", "tool_response", failure, "tool_response", "tool_response"])
        self.assertEqual(events[5]["cost"], 0)
        self.assertEqual([e["stage"] for e in events[-4::2]], ["probe", "review"])
        self.assertEqual({e["attempt"] for e in events}, {1})
        self.assertEqual({e["operation"] for e in events}, {"op"})
        self.assertEqual(len({e["request_id"] for e in events}), 5)
        self.assertEqual([e["request_id"] for e in events[::2]],
                         [e["request_id"] for e in events[1::2]])
        self.journal.require_inference_clear(self.fx.op)

    def test_accounted_malformed_task_probes_and_uses_spare_immediately(self):
        self.review_with_bad_reply()
        self.assert_same_attempt("malformed tool response")

    def test_accounted_mismatch_probes_and_uses_spare_immediately(self):
        self.review_with_bad_reply(mismatch=True)
        self.assert_same_attempt("tool mismatch")

    def test_unrecorded_bad_response_cannot_rotate(self):
        client = self.client()
        client.probe()
        original = client.record

        def record(event):
            if event["outcome"] == "tool mismatch":
                raise OSError("result unavailable")
            original(event)

        client.record = record
        # The default fixture sends paths instead of the review tool's findings.
        with self.assertRaisesRegex(worker.WorkerError, "cannot record inference attempt"):
            client.ask("review", "fixture", {}, worker._REVIEW)
        self.assertEqual(self.f.sent, [A, B, B])
        with self.assertRaises(InferenceAccountingPending):
            self.journal.require_inference_clear(self.fx.op)

    def test_missing_secondary_endpoint_uses_spare_without_disclosure_to_missing_pair(self):
        self.f.endpoints[B[0]] = []
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, C, C])

    def test_unavailable_secondary_uses_spare(self):
        self.f.endpoints[B[0]][0]["status"] = 1
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, C, C])

    def test_absent_secondary_model_uses_spare(self):
        self.f.models = [row for row in self.f.models if row["id"] != B[0]]
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, C, C])

    def test_secondary_backoff_prevents_spare(self):
        self.f.throttled.add(B)
        original = self.f.capture

        def backoff(method, *args):
            original(method, *args)
            if method == "POST" and self.f.sent[-1] == B:
                self.fx.headers = {"Retry-After": "120"}

        self.f.capture = backoff
        with self.assertRaises(worker.CapacityError):
            self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, B])
        row = json.loads(self.journal.db.execute("select body from operations").fetchone()[0])
        self.assertGreater(row["provider_not_before"], time.time())

    def test_elapsed_retry_after_reorders_only_after_new_ordinary_throttle(self):
        self.f.throttled.add(B)
        original = self.f.capture

        def backoff(method, *args):
            original(method, *args)
            if method == "POST" and self.f.sent[-1] == B:
                self.fx.headers = {"Retry-After": "0"}

        self.f.capture = backoff
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.assertEqual(self.f.sent, [A, B])
        self.fx.headers = {}
        self.f.capture = original
        self.reopen()
        client = self.client()
        self.assertEqual(client._ordered[0][0], A)
        self.assertFalse(self.f.sent)
        client.probe()
        self.assertEqual(self.f.sent, [A, C])

    def test_malformed_secondary_history_survives_an_elapsed_retry_after(self):
        self.failed_review()
        self.reopen()
        self.f.throttled.add(C)
        self.fx.headers = {"Retry-After": "0"}
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.assertEqual(self.f.sent, [C])
        self.fx.headers = {}
        self.reopen()
        client = self.client()
        self.assertEqual(client._ordered[0][0], A)
        self.assertEqual(client.stage_evidence[B, "review"][0], "malformed tool response")
        self.assertNotIn((A, None), client.stage_evidence)
        self.assertFalse(self.f.sent)

    def test_missing_ordinary_alone_never_opens_recovery(self):
        self.f.endpoints[A[0]] = self.f.endpoints[A[0]][1:]
        with self.assertRaises(worker.CapacityError):
            self.f.ask(self.client())
        self.assertFalse(self.f.sent)

    def test_exhaustion_tries_each_recovery_pair_once(self):
        self.f.throttled.update((B, C))
        with self.assertRaises(worker.CapacityError):
            self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, B, C])

    def test_grant_bound_429_and_malformed_review_survive_reopen(self):
        self.failed_review()
        events = [json.loads(raw) for raw, in self.journal.db.execute("select data from events order by seq")]
        self.assertEqual(len(events), 6)
        self.assertEqual({e["grant_sha256"] for e in events}, {sha256(self.fx.grant.read_bytes()).hexdigest()})
        self.assertEqual(events[-1]["outcome"], "malformed tool response")
        self.assertEqual(events[-1]["cost"], 0)
        self.assertEqual(events[-1]["contract_check"], "arguments_json")
        self.reopen()
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [C, C])  # A fresh probe precedes disclosure.

    def test_legacy_and_unknown_contract_diagnostics_after_restart(self):
        self.failed_review()
        self.reopen()
        db = self.journal.db
        event = json.loads(db.execute("select data from events where seq=6").fetchone()[0])
        for code, expected in (("arguments_json", C), (None, C), ("arbitrary", A), ("model", A)):
            with self.subTest(code=code), db:
                changed = dict(event)
                if code is None:
                    changed.pop("contract_check")
                else:
                    changed["contract_check"] = code
                db.execute("update events set data=? where seq=6", (json.dumps(changed),))
                client = self.client()
                self.assertEqual(client._ordered[0][0], expected)
                if expected == C:
                    row, = [r for r in client.stage_inventory("review") if r["route"] == B]
                    self.assertEqual(row["contract_check"], code)
                    self.assertEqual(row["outcome"], "malformed tool response")
                    self.assertTrue(all(r["outcome"] == "unknown"
                                        for r in client.stage_inventory("implement")))
        self.assertFalse(self.f.sent)

    def test_exhausted_tool_mismatch_survives_reopen(self):
        self.failed_review(mismatch=True)
        self.reopen()
        self.client().probe()
        self.assertEqual(self.f.sent, [C])

    def test_changed_grant_bytes_never_inherit_permission(self):
        self.failed_review()
        self.reopen()
        with self.fx.grant.open("ab") as handle:
            handle.write(b"\n")
        self.client().probe()
        self.assertEqual(self.f.sent, [A, B])

    def test_missing_intent_or_legacy_grant_cannot_activate_recovery(self):
        self.failed_review()
        self.reopen()
        with self.journal.db as db:
            db.execute("delete from events where seq=1")
        self.assertEqual(self.client()._ordered[0][0], A)
        with self.journal.db as db:
            db.execute("update events set data=json_remove(data,'$.grant_sha256')")
        self.assertEqual(self.client()._ordered[0][0], A)

    def test_pending_or_active_backoff_prevents_historical_selection(self):
        self.failed_review()
        self.reopen()
        for extra in ({"provider_not_before": time.time() + 60}, {"inference_pending": {"stage": "review"}}):
            with self.journal.db as db:
                db.execute("update operations set body=?", (json.dumps(self.fx.op | extra),))
            with self.assertRaises(service.Hold):
                self.client()
        self.assertFalse(self.f.sent)

    def test_backoff_without_plain_throttle_never_activates_secondary(self):
        self.fx.headers = {"Retry-After": "60"}
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.reopen()
        self.assertEqual(self.client()._ordered[0][0], A)
        self.assertFalse(self.f.sent)

    def test_billing_and_grant_checks_still_apply_to_alternative(self):
        self.failed_review()
        self.reopen()
        self.f.billing = True
        with self.assertRaises(worker.UnexpectedBilling):
            self.client().probe()
        self.assertFalse(self.f.sent)
        self.f.billing = False
        client = self.client()
        self.fx.grant.unlink()
        with self.assertRaises(worker.CapacityError):
            client.probe()
        self.assertFalse(self.f.sent)

    def interrupted_grant(self, remove):
        self.failed_review()
        self.reopen()
        saved = self.fx.grant.read_bytes()
        if remove:
            self.fx.grant.unlink()
        else:
            self.fx.grant.write_bytes(saved + b"\n")
        self.f.throttled.clear()
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, A])
        self.reopen()
        self.fx.grant.write_bytes(saved)
        self.fx.grant.chmod(0o600)
        self.client().probe()
        self.assertEqual(self.f.sent, [A])

    def test_restoring_bytes_after_different_grant_does_not_revive_old_throttle(self):
        self.interrupted_grant(False)

    def test_restoring_bytes_after_unrestricted_call_does_not_revive_old_throttle(self):
        self.interrupted_grant(True)

    def test_contradictory_throttle_or_wrong_provider_cannot_open_recovery(self):
        self.failed_review()
        self.reopen()
        db = self.journal.db
        for seq, update in ((2, {"action": "verify_provider_identity"}), (2, {"provider": "Other"}),
                            (4, {"provider": "Other"}), (2, {"endpoint": B[1]}),
                            (2, {"request_id": "f" * 32}), (2, {"request_id_source": "external"})):
            with self.subTest(change=update), db:
                (raw,) = db.execute("select data from events where seq=?", (seq,)).fetchone()
                db.execute("update events set data=? where seq=?", (json.dumps(json.loads(raw) | update), seq))
                self.assertEqual(self.client()._ordered[0][0], A)
                db.execute("update events set data=? where seq=?", (raw, seq))

    def test_malformed_ordinary_does_not_authorize_recovery(self):
        self.f.throttled.clear()
        original = self.f.capture

        def bad_probe(method, *args):
            original(method, *args)
            if method == "POST":
                self.f.reply = Reply(dict(provider="First Vendor", model=A[0],
                                          usage=dict(cost=0, is_byok=False), choices=[]))

        self.f.capture = bad_probe
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.assertEqual(self.f.sent, [A])
        self.reopen()
        self.f.capture = original
        self.client().probe()
        self.assertEqual(self.f.sent, [A])
