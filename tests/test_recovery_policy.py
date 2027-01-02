"""Only synthetic fixtures, no transport or host grants."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uif import service, worker
import test_route_allowlist as fixture

A = ("synthetic/fast:free", "zone-one")
B = ("other/slow:free", "zone-two")
DOC = "example.md"


class Recovery(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.RouteAllowlistTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.models = [dict(fixture.ROW, id=n) for n, _ in (B, A)]
        names = {A[1]: "First Vendor", B[1]: "Second Vendor"}
        f.endpoints = {
            n: [fixture.endpoint(t, provider_name=names[t], model_id=n)]
            for n, t in (A, B)
        }

        def handle(method, url, payload, headers):
            if method == "POST":
                f.report = dict(
                    provider=names[json.loads(payload)["provider"]["only"][0]]
                )
            f.capture(method, url, payload, headers)
            f.reply.getheader = lambda name: getattr(self, "headers", {}).get(name)

        f.https.return_value.request.side_effect = handle
        f.throttled = {A}
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(service, "CONFIG", root))
        self.grant = root / ("recovery-" + service.digest("op") + ".json")
        self.cfg = dict(
            binding={"project_id": "p"},
            publisher={"repository_id": "r", "repository": "example/source"},
            selectors={},
            inference_routes=[list(A), list(B)],
            hosted_public_scope=True,
            intake_enabled=True,
        )
        self.enterContext(
            patch.object(
                service,
                "configuration",
                return_value=(
                    {k: v for k, v in self.cfg.items() if k != "binding"},
                    None,
                ),
            )
        )
        self.op = dict(
            id="issue",
            op="op",
            scope="scope",
            request_key="request",
            stage="build",
            owner="g",
            origin_project="p",
            repository_id="r",
        )
        self.source = {"commit": "test"}
        self.j = SimpleNamespace(key=service.digest(self.cfg), generation="g")
        self.identity = dict(
            release=self.source,
            configuration=self.j.key,
            project="p",
            repository_id="r",
            generation="g",
            issue="issue",
            operation="op",
            scope="scope",
            request="request",
            repository="example/source",
            paths=[DOC],
        )
        now = datetime.now(UTC)
        self.approval = dict(
            identity=self.identity,
            account=worker.OpenRouter.account,
            routes=[[*A, names[A[1]]], [*B, names[B[1]]]],
            public_only=True,
            defaults_verified=True,
            owner_receipt="1" * 64,
            review_receipt="2" * 64,
            account_receipt="3" * 64,
            valid_from=now.isoformat(),
            expires=(now + timedelta(hours=1)).isoformat(),
        )
        (root / "binding.json").write_text(json.dumps(self.cfg["binding"]))
        (root / "binding.json").chmod(0o600)
        self.save()

    def save(self):
        self.grant.write_text(json.dumps(self.approval))
        self.grant.chmod(0o600)

    def client(self, repo="example/source", paths=None):
        client = self.f.router(route_allowlist=self.cfg["inference_routes"])
        service.restrict_delivery(
            client,
            self.j,
            self.source,
            self.cfg,
            self.cfg,
            self.op,
            repo,
            paths or {DOC},
        )
        return client

    def test_only_recorded_primary_throttle_switches_and_secondary_must_probe(self):
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, B, B])
        self.assertEqual(
            [(v["stage"], v["outcome"]) for v in self.f.events[1::2]],
            [
                ("probe", "throttled"),
                ("probe", "tool_response"),
                ("select", "tool_response"),
            ],
        )
        self.assertEqual(self.f.events[1]["throttle_signal"], "plain_429")
        self.assertNotIn("cost", self.f.events[1])
        self.assertEqual(self.cfg["inference_routes"], [list(A), list(B)])

    def test_primary_first_even_when_secondary_ranks_first(self):
        self.f.throttled.clear()
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, A])

    def test_primary_task_throttled_after_probe(self):
        client = self.client()
        self.f.throttled.clear()
        client.probe()
        self.f.throttled.add(A)
        self.f.ask(client)
        self.assertEqual(self.f.sent, [A, A, B, B])

    def test_identity_drift_is_held(self):
        for key in self.identity:
            self.approval["identity"] = {**self.identity, key: "other"}
            self.save()
            with self.assertRaises(service.Hold):
                self.client()
        self.approval["identity"] = self.identity
        self.save()
        with self.assertRaises(service.Hold):
            self.client(paths={DOC, "README.md"})
        with self.assertRaises(service.Hold):
            self.client(repo="other/project")
        self.grant.unlink()
        self.assertIsNone(self.client()._validate_policy)
        self.f.https.assert_not_called()

    def test_unenrolled_pair_or_wrong_account_never_reaches_transport(self):
        for change in (
            {"routes": [["other/path:free", B[1], "Second Vendor"]]},
            {"routes": [[A[0], B[1], "Second Vendor"]]},
            {"routes": [[*A, "First Vendor"]] * 2},
            {"routes": [["vendor/paid", A[1], "First Vendor"]]},
            {"routes": []},
            {"account": "another"},
        ):
            with patch.dict(self.approval, change):
                self.save()
                with self.assertRaises(service.Hold):
                    self.client()
        self.f.https.assert_not_called()

    def test_policy_may_narrow(self):
        self.approval["routes"] = self.approval["routes"][:1]
        self.save()
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.assertEqual(self.f.sent, [A])

    def test_order_is_data(self):
        self.approval["routes"].reverse()
        self.save()
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [B, B])

    def test_routed_project_uses_its_own_binding(self):
        self.op.update(origin_project="p2", repository_id="s")
        self.identity.update(
            project="p2",
            repository_id="s",
            repository="example/other",
            paths=["other.md"],
        )
        route = dict(
            binding=dict(project_id="p2"),
            publisher=dict(repository_id="s", repository="example/other"),
        )
        self.save()
        client = self.f.router(route_allowlist=[A, B])
        service.restrict_delivery(
            client,
            self.j,
            self.source,
            self.cfg,
            route,
            self.op,
            "example/other",
            {"other.md"},
        )
        self.f.ask(client)
        self.assertEqual(self.f.sent, [A, B, B])

    def test_dual_throttle_has_no_task(self):
        self.f.throttled.add(B)
        with self.assertRaises(worker.CapacityError):
            self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, B])

    def test_revoked_after_probe(self):
        client = self.client()
        client.probe()
        self.grant.unlink()
        with self.assertRaises(worker.CapacityError):
            self.f.ask(client)
        self.assertEqual(self.f.sent, [A, B])

    def test_uncertain_primary_never_falls_back(self):
        self.f.https.return_value.getresponse.side_effect = lambda: (
            fixture.Reply({}, 503) if self.f.sent else self.f.reply
        )
        with self.assertRaises(worker.InferenceUncertain):
            self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A])

    def test_expired(self):
        self.approval["expires"] = self.approval["valid_from"]
        self.save()
        with self.assertRaises(service.Hold):
            self.client().probe()
        self.assertEqual(self.f.sent, [])

    def test_removed_before_secondary_intent_submission(self):
        client = self.client()

        def record(event):
            self.f.events.append(event)
            if event["model"] == B[0] and event["outcome"] == "inference_intent":
                self.grant.unlink()

        client.record = record
        with self.assertRaises(worker.CapacityError):
            client.probe()
        self.assertEqual(self.f.sent, [A])
        self.assertEqual(self.f.events[-1]["outcome"], "inference_denied")

    def test_failure_to_record_throttle_never_switches(self):
        client = self.client()

        def record(event):
            if event["outcome"] == "throttled":
                raise OSError("accounting unavailable")

        client.record = record
        with self.assertRaises(worker.WorkerError):
            client.probe()
        self.assertEqual(self.f.sent, [A])

    def test_no_default_or_disclosure_approval(self):
        for name in ("public_only", "defaults_verified"):
            self.approval[name] = False
            self.save()
            with self.assertRaises(service.Hold):
                self.client().probe()
            self.approval[name] = True
        self.assertEqual(self.f.sent, [])

    def test_secondary_price_or_provider_drift(self):
        for change in (
            dict(pricing={"prompt": "0", "completion": "0", "other": "1"}),
            dict(provider_name="Other"),
        ):
            self.f.endpoints[B[0]] = [fixture.endpoint(B[1], model_id=B[0], **change)]
            with self.assertRaises(worker.CapacityError):
                self.client().probe()
        self.assertEqual(self.f.sent, [A, A])

    def test_no_immediate_switch_when_server_requests_backoff(self):
        for self.headers in ({"Retry-After": "120"}, {"X-RateLimit-Remaining": "0"}):
            with self.assertRaises(worker.CapacityError):
                self.client().probe()
        self.assertEqual(self.f.sent, [A, A])
        self.assertEqual([e["outcome"] for e in self.f.events[1::2]], ["throttled"] * 2)
        for event, signal in zip(self.f.events[1::2], ("retry_after", "rate_limit_exhausted"), strict=True):
            self.assertEqual(event["throttle_signal"], signal)
            self.assertNotIn("cost", event)

    def test_all_routes_respect_provider_backoff_including_whitespace_and_ambiguity(self):
        self.f.models.reverse()
        for ordered in (True, False):
            for header, signal in (
                ({"Retry-After": ""}, "retry_after"),
                ({"Retry-After": "120"}, "retry_after"),
                ({"X-RateLimit-Remaining": " \t0 \t"}, "rate_limit_exhausted"),
                ({"X-RateLimit-Remaining": "00"}, "rate_limit_exhausted"),
                ({"X-RateLimit-Remaining": "1, 0"}, "rate_limit_ambiguous"),
                ({"X-RateLimit-Remaining": ""}, "rate_limit_ambiguous"),
            ):
                with self.subTest(ordered=ordered, signal=signal, header=header):
                    self.headers = header
                    self.f.sent.clear()
                    client = self.client() if ordered else self.f.router(route_allowlist=[A, B])
                    with self.assertRaises(worker.CapacityError):
                        self.f.ask(client)
                    self.assertEqual(self.f.sent, [A])
                    self.assertEqual(self.f.events[-1]["throttle_signal"], signal)
                    self.assertNotIn("cost", self.f.events[-1])

    def test_retry_deadline_accepts_only_bounded_seconds_and_canonical_dates(self):
        for header, deadline in (
            (" 1200\t", 2200),
            ("Thu, 01 Jan 1970 01:00:00 GMT", 3600),
            ("120, 240", None),
            ("-1", None),
            ("9" * 100, None),
            ("253402300799", None),
            ("Thu, 01 Jan 1970 01:00:00 GMT, 90", None),
            ("invalid", None),
        ):
            self.headers = {"Retry-After": header}
            with self.subTest(header=header), patch("time.time", return_value=1000), \
                    self.assertRaises(worker.CapacityError):
                self.client().probe()
            self.assertEqual(self.f.events[-1].get("retry_not_before"), deadline)
            self.assertEqual(self.f.events[-1]["throttle_signal"], "retry_after")

    def test_backoff_cannot_reroute_through_an_independent_adapter(self):
        from unittest.mock import Mock

        self.headers = {"Retry-After": "120"}
        other = Mock(account="other")
        other.health.return_value = (False, 91)
        pool = worker.ProviderPool([self.client(), other], self.f.events.append)
        with self.assertRaises(worker.CapacityError):
            pool.probe()
        other.ask.assert_not_called()
        self.assertEqual(self.f.sent, [A])

    def test_ordinary_plain_throttle_keeps_approved_fallback(self):
        self.f.models.reverse()
        self.headers = {"X-RateLimit-Remaining": " 1 "}
        self.f.ask(self.f.router(route_allowlist=[A, B]))
        self.assertEqual(self.f.sent, [A, B, B])
        self.assertEqual(self.f.events[1]["throttle_signal"], "plain_429")

    def test_backoff_does_not_export_header_values(self):
        self.headers = {"Retry-After": "private response value", "X-RateLimit-Remaining": "0"}
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.assertEqual(self.f.sent, [A])
        self.assertEqual(self.f.events[-1]["throttle_signal"], "retry_after")
        self.assertNotIn("private response value", json.dumps(self.f.events))

    def test_budget_hold_and_exhaustion(self):
        self.f.quota["free_model_daily_requests"] = {"remaining": 0}
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.f.billing = True
        with self.assertRaises(worker.UnexpectedBilling):
            self.client().probe()
        self.assertFalse(self.f.sent)

    def test_third_pair_same_model_different_provider(self):
        c = (A[0], B[1])
        self.cfg["inference_routes"].append(list(c))
        self.identity["configuration"] = self.j.key = service.digest(self.cfg)
        self.approval["routes"].append([*c, "Second Vendor"])
        self.save()
        self.f.endpoints[A[0]].append(
            fixture.endpoint(c[1], provider_name="Second Vendor", model_id=c[0])
        )
        self.f.throttled.add(B)
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, B, c, c])

    def recovery_only(self):
        self.cfg["inference_routes"][:] = [list(A)]
        self.identity["configuration"] = self.j.key = service.digest(self.cfg)
        self.approval["recovery_only"] = dict(
            pairs=[self.approval["routes"].pop()],
            enrollment_receipt="4" * 64,
            disclosure_receipt="5" * 64,
            zero_cost_receipt="6" * 64,
        )
        self.save()

    def project_grant(self):
        self.recovery_only()
        self.grant.unlink()
        self.op["created"] = self.approval["valid_from"]
        self.project_file = self.grant.parent / "public-project-recovery.json"
        selected = {k: v for k, v in self.identity.items()
                    if k not in {"issue", "operation", "request", "scope"}}
        self.project_file.write_text(json.dumps(dict(self.approval, identity=selected)))
        self.project_file.chmod(0o600)

    def test_project_recovery_binds_each_new_operation_separately(self):
        self.project_grant()
        self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, B, B])
        grant = self.f.events[-1]["grant_sha256"]
        self.op["op"] = "second"
        self.f.ask(self.client())
        self.assertNotEqual(grant, self.f.events[-1]["grant_sha256"])

    def test_project_recovery_cannot_override_an_operation_or_survive_revocation(self):
        self.project_grant()
        client = self.client()
        self.save()
        with self.assertRaises(worker.CapacityError):
            client.probe()
        self.assertFalse(self.f.sent)
        self.approval["expires"] = self.approval["valid_from"]
        self.save()
        with self.assertRaises(service.Hold):
            self.client()
        self.grant.unlink()
        client = self.client()
        self.project_file.unlink()
        with self.assertRaises(worker.CapacityError):
            client.probe()
        self.assertFalse(self.f.sent)

    def test_project_recovery_rejects_prior_issues_extra_paths_and_release_drift(self):
        self.project_grant()
        self.assertIsNone(self.client(paths={DOC, "extra.py"})._validate_policy)
        self.op["created"] = "2020-01-01T00:00:00Z"
        self.assertIsNone(self.client()._validate_policy)
        self.op["created"] = self.approval["valid_from"]
        self.source["commit"] = "other"
        self.assertIsNone(self.client()._validate_policy)
        self.assertFalse(self.f.sent)

    def test_project_policy_change_invalidates_history_and_wakes_matching_wait(self):
        self.project_grant()
        client = self.client()
        self.f.ask(client)
        key = self.f.events[-1]["grant_sha256"]
        self.op["recovery_wait"] = service.DeliveryProviders(client, None, key, {DOC}).wait

        def changed():
            return service.recovery_changed(self.j, self.source, self.cfg, self.cfg, self.op)

        self.assertFalse(changed())
        policy = json.loads(self.project_file.read_bytes())
        policy["identity"]["paths"].append("another.md")
        self.project_file.write_text(json.dumps(policy))
        self.assertTrue(changed())
        self.f.ask(self.client())
        self.assertNotEqual(self.f.events[-1]["grant_sha256"], key)
        policy["identity"]["paths"].remove(DOC)
        self.project_file.write_text(json.dumps(policy))
        self.assertFalse(changed())

    def test_project_policy_does_not_capture_legacy_or_unassociated_work(self):
        self.project_grant()
        self.op.pop("repository_id")
        self.assertIsNone(self.client()._validate_policy)
        self.op["repository_id"] = "r"
        self.op["origin_project"] = None
        self.assertIsNone(self.client()._validate_policy)
        self.op.pop("origin_project")
        self.assertIsNone(self.client()._validate_policy)
        self.assertFalse(self.f.sent)

    def test_repaired_project_receipt_can_wake_a_waiting_build(self):
        self.project_grant()
        raw = self.project_file.read_bytes()
        policy = json.loads(raw)
        policy["review_receipt"] = "invalid"
        self.project_file.write_text(json.dumps(policy))
        with self.assertRaises(service.Hold) as caught:
            self.client()
        self.op["recovery_wait"] = caught.exception.recovery_wait
        self.project_file.write_bytes(raw)
        self.assertTrue(service.recovery_changed(self.j, self.source, self.cfg, self.cfg, self.op))
        self.assertFalse(self.f.sent)

    def test_project_recovery_preserves_primary_and_backoff(self):
        self.project_grant()
        self.headers = {"Retry-After": "120"}
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.assertEqual(self.f.sent, [A])

    def test_skipped_ordinary_then_plain_throttle_cannot_open_recovery(self):
        c = (A[0], B[1])
        self.f.endpoints[A[0]] = [
            fixture.endpoint(c[1], provider_name="Second Vendor", model_id=c[0])
        ]
        self.approval["recovery_only"] = dict(
            pairs=[[*c, "Second Vendor"]],
            enrollment_receipt="4" * 64,
            disclosure_receipt="5" * 64,
            zero_cost_receipt="6" * 64,
        )
        self.save()
        self.f.throttled.add(B)
        with self.assertRaises(worker.CapacityError):
            self.f.ask(self.client())
        self.assertEqual(self.f.sent, [B])

    def test_recovery_dormant_on_other_clients_and_restart(self):
        self.recovery_only()
        active, concurrent = self.client(), self.client()
        self.assertEqual(active._route_allowlist, {A})
        self.f.ask(active)
        self.assertEqual(self.f.sent, [A, B, B])
        self.assertEqual(active._route_allowlist, {B})
        self.assertEqual(concurrent._route_allowlist, {A})
        self.f.throttled.clear()
        self.f.ask(self.client())
        self.assertEqual(self.f.sent[-2:], [A, A])
        self.assertEqual(self.cfg["inference_routes"], [list(A)])

    def test_recovery_requires_separate_receipts_disjoint_and_free(self):
        self.recovery_only()
        extra = self.approval["recovery_only"]
        self.assertEqual(self.client()._recovery_only[0][0], B)
        for change in (
            dict(pairs=[[*A, "First Vendor"]]),
            dict(pairs=[["other/paid", B[1], "Second Vendor"]]),
            dict(disclosure_receipt=""),
            dict(enrollment_receipt=False),
            dict(zero_cost_receipt=None),
            dict(pairs=[]),
        ):
            with patch.dict(extra, change):
                self.save()
                with self.assertRaises((service.Hold, worker.CapacityError)):
                    self.client()
        self.f.https.assert_not_called()

    def test_recovery_does_not_override_backoff_or_ambiguous_result(self):
        self.recovery_only()
        self.headers = {"Retry-After": "90"}
        with self.assertRaises(worker.CapacityError):
            self.client().probe()
        self.assertEqual(self.f.sent, [A])
        self.f.sent.clear()
        self.f.https.return_value.getresponse.side_effect = lambda: (
            fixture.Reply({}, 503) if self.f.sent else self.f.reply
        )
        with self.assertRaises(worker.InferenceUncertain):
            self.client().probe()
        self.assertEqual(self.f.sent, [A])

    def test_dual_throttle_no_task_no_repeat(self):
        self.recovery_only()
        self.f.throttled.add(B)
        with self.assertRaises(worker.CapacityError):
            self.f.ask(self.client())
        self.assertEqual(self.f.sent, [A, B])
        self.assertEqual([e["stage"] for e in self.f.events], ["probe"] * 4)

    def test_allowance_throttle_cannot_unlock_recovery(self):
        self.recovery_only()
        client = self.client()
        with patch.object(client, "_allowance", side_effect=worker._Unavailable("throttled")):
            with self.assertRaises(worker.CapacityError):
                client.probe()
        self.assertEqual(client._route_allowlist, {A})
        self.assertEqual(client._ordered[0][0], A)
        self.assertFalse(self.f.sent)
        self.assertFalse(self.f.events)

    def test_accounting_failure_prevents_recovery(self):
        self.recovery_only()
        self.test_failure_to_record_throttle_never_switches()

    def test_recovery_rechecks_permission_after_probe(self):
        self.recovery_only()
        self.test_revoked_after_probe()

    def test_resumed_recovery_still_requires_current_authority_and_new_probe(self):
        self.recovery_only()
        ordered = ((A, "First Vendor"),)
        recovery = ((B, "Second Vendor"),)
        client = self.f.router(route_allowlist=[A])
        with self.assertRaises(worker.CapacityError):
            client.restrict_routes(ordered, lambda: None, prior_throttle=True)
        with self.assertRaises(worker.CapacityError):
            client.restrict_routes(ordered, lambda: None, recovery, prior_throttle="true")
        self.f.https.assert_not_called()
        client.restrict_routes(ordered, lambda: None, recovery, prior_throttle=True)
        self.assertFalse(client.qualified)
        self.assertEqual(client._route_allowlist, {B})
        self.f.ask(client)
        self.assertEqual(self.f.sent, [B, B])
        self.assertEqual([v["stage"] for v in self.f.events[1::2]], ["probe", "select"])

    def test_revocation_blocks_activation_from_history(self):
        self.recovery_only()
        client = self.f.router(route_allowlist=[A])

        def revoked():
            raise service.Hold()

        with self.assertRaises(service.Hold):
            client.restrict_routes(
                ((A, "First Vendor"),), revoked, ((B, "Second Vendor"),), prior_throttle=True
            )
        self.assertEqual(client._route_allowlist, {A})
        self.f.https.assert_not_called()
