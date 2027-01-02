"""Fake clocks, disposable journals and local-only policy fixtures."""
from datetime import datetime, timedelta, UTC
from types import SimpleNamespace
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

import test_engine
import test_recovery_policy as fixture
from uif import engine, parallel, service, worker


class RetryTiming(TestCase):
    def test_stale_scheduler_snapshot_uses_short_or_elapsed_provider_deadline(self):
        for deadline in (10990, 11005):
            with self.subTest(deadline=deadline):
                case = test_engine.EngineTests()
                self.addCleanup(case.doCleanups)
                case.setUp()
                case.boot(bootstrap=True)
                case.fixture.now += timedelta(seconds=1)
                issue = case.fixture.add_issue()
                op = case.throttle_until(issue, deadline)
                self.assertEqual(op["retry_at"], deadline)
                self.assertEqual(op["provider_not_before"], deadline)
                self.assertEqual(op["attempt"], 1)
                if deadline > 11000:
                    case.scheduler_clock = deadline - 1001
                    case.tick()
                    self.assertEqual(case.operation(issue)["attempt"], 1)
                case.scheduler_clock = deadline - 1000
                case.tick()
                self.assertEqual(case.operation(issue)["attempt"], 2)
                self.assertEqual(case.operation(issue)["op"], op["op"])

    def test_expired_window_rechecks_without_build_and_resumes_original(self):
        case = test_engine.EngineTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.boot(bootstrap=True)
        case.fixture.now += timedelta(seconds=1)
        issue = case.fixture.add_issue()
        wait = dict(grant=None, paths="original")
        case.engine.expired_recovery_wait = lambda op: wait
        case.engine.build = Mock()
        case.tick()
        original = case.operation(issue)
        self.assertEqual(original["attempt"], 0)
        self.assertEqual(original["recovery_wait"], wait)
        case.boot()
        case.engine.expired_recovery_wait = lambda op: wait
        case.engine.executor = Mock()
        with patch("uif.engine.time.time", return_value=original["retry_at"] + 1):
            case.engine.progress(case.journal.active())
        held = case.operation(issue)
        self.assertEqual(held["attempt"], 0)
        self.assertEqual(held["op"], original["op"])
        case.engine.executor.submit.assert_not_called()
        case.engine.expired_recovery_wait = lambda op: None
        case.engine.recovery_changed = lambda route, op: True
        case.engine.progress(case.journal.active())
        self.assertEqual(case.operation(issue)["attempt"], 1)
        case.engine.executor.submit.assert_called_once()

    def test_expired_window_still_allows_cancellation_or_cleared_review(self):
        for cancel in (True, False):
            with self.subTest(cancel=cancel):
                case = test_engine.EngineTests()
                self.addCleanup(case.doCleanups)
                case.setUp()
                case.boot(bootstrap=True)
                fx = case.fixture
                fx.now += timedelta(seconds=1)
                issue = fx.add_issue()
                case.engine.expired_recovery_wait = lambda op: dict(grant=None, paths="original")
                case.tick()
                original = case.operation(issue)
                self.assertEqual(original["attempt"], 0)
                if cancel:
                    fx.issues[issue]["state_id"] = fx.binding["states"]["canceled"]
                    case.tick()
                    current = case.operation(issue)
                    self.assertEqual(current["stage"], "canceled")
                    self.assertEqual(current["attempt"], 0)
                    self.assertFalse(fx.builds)
                else:
                    case.engine.cleared_review = Mock(return_value=True)
                    current = case.finish(issue)
                    self.assertEqual(current["attempt"], 1)
                    case.engine.cleared_review.assert_called_once()
                self.assertEqual(current["op"], original["op"])

    def test_replacement_survives_restart_and_is_consumed_once(self):
        case = test_engine.EngineTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.boot(bootstrap=True)
        case.fixture.now += timedelta(seconds=1)
        issue = case.fixture.add_issue()

        def held(op, text):
            error = engine.Hold()
            error.recovery_wait = {"grant": None, "paths": "fixture"}
            raise error

        case.engine.build = held
        case.tick()
        original = case.operation(issue)
        self.assertEqual(original["attempt"], 1)
        case.boot()
        case.engine.recovery_changed = lambda route, op: True
        case.engine.executor = Mock()
        case.engine.executor.submit.return_value.done.return_value = False
        for now in (11001, 11002):
            with patch("uif.engine.time.time", return_value=now):
                case.engine.progress(case.journal.active())
        current = case.operation(issue)
        self.assertEqual(current["op"], original["op"])
        self.assertEqual(current["effects"], original["effects"])
        self.assertEqual(current["attempt"], 2)
        self.assertEqual(current["retry_at"], 0)
        self.assertNotIn("recovery_wait", current)
        case.engine.executor.submit.assert_called_once()

    def test_legacy_delay_applies_same_clock_in_new_and_resident_lanes(self):
        op = dict(op="original", attempt=11, stage="build", error="CapacityError",
                  retry_at=915, provider_not_before=5)
        e = SimpleNamespace(j=Mock(), stopping=Event(), scan=Mock(),
                            permits=lambda _: True, running=None, interrupted=lambda: False,
                            revoke=Mock(), step=Mock(side_effect=engine.Hold()))
        e.j.active.return_value = [op]
        e.defer = Mock()
        with patch("uif.parallel.ThreadPoolExecutor") as executor:
            pool = parallel.DeliveryPool(e)
            pool._submit = Mock()
            for now in (4, 5):
                with patch("uif.parallel.time", return_value=now), patch("uif.engine.time.time", return_value=now):
                    pool.tick()
                    engine.Engine.progress(e, [op])
                    self.assertEqual(pool._submit.call_count, int(now == 5))
                    self.assertEqual(e.step.call_count, int(now == 5))
            executor.return_value.submit.assert_not_called()
        self.assertEqual(op["attempt"], 11)
        for change in (dict(inference_pending={}), dict(stage="push"), dict(error="Hold")):
            self.assertFalse(engine.retry_ready(e, op | change, 6))


