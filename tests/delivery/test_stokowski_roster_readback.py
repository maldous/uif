import json
import os
from dataclasses import replace
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from uif.provider_discovery import Adapter, NormalProviderDiscovery
from uif.provider_pool import ProviderRoute
from uif.stokowski_dynamic_roster import EnrolledModelSource, ProviderEnrollment, QualifiedModel, QualifiedModelRoster
from uif import stokowski_roster_readback as readback


class RosterReadbackTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 125
        self.clock = lambda: self.now
        self.route = ProviderRoute("author-candidate", "openrouter", "opencode", "one:free",
                                   "1"*64, "2"*64, "3"*64, "4"*64, "workspace",
                                   "project", "maldous/uif", frozenset({"author"}))
        self.fixed = replace(self.route, route_id="codex-assess", provider="codex",
                             client="codex", model="gpt-fixture", roles=frozenset({"assess"}))
        self.discover = NormalProviderDiscovery(
            (Adapter(self.fixed, lambda: self.fail("reader called"), self.forbidden),),
            clock=self.clock, interval=20, timeout=8,
        )
        self.roster = QualifiedModelRoster(clock=self.clock)
        self.pid, self.invocation = 900, "a" * 32

    def forbidden(self, *_):
        self.fail("provider authority was invoked")

    def accept(self, route=None):
        route = route or self.route
        binding = ProviderEnrollment(route.provider, route.client, route.client_build_sha256,
                                     route.account_sha256, route.credential_epoch_sha256,
                                     route.workspace_id, route.project_id, route.repository, route.roles)
        cb = self.roster.bind_source(EnrolledModelSource(binding, self.forbidden, None, self.forbidden))
        return cb

    def view(self, fixed_ids=None):
        return readback.snapshot(self.roster, self.discover, fixed_ids or set(),
                                 invocation_id=self.invocation, pid=self.pid)

    def test_contains_actual_observations_and_never_exports_evidence(self):
        self.accept()((QualifiedModel(self.route, "do not expose this", 131),),
                      observed_at=120, expires_at=135)
        self.discover._state[self.fixed.route_id] = "observed"
        self.discover._observation_at[self.fixed.route_id] = 124
        value = self.view()
        self.assertEqual([(r["model"], r["state"]) for r in value["routes"]],
                         [("gpt-fixture", "observed"), ("one:free", "fresh-roster-candidate")])
        self.assertFalse(value["per_attempt_checked"])
        payload = json.dumps(value)
        for secret in ("do not expose this", self.route.route_id, self.route.account_sha256,
                       self.route.credential_epoch_sha256, self.route.repository):
            self.assertNotIn(secret, payload)
        self.now = 131
        self.assertEqual(self.view()["routes"][1]["reason"], "observation-stale")

    def test_withdrawal_collision_and_reader_hold(self):
        accept = self.accept()
        accept((QualifiedModel(self.route, object()),), observed_at=120, expires_at=135)
        self.discover._state[self.fixed.route_id] = "reader-throttled"
        rows = self.view({self.route.route_id})["routes"]
        self.assertEqual([r["reason"] for r in rows], ["reader-throttled", "route-id-collision"])
        accept((), observed_at=123, expires_at=135)
        self.assertEqual(self.view()["routes"][1]["reason"], "no-qualified-models")

    def test_local_readback_checks_identity_permissions_and_age(self):
        self.accept()((QualifiedModel(self.route, object(), 131),),
                      observed_at=120, expires_at=135)
        with tempfile.TemporaryDirectory() as temp, patch.object(readback, "_DIRECTORY", Path(temp)):
            file = Path(temp) / readback._FILENAME
            readback._publish(self.view())
            self.assertEqual(stat.S_IMODE(file.stat().st_mode), 0o600)
            with patch.object(readback, "_unit_identity", return_value=(self.pid, self.invocation)):
                self.assertEqual(readback.read_live(now=128)["routes"][1]["state"],
                                 "fresh-roster-candidate")
                self.assertEqual(readback.read_live(now=131)["routes"][1]["reason"],
                                 "observation-stale")
            with patch.object(readback, "_unit_identity", return_value=(self.pid, "b" * 32)):
                with self.assertRaisesRegex(ValueError, "current Native service"):
                    readback.read_live(now=128)
            os.chmod(file, 0o644)
            with self.assertRaisesRegex(ValueError, "private and bounded"):
                readback._read()

    async def test_outside_foo_disabled_and_readback_failure_inert(self):
        with patch.dict(os.environ, {"RUNTIME_DIRECTORY": "/run/elsewhere", "INVOCATION_ID": self.invocation}):
            readback.bind_local_roster_readback(self.roster, self.discover, set())
        self.assertIsNone(self.discover._roster_notice)
        with patch.dict(os.environ, {"RUNTIME_DIRECTORY": str(readback._DIRECTORY),
                                    "INVOCATION_ID": self.invocation}):
            readback.bind_local_roster_readback(self.roster, self.discover, set())
        self.assertIsNotNone(self.discover._roster_notice)
        accept = self.accept()
        with patch.object(readback, "_publish", side_effect=OSError):
            self.discover._running = True
            accept((QualifiedModel(self.route, object()),), observed_at=120, expires_at=135)
            import asyncio
            await asyncio.sleep(0)
        self.assertIn(self.route.route_id, self.roster._current())

    def test_installed_dynamic_assess_retirement_updates_projection(self):
        route = replace(self.route, roles=frozenset({"assess"}))
        adapter = Adapter(route, self.forbidden, self.forbidden)
        notices = []
        self.discover._roster_notice = lambda: notices.append(self.view())
        self.discover.replace_ordinary_assessment_adapters((adapter,))
        self.discover._observation_at[route.route_id] = 120
        self.discover.replace_ordinary_assessment_adapters(())
        self.assertEqual(len(notices), 2)
        self.assertIn(route.model, [r["model"] for r in notices[0]["routes"]])
        self.assertNotIn(route.model, [r["model"] for r in notices[1]["routes"]])
        self.assertNotIn(route.route_id, self.discover._observation_at)

    def test_bound_per_role_does_not_starve_independent_roles(self):
        self.discover.adapters = tuple(
            Adapter(replace(self.fixed, route_id=f"route-{i}", model=f"stock-{i}"),
                    self.forbidden, self.forbidden) for i in range(65)
        )
        self.accept()((QualifiedModel(self.route, object()),), observed_at=120, expires_at=135)
        value = self.view()
        self.assertTrue(value["truncated"])
        self.assertEqual(len(value["routes"]), 65)
        self.assertEqual(value["routes"][-1]["role"], "author")

    def test_review_observed_and_held_rows_are_visible_without_publisher(self):
        review = replace(self.route, route_id="independent-review", roles=frozenset({"review"}))
        self.accept(review)((QualifiedModel(review, "private-review-evidence", 131),),
                            observed_at=120, expires_at=135)
        publisher = replace(self.route, route_id="deterministic-publisher", roles=frozenset({"publish"}))
        self.discover.adapters += (Adapter(publisher, self.forbidden, self.forbidden),)
        rows = self.view()["routes"]
        self.assertEqual([r["role"] for r in rows], ["assess", "review"])
        self.assertEqual(rows[-1]["state"], "fresh-roster-candidate")
        self.assertNotIn("private-review-evidence", json.dumps(rows))
        self.now = 132
        self.assertEqual(self.view()["routes"][-1]["reason"], "observation-stale")

    def test_three_large_role_catalogues_are_bounded_fair_and_deterministic(self):
        self.discover.adapters = tuple(
            Adapter(replace(self.fixed, route_id=f"{role}-{i}", model=f"{role}-{i}",
                            roles=frozenset({role})), self.forbidden, self.forbidden)
            for role in ("review", "author", "assess") for i in range(150)
        )
        first = self.view()
        self.assertEqual(len(first["routes"]), 128)
        counts = {role: sum(row["role"] == role for row in first["routes"])
                  for role in ("assess", "author", "review")}
        self.assertEqual(counts, {"assess": 43, "author": 43, "review": 42})
        self.assertTrue(first["truncated"])
        self.discover.adapters = tuple(reversed(self.discover.adapters))
        self.assertEqual(first, self.view())
