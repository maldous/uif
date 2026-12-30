"""Exercise the managed entrypoint without production adapters or tracker access."""

from contextlib import ExitStack, redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from uif import service
from uif.engine import Engine, Hold, Journal, MonitoredWindow, digest
from uif.worker import UnexpectedBilling, WorkerError, require_authority


def health_sample(config, release, observed, *, change=None):
    sample = {"release": release, "items": [
        {"kind": name, "state": value, "observed_at": observed.isoformat(),
         "valid_until": (observed + timedelta(seconds=65)).isoformat()}
        for name, value in (("foo", "available"), ("systemd", "current"), ("deployment", "current"))
    ]}
    if change is not None:
        change(sample["items"])
    path = config / "operations-health.json"
    path.write_text(json.dumps(sample))
    path.chmod(0o600)
    os.setxattr(path, "user.uif.foo.observation", sha256(path.read_bytes()).hexdigest().encode())
    return path


class StandbyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.config = self.root / "config"
        self.config.mkdir(mode=0o700)
        self.binding = {"project_id": str(uuid4()), "project_name": "foundation",
                        "viewer_id": str(uuid4()), "creator_ids": [str(uuid4())]}
        self.settings = {
            "selectors": {"project_name": "foundation"},
            "publisher": {"repository": "fixture/delivery"},
            "exclusive_custody": True,
            "scope_terms": ["legacy project hint"],
            "other_scopes": ["legacy sibling hint"],
        }
        self.write("binding.json", self.binding)
        self.state = self.root / "state"
        journal = Journal(self.state, self.settings | {"binding": self.binding}, bootstrap=True)
        try:
            cutoff = "2026-01-01T00:00:00+00:00"
            journal.activate({"server_time": cutoff, "cursor": cutoff, "existing_ids": []})
            self.generation = journal.generation
        finally:
            journal.close()
        self.source = {"commit": "fixture-release"}
        self.settings_adapter = Mock(side_effect=lambda: (self.settings.copy(), Mock(repository="fixture/delivery")))
        self.credential = Mock(side_effect=AssertionError("Unexpected credential read"))
        self.enterContext(patch.multiple(service, ROOT=self.state, CONFIG=self.config,
                                        configuration=self.settings_adapter,
                                        release=Mock(return_value=self.source),
                                        exclusive=Mock(), credential=self.credential))
        self.enterContext(redirect_stdout(StringIO()))

    def write(self, name, data):
        path = self.config / name
        path.write_text(json.dumps(data))
        path.chmod(0o600)

    def test_default_standby_starts_observer_without_reading_provider_or_tracker_credentials(self):
        stop = Event()
        stop.set()
        with ExitStack() as stack:
            listener = stack.enter_context(patch("uif.ops_runtime.Listener")).return_value
            stack.enter_context(patch.object(service, "Event", return_value=stop))
            stack.enter_context(patch.object(service.signal, "signal"))
            notify = stack.enter_context(patch.object(service, "notify"))
            stack.enter_context(patch.object(service, "service_invocation", return_value="c" * 32))
            engine = stack.enter_context(patch.object(service, "Engine"))
            tracker = stack.enter_context(patch.object(service, "LinearClient"))
            service.run("serve")
        notify.assert_called_once_with(b"READY=1\nSTATUS=Standby, Linear intake and delivery disabled")
        listener.start.assert_called_once_with(
            self.config / "operations.json", self.state, self.source["commit"],
            self.binding, "fixture/delivery", standby=True,
        )
        listener.close.assert_called_once()
        engine.assert_not_called()
        tracker.assert_not_called()
        self.credential.assert_not_called()
        report = service.status(self.state)
        self.assertEqual(report["activation"][0], self.generation)
        self.assertEqual(report["activation"][4], 0)
        self.assertEqual(report["last_event"]["outcome"], "standby")
        self.assertEqual(report["last_event"]["invocation"], "c" * 32)
        self.assertEqual(report["active"], [])

    def test_standby_preflight_is_local_and_enrollment_and_activation_are_held(self):
        self.assertEqual(service.run("check")["mode"], "standby")
        for command in ("enroll", "activate"):
            with self.subTest(command=command), self.assertRaises(Hold):
                service.run(command)
        self.credential.assert_not_called()

    def test_running_successor_opens_observation_before_admission(self):
        self.fenced_start(shared=False)

    def test_shared_transition_viewer_stays_observation_only_even_with_a_window(self):
        self.binding["viewer_id"] = self.binding["creator_ids"][0]
        self.write("binding.json", self.binding)
        self.state = self.root / "shared-state"
        original = Journal(self.state, self.settings | {"binding": self.binding}, bootstrap=True)
        try:
            cutoff = "2026-01-01T00:00:00+00:00"
            original.activate(dict(server_time=cutoff, cursor=cutoff, existing_ids=[]))
        finally:
            original.close()
        with patch.object(service, "ROOT", self.state):
            self.fenced_start(shared=True)

    def test_cold_enrollment_failure_preserves_observation_without_a_poll(self):
        self.fenced_start(shared=False, unavailable=True)

    def test_manager_invocation_must_match_the_real_process_and_optional_environment(self):
        with patch.object(service.subprocess, "check_output") as show, patch.dict(service.os.environ, clear=True):
            pid, invocation = service.os.getpid(), "a" * 32
            for manager_pid, value in ((pid + 1, invocation), (pid, "0" * 32), (pid, "other")):
                show.return_value = f"MainPID={manager_pid}\nInvocationID={value}\n"
                with self.assertRaises(Hold):
                    service.service_invocation()
            show.return_value = f"MainPID={pid}\nInvocationID={invocation}\n"
            self.assertEqual(service.service_invocation(), invocation)
            service.os.environ["INVOCATION_ID"] = "b" * 32
            with self.assertRaises(Hold):
                service.service_invocation()

    def fenced_start(self, *, shared, unavailable=False):
        previous = self.settings.copy()
        self.settings.update(intake_enabled=True, startup_fence=True)
        binding = {"binding": self.binding}
        journal = Journal(self.state, previous | binding)
        try:
            journal.reconfigure(previous | binding, self.settings | binding)
        finally:
            journal.close()
        stop = Mock()
        stop.is_set.side_effect = [False, False, True]
        self.credential.side_effect = None
        self.credential.return_value = "fixture"
        self.write("github-app.json", {})
        with ExitStack() as stack:
            listener = stack.enter_context(patch("uif.ops_runtime.Listener")).return_value
            stack.enter_context(patch("uif.github_app.GitHubApp"))
            stack.enter_context(patch.object(service, "Event", return_value=stop))
            stack.enter_context(patch.object(service.signal, "signal"))
            notify = stack.enter_context(patch.object(service, "notify"))
            if shared:
                window = stack.enter_context(patch.object(service, "monitored_window"))
            stack.enter_context(patch.object(service, "Engine"))
            stack.enter_context(patch.object(service, "GitHubPublisher"))
            tracker = stack.enter_context(patch.object(service, "LinearClient")).return_value
            pool = stack.enter_context(patch.object(service, "DeliveryPool")).return_value
            pool.exit = None
            stack.enter_context(patch.object(service, "service_invocation", return_value="a" * 32))
            self.source["uif.pyz"] = "c" * 64
            output = stack.enter_context(redirect_stderr(StringIO()))
            if unavailable:
                def deny_once(binding):
                    listener.start.assert_called_once()
                    self.assertTrue(listener.start.call_args.kwargs["monitor_only"])
                    if tracker.validate.call_count == 1:
                        raise OSError("private diagnostic")
                tracker.validate.side_effect = deny_once
            service.run("serve")
        if unavailable:
            self.assertEqual(tracker.validate.call_count, 2)
            self.assertNotIn("private diagnostic", output.getvalue())
            event = json.loads(output.getvalue())
            self.assertEqual(event["stage"], "fenced_preflight")
            self.assertEqual(event["outcome"], "OSError")
            self.assertEqual(event["invocation"], "a" * 32)
            self.assertEqual(sum(call.args[0].startswith(b"READY=1") for call in notify.call_args_list), 1)
            self.assertTrue(notify.call_args.args[0].startswith(b"READY=1"))
        else:
            tracker.validate.assert_called_once_with(self.binding)
        listener.start.assert_called_once()
        self.assertTrue(listener.start.call_args.kwargs["monitor_only"])
        pool.tick.assert_not_called()
        if shared:
            window.assert_not_called()
            self.assertIn(b"Observation only", notify.call_args.args[0])
        self.assertEqual(service.status(self.state)["activation"][4], 0)
        self.assertEqual(service.status(self.state)["last_event"]["admission"], "fenced")
        self.assertEqual(service.status(self.state)["last_event"]["invocation"], "a" * 32)

    def test_window_requires_same_invocation_and_fresh_receipt(self):
        now = datetime(2026, 1, 2, tzinfo=UTC)
        policy = SimpleNamespace(repository="fixture/delivery", base_branch="develop")
        source = {"commit": "candidate", "uif.pyz": "artifact"}
        invocation = "a" * 32
        target = dict(repository=policy.repository, branch="develop", revision="candidate",
                      artifact="artifact", deployment="foo-" + sha256(invocation.encode()).hexdigest())
        started = now - timedelta(seconds=35)
        readback = dict(target=target, first_witness_at=(now - timedelta(seconds=30)).isoformat(),
                        second_witness_at=now.isoformat(), health_at=now.isoformat(),
                        signed_in_at=now.isoformat())
        release = dict(generation=self.generation, target=target, opens_at=now.isoformat(),
                       issues=[str(uuid4())], readback=readback,
                       expires_at=(now + timedelta(minutes=10)).isoformat())
        self.write("operations-window.json", release)
        self.write("operations-destination.json", dict(observed_at=now.isoformat(), target=target))
        args = self.config, source, policy, self.generation
        with self.assertRaises(FileNotFoundError):
            service.monitored_window(*args, invocation, started=started, now=now)
        path = health_sample(self.config, source["commit"], now)
        lease = service.monitored_window(*args, invocation, started=started, now=now)
        self.assertEqual(lease[0], now)
        path.unlink()
        # The two scheduled observer files can roll separately mid-build.
        self.assertEqual(lease, service.monitored_window(*args, invocation, started=started,
                                                        now=now, previous=lease))
        health_sample(self.config, source["commit"], now)
        self.write("operations-window.json", release | {"readback": readback | {"first_witness_at": now.isoformat()}})
        with self.assertRaises(Hold):
            service.monitored_window(*args, invocation, started=started, now=now)
        self.write("operations-window.json", release)
        with self.assertRaises(Hold):
            service.monitored_window(*args, "b" * 32, started=now, now=now)
        with self.assertRaises(Hold):
            service.monitored_window(*args, invocation, started=now, now=now + timedelta(seconds=61))
        with self.assertRaises(Hold):
            service.monitored_window(*args, invocation, started=now + timedelta(seconds=1),
                                     now=now + timedelta(seconds=2))
        self.write("operations-window.json", release | {"generation": "other"})
        with self.assertRaises(Hold):
            service.monitored_window(*args, invocation, started=now, now=now)

    def test_opening_requires_stable_marked_same_cycle_health(self):
        now = datetime.now(UTC)
        target = {"revision": "candidate", "deployment": "current"}
        witness = dict(target=target, observed_at=now.isoformat())
        self.write("operations-destination.json", witness)

        def verify():
            service.opening_health(self.config, witness, now)

        for change in (
            lambda rows: rows.pop(),
            lambda rows: rows[0].update(kind="deployment"),
            lambda rows: rows[2].update(state="unknown"),
            lambda rows: rows[0].update(observed_at=(now - timedelta(seconds=1)).isoformat()),
            lambda rows: rows[1].update(valid_until=(now + timedelta(hours=1)).isoformat()),
        ):
            health_sample(self.config, "candidate", now, change=change)
            with self.assertRaises(Hold):
                verify()
        health_sample(self.config, "predecessor", now)
        with self.assertRaises(Hold):
            verify()
        path = health_sample(self.config, "candidate", now)
        verify()
        self.write("operations-destination.json", dict(witness, observed_at=(now + timedelta(seconds=1)).isoformat()))
        with self.assertRaises(Hold):
            verify()
        self.write("operations-destination.json", witness)
        path.write_bytes(path.read_bytes() + b" ")
        with self.assertRaises(Hold):
            verify()
        os.removexattr(path, "user.uif.foo.observation")
        with self.assertRaises(OSError):
            verify()

    def test_released_batch_can_only_add_named_refill_within_same_window(self):
        now = datetime(2026, 1, 2, tzinfo=UTC)
        end = now + timedelta(hours=1)
        first, refill = str(uuid4()), str(uuid4())
        current = now, end, frozenset([first])
        self.assertTrue(service.continues_window(current, (now, end, frozenset([first, refill]))))
        self.assertFalse(service.continues_window(current, (now, end, frozenset([refill]))))
        self.assertFalse(service.continues_window(current, (now, end + timedelta(hours=1), current[2])))

    def test_continuation_requires_exclusive_exact_original_pairs_and_fresh_proof(self):
        now = datetime.now(UTC)
        started = now - timedelta(minutes=5)
        policy = SimpleNamespace(repository="fixture/delivery", base_branch="develop")
        source = {"commit": "fixture-release", "uif.pyz": "archive"}
        invocation = "b" * 32
        target = dict(repository=policy.repository, branch="develop", revision="fixture-release",
                      artifact="archive", deployment="foo-" + sha256(invocation.encode()).hexdigest())
        first = now - timedelta(seconds=30)
        pair = dict(issue=str(uuid4()), operation=str(uuid4()))
        approval = dict(
            generation=self.generation, target=target, opens_at=now.isoformat(), issues=[],
            continuations=[pair], expires_at=(now + timedelta(minutes=5)).isoformat(),
            readback=dict(target=target, first_witness_at=first.isoformat(),
                          second_witness_at=now.isoformat(), health_at=now.isoformat(),
                          signed_in_at=now.isoformat()),
        )
        self.write("operations-destination.json", dict(observed_at=now.isoformat(), target=target))

        def read(**updates):
            self.write("operations-window.json", approval | updates)
            return service.monitored_window(self.config, source, policy, self.generation,
                                            invocation, started=started, now=now)

        with self.assertRaises(FileNotFoundError):
            read()
        health_sample(self.config, source["commit"], now)
        lease = read()
        self.assertEqual(lease.continuations, {(pair["issue"], pair["operation"])})
        pool = Mock()
        previous = MonitoredWindow(started, first, frozenset([pair["issue"]]))
        self.assertFalse(service.continues_window(previous, lease))
        self.assertEqual(service.select_window(previous, lease, pool), lease)
        pool.revoke.assert_called_once_with()
        with self.assertRaises(Hold):
            service.select_window(previous._replace(end=now), lease, pool)
        with self.assertRaises(Hold):
            service.select_window(lease, lease._replace(continuations=frozenset()), pool)
        for bad in (
            dict(issues=[pair["issue"]]), dict(generation="different"),
            dict(continuations=[]), dict(continuations=[pair, pair]),
            dict(continuations=[pair, pair | {"issue": str(uuid4())}]),
            dict(continuations=[pair, pair | {"operation": str(uuid4())}]),
            dict(continuations=[pair | {"operation": "wrong"}]),
            dict(continuations=[dict(issue=pair["issue"])]),
            dict(continuations=[pair | {"extra": True}]),
            dict(continuations=[dict(issue=str(uuid4()), operation=str(uuid4())) for _ in range(4)]),
        ):
            with self.subTest(bad=bad), self.assertRaises((ValueError, Hold)):
                read(**bad)

    def test_earlier_sibling_does_not_admit_or_block_current_named_work(self):
        team = str(uuid4())
        binding = self.binding | {"team_id": team}
        early = dict(id=str(uuid4()), team_id=team, created_at="2026-01-01T01:00:00+00:00")
        fresh = dict(id=str(uuid4()), team_id=team, created_at="2026-01-02T01:00:00+00:00")
        tracker = Mock()
        tracker.server_time.return_value = "2026-01-02T02:00:00+00:00"
        window = MonitoredWindow(datetime(2026, 1, 2, tzinfo=UTC), datetime(2026, 1, 3, tzinfo=UTC),
                                 frozenset([fresh["id"]]))
        journal = Journal(self.state, self.settings | {"binding": self.binding})
        self.addCleanup(journal.close)
        for project in (None, self.binding["project_id"]):
            tracker.list_created.return_value = [fresh, early | {"project_id": project}]
            with self.assertRaises(Hold):
                journal.scan(tracker, binding, window=window)
            self.assertEqual(journal.active(), [])
        tracker.list_created.return_value = [fresh, early | {"project_id": str(uuid4())}]
        journal.scan(tracker, binding, window=window)
        self.assertEqual([op["id"] for op in journal.active()], [fresh["id"]])

    def test_lease_withdrawal_interrupts_an_inflight_build_before_next_effect(self):
        now = datetime.now(UTC)
        config = {"binding": self.binding}
        journal = Mock(key=digest(config))
        lease = Event()
        lease.set()

        def build(op, text):
            require_authority()
            lease.clear()
            require_authority()

        engine = Engine(journal, config, Mock(), Mock(), build, None)
        engine.window = now, now + timedelta(minutes=5), frozenset()
        engine.window_current = lease.is_set
        with self.assertRaisesRegex(WorkerError, "build authority revoked"):
            engine._build({}, "fixture")
        journal.record_build.assert_not_called()

    def test_monitor_listener_discards_remote_effect_tools(self):
        from uif import ops_runtime

        (self.root / "mcp-connector.json").touch()
        cfg = {"request_tools": ["fixture"], "draft_tools": ["fixture"],
               "operator_tools": ["ask", "get_deployment_evidence", "get_acceptance"]}
        core, stop = SimpleNamespace(revision="fixture"), Event()
        try:
            from uif import ops_http
        except ImportError:
            self.skipTest("Operations dependencies unavailable")
        with patch.object(ops_runtime, "remote_options", return_value=(3829, cfg)), patch.object(
            ops_http, "serve",
        ), patch("uif.ops_connector.create") as create:
            ops_runtime._remote(core, self.root / "operations-remote.json", 3828, stop, True)
        create.assert_called_once_with(
            core, {"operator_tools": ["get_deployment_evidence", "get_acceptance"]}, self.root,
        )

    def test_window_aborts_on_unreconciled_earlier_issue(self):
        team = str(uuid4())
        early = dict(id=str(uuid4()), team_id=team, created_at="2026-01-01T01:00:00+00:00")
        fresh = dict(id=str(uuid4()), team_id=team, created_at="2026-01-02T01:00:00+00:00")
        tracker = Mock()
        tracker.server_time.return_value = "2026-01-02T02:00:00+00:00"
        tracker.list_created.return_value = [fresh, early]
        window = (datetime(2026, 1, 2, tzinfo=UTC), datetime(2026, 1, 3, tzinfo=UTC),
                  frozenset([fresh["id"]]))
        journal = Journal(self.state, self.settings | {"binding": self.binding})
        self.addCleanup(journal.close)
        with self.assertRaises(Hold):
            journal.scan(tracker, {"team_id": team}, window=window)
        self.assertEqual(journal.active(), [])
        tracker.list_created.return_value = [early]
        journal.scan(tracker, {"team_id": team})
        tracker.list_created.return_value = [early, fresh]
        with self.assertRaises(Hold):
            journal.scan(tracker, {"team_id": team}, window=window, authorized=lambda: False)
        self.assertEqual({op["id"] for op in journal.active()}, {early["id"]})
        authorization = iter([True, False])
        with self.assertRaises(Hold):
            journal.scan(tracker, {"team_id": team}, window=window,
                         authorized=lambda: next(authorization))
        self.assertEqual({op["id"] for op in journal.active()}, {early["id"]})
        journal.scan(tracker, {"team_id": team}, window=window)
        self.assertEqual({op["id"] for op in journal.active()}, {early["id"], fresh["id"]})

    def test_standby_reconfiguration_preserves_generation_without_adapter_access(self):
        initial = self.settings.copy()
        self.write("delivery.previous.json", initial)
        self.settings["intake_enabled"] = False
        self.settings.pop("scope_terms")
        self.settings.pop("other_scopes")
        receipt = service.run("reconfigure")
        self.assertEqual(receipt["generation"], self.generation)
        self.assertEqual(service.run("check")["generation"], self.generation)
        self.credential.assert_not_called()

    def test_cli_provider_honors_a_durable_billing_hold_before_activation(self):
        state = self.root / "before-activation"
        with patch.multiple(service, ROOT=state, credential=Mock(return_value="fixture")):
            self.assertFalse(service.billing_hold_active(state))
            first = service.openrouter(lambda _: None, deferred=())
            with patch("uif.worker._OPENROUTER_BILLING_HOLD", Event()):
                first.report_billing_hold()
            raw = (state / "openrouter-billing-hold").read_bytes()
            service.hold_billing(state)
            self.assertEqual((state / "openrouter-billing-hold").read_bytes(), raw)
            with patch("uif.worker._OPENROUTER_BILLING_HOLD", Event()), patch(
                "uif.worker.http.client.HTTPSConnection"
            ) as transport:
                second = service.openrouter(lambda _: None, deferred=())
                with self.assertRaises(UnexpectedBilling):
                    second.probe()
                transport.assert_not_called()
        self.assertFalse((state / "state.db").exists())