class PolicyReadiness(TestCase):
    def setUp(self):
        fx = self.fx = fixture.Recovery()
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        fx.recovery_only()
        self.op = fx.op | dict(attempt=1, retry_at=900, error="Hold")
        self.e = SimpleNamespace(
            _route=lambda op: SimpleNamespace(config=fx.cfg),
            recovery_changed=lambda route, op: service.recovery_changed(fx.j, fx.source, fx.cfg, route, op),
        )

    def wait(self):
        fx = self.fx
        with self.assertRaises(engine.Hold) as error:
            fx.client()
        self.op["recovery_wait"] = error.exception.recovery_wait

    def ready(self, **changes):
        return engine.retry_ready(self.e, self.op | changes, 315)

    def tearDown(self):
        self.fx.f.https.assert_not_called()

    def test_window_preflight_preserves_binding_and_optional_policy(self):
        fx = self.fx
        self.assertIsNone(service.expired_recovery_wait(self.op))
        fx.approval["expires"] = fx.approval["valid_from"]
        fx.save()
        self.wait()
        self.assertEqual(service.expired_recovery_wait(self.op), self.op["recovery_wait"])
        fx.identity["paths"] = ["other.md"]
        fx.save()
        self.assertEqual(service.expired_recovery_wait(self.op), self.op["recovery_wait"])
        fx.grant.unlink()
        self.assertIsNone(service.expired_recovery_wait(self.op))

    def test_incomplete_policy_replacement_honors_only_live_provider_deadline(self):
        fx = self.fx
        start = fx.approval.pop("valid_from")
        fx.save()
        self.op["recovery_wait"] = service.expired_recovery_wait(self.op)
        self.assertIsNotNone(self.op["recovery_wait"])
        self.assertFalse(self.ready(provider_not_before=314))
        fx.approval["valid_from"] = start
        fx.save()
        self.assertFalse(self.ready(provider_not_before=316))
        self.assertTrue(self.ready(provider_not_before=315))

    def test_preflight_does_not_pin_stale_policy_paths_before_checkout(self):
        fx = self.fx
        end = fx.approval["expires"]
        paths = fx.identity["paths"]
        fx.identity["paths"] = ["unverified.md"]
        fx.approval["expires"] = fx.approval["valid_from"]
        fx.save()
        self.op["recovery_wait"] = service.expired_recovery_wait(self.op)
        self.assertIsNone(self.op["recovery_wait"]["paths"])
        self.assertFalse(self.ready())
        fx.identity["paths"] = paths
        fx.approval["expires"] = end
        fx.save()
        self.assertTrue(self.ready())

    def test_expired_grant_then_replacement_only_for_original_scope(self):
        fx = self.fx
        end = fx.approval["expires"]
        fx.approval["expires"] = fx.approval["valid_from"]
        fx.save()
        self.wait()
        self.assertFalse(self.ready())
        fx.approval["expires"] = end
        fx.save()
        self.assertTrue(self.ready())
        for key in ("owner", "op", "scope", "id", "request_key", "repository_id", "origin_project"):
            self.assertFalse(self.ready(**{key: "unrelated"}))
        for change in (dict(error="Uncertain"), dict(stage="new"), dict(inference_pending={}),
                       dict(provider_not_before=320), dict(recovery_wait=None)):
            self.assertFalse(self.ready(**change))
        fx.identity["paths"] = ["other.md"]
        fx.save()
        self.assertFalse(self.ready())
        fx.grant.unlink()
        self.assertFalse(self.ready())

    def test_future_grant_requires_valid_start_and_unchanged_authority(self):
        fx = self.fx
        start = datetime.now(UTC) + timedelta(minutes=1)
        fx.approval["valid_from"] = start.isoformat()
        fx.save()
        self.wait()
        self.assertFalse(self.ready())
        with patch("uif.recovery.datetime") as clock:
            clock.now.return_value = start
            self.assertTrue(self.ready())
            with patch.object(service, "configuration", return_value=({}, None)):
                self.assertFalse(self.ready())

    def test_release_change_requires_matching_current_grant(self):
        fx = self.fx
        previous = fx.identity["release"]
        fx.identity["release"] = {"commit": "previous"}
        fx.save()
        self.wait()
        self.assertFalse(self.ready())
        fx.identity["release"] = previous
        fx.save()
        self.assertTrue(self.ready())
        fx.grant.write_bytes(b"{")
        self.assertFalse(self.ready())

    def test_no_spurious_retry_on_same_grant_or_explicit_backoff(self):
        fx = self.fx
        client = Mock(account=worker.OpenRouter.account)
        grant = service.restrict_delivery(client, fx.j, fx.source, fx.cfg, fx.cfg,
                                          fx.op, "example/source", {fixture.DOC})
        pool = service.DeliveryProviders(client, Mock(), grant, {fixture.DOC})
        for allowed in (False, True):
            client.ask.side_effect = worker.CapacityError("fixture", allow_fallback=allowed)
            with self.assertRaises(worker.CapacityError) as failure:
                pool.probe()
            self.assertEqual(hasattr(failure.exception, "recovery_wait"), allowed)
        self.op.update(recovery_wait=failure.exception.recovery_wait, error="CapacityError")
        self.assertFalse(self.ready())
        with fx.grant.open("ab") as out:
            out.write(b"\n")
        self.assertFalse(self.ready())
        fx.approval["public_only"] = False
        fx.save()
        self.assertFalse(self.ready())
        fx.approval["public_only"] = True
        fx.approval["expires"] = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
        fx.save()
        self.assertTrue(self.ready())
