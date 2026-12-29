import json
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from uif.observability import envelope
from uif.ops_adapters import ReadGrants
from uif.ops_core import Core, validate
from uif.ops_sentry import (
    SentryRateLimited,
    SentryReadBudget,
    SentrySource,
    SentryUnavailable,
    _request,
    normalize_project_map,
)

LINEAR = str(UUID(int=21))
OTHER_LINEAR = str(UUID(int=22))
COMPONENTS = ["100", "101"]
REVISION = "a" * 40
TOKEN = "synthetic_test_token_value"
STAMP = "2026-12-29T00:00:00+00:00"
BEFORE = "2026-12-28T00:00:00+00:00"
ORG = "123"
PRIVATE = "fixture customer data"


def config():
    return {
        "host": "us.sentry.io",
        "organization_id": ORG,
        "projects": {
            LINEAR: COMPONENTS,
            OTHER_LINEAR: ["102"],
        },
    }


class Fixture:
    def __init__(self):
        self.paths = []
        self.events = []
        self.fail = None
        self.cursor = None

    def __call__(self, host, path, token):
        if host != "us.sentry.io" or token != TOKEN:
            raise AssertionError("Unexpected Sentry destination or read credential")
        parts = urlsplit(path)
        prefix = f"/api/0/organizations/{ORG}/"
        if not parts.path.startswith(prefix):
            raise AssertionError("Unexpected Sentry organization")
        resource = parts.path.removeprefix(prefix).strip("/")
        args = parse_qs(parts.query, keep_blank_values=True)
        self.paths.append((resource, args))
        if self.fail == resource:
            raise SentryUnavailable("permission_denied")
        if resource == "projects":
            return [
                {"id": "100", "hasAccess": True},
                {"id": "101", "hasAccess": True},
                {"id": "102", "hasAccess": False},
                {"id": "999", "hasAccess": True, "name": PRIVATE},
            ], None
        if resource == "stats_v2":
            return {
                "start": BEFORE,
                "end": STAMP,
                "groups": [
                    {
                        "by": {"project": 100, "outcome": "accepted"},
                        "totals": {"sum(quantity)": 8},
                    },
                    {
                        "by": {"project": 100, "outcome": "rate_limited"},
                        "totals": {"sum(quantity)": 3},
                    },
                ],
            }, None
        if resource == "workflows":
            return [
                {
                    "id": "9",
                    "type": "alert",
                    "enabled": False,
                    "organizationId": ORG,
                    "name": PRIVATE,
                    "owner": PRIVATE,
                    "lastTriggered": STAMP,
                }
            ], None
        if resource == "issues":
            return [
                {
                    "id": "17",
                    "project": {"id": "100", "slug": PRIVATE},
                    "status": "unresolved",
                    "firstSeen": BEFORE,
                    "lastSeen": STAMP,
                    "count": "21",
                    "title": PRIVATE,
                    "level": "error",
                    "metadata": {"value": PRIVATE},
                }
            ], self.cursor
        if resource == "events" and args["sort"] == ["-received"]:
            return {
                "data": [
                    {"project.id": 100, "received": STAMP},
                    {"project.id": 100, "received": BEFORE},
                ]
            }, None
        if resource == "events":
            return {"data": self.events, "meta": {"raw": PRIVATE}}, self.cursor
        if resource == "releases":
            return [
                {
                    "id": 26,
                    "projects": [{"id": 100}, {"id": 999}],
                    "version": REVISION,
                    "ref": REVISION,
                    "dateCreated": STAMP,
                    "authors": [PRIVATE],
                }
            ], self.cursor
        raise AssertionError("Unexpected Sentry endpoint")


class SentryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = Fixture()
        self.source = SentrySource(
            config(),
            lambda: TOKEN,
            request=self.fixture,
            now=lambda: datetime.fromisoformat(STAMP),
        )

    def test_sentry_reuses_existing_envelope_correlation_and_drops_payloads(self):
        payload = json.loads(
            envelope(REVISION, "poll", "runtime", LINEAR, "production").splitlines()[-1]
        )
        correlation = payload["tags"]["correlation"]
        self.fixture.events = [
            {
                "id": payload["event_id"],
                "timestamp": STAMP,
                "issue.id": 71,
                "project.id": 100,
                "environment": "production",
                "release": REVISION,
                "level": "error",
                "correlation": correlation,
                "message": PRIVATE,
                "user": PRIVATE,
                "stacktrace": PRIVATE,
            }
        ]
        args = {
            "project": LINEAR,
            "component": "100",
            "view": "events",
            "release": REVISION,
            "environment": "production",
            "correlation": correlation,
        }
        checked = validate(Core.specs["get_sentry"], args)
        result = self.source.get_sentry(**checked)
        self.assertEqual(
            result["items"],
            [
                {
                    "id": payload["event_id"],
                    "issue_id": "71",
                    "component": "100",
                    "timestamp": STAMP,
                    "environment": "production",
                    "release": REVISION,
                    "level": "error",
                    "correlation": correlation,
                }
            ],
        )
        resource, args = self.fixture.paths[0]
        self.assertEqual(resource, "events")
        self.assertEqual(args["project"], ["100"])
        self.assertEqual(
            args["query"], [f"release:{REVISION} correlation:{correlation}"]
        )
        self.assertNotIn(PRIVATE, str(result))

    def test_issues_releases_regression_and_alerts_are_projected_and_bounded(self):
        result = self.source.get_sentry(LINEAR, view="regressions", period="14d")
        self.assertEqual(result["items"][0]["count"], 21)
        self.assertEqual(self.fixture.paths[-1][1]["query"], ["is:regressed"])
        self.assertEqual(self.fixture.paths[-1][1]["project"], COMPONENTS)
        self.assertNotIn(PRIVATE, str(result))
        releases = self.source.get_sentry(LINEAR, view="releases")
        self.assertEqual(releases["items"][0]["components"], ["100"])
        self.assertNotIn(PRIVATE, str(releases))
        alerts = self.source.get_sentry(LINEAR, component="101", view="alerts")
        self.assertEqual(
            alerts["items"], [{"id": "9", "enabled": False, "last_triggered": None}]
        )
        self.assertNotIn(PRIVATE, str(alerts))

    def test_scope_filter_and_cursor_validation_prevent_unbound_reads(self):
        for args in (
            {"project": str(UUID(int=90))},
            {"project": LINEAR, "component": "102"},
        ):
            with self.assertRaises(PermissionError):
                self.source.get_sentry(**args)
        for args in (
            {"correlation": "a:1 OR arbitrary"},
            {"limit": True},
            {"period": "1000d"},
            {"cursor": "https://example.com"},
            {"release": "abc*"},
            {"view": "alerts", "environment": "production"},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.source.get_sentry(LINEAR, **args)
        self.assertFalse(self.fixture.paths)
        self.fixture.cursor = "1:2:0"
        self.assertEqual(
            self.source.get_sentry(LINEAR)["next_cursor"], self.fixture.cursor
        )
        self.assertEqual(
            self.source.get_sentry(LINEAR, cursor="1:2:0")["reason"],
            "unexpected_pagination",
        )
        self.assertEqual(self.fixture.paths[-1][1]["cursor"], ["1:2:0"])
        result = self.source.get_sentry(LINEAR, component="101")
        self.assertEqual(result["reason"], "scope_or_schema_mismatch")
        self.assertEqual(result["items"], [])

    def test_health_distinguishes_inventory_visibility_outcomes_and_alert_delivery(
        self,
    ):
        result = self.source.health()
        evidence = result["evidence"]
        self.assertEqual(result["state"], "degraded")
        self.assertEqual(
            evidence["projects"][0]["components"][0],
            {
                "id": "100",
                "state": "visible",
                "accepted_errors_24h": 8,
                "dropped_errors_24h": 3,
                "last_ingestion_at": STAMP,
            },
        )
        self.assertIsNone(
            evidence["projects"][0]["components"][1]["accepted_errors_24h"]
        )
        self.assertEqual(
            evidence["projects"][1]["components"][0]["state"], "unavailable"
        )
        self.assertEqual(evidence["alerts"]["delivery"], "unverified")
        self.assertEqual(evidence["alerts"]["disabled"], 1)
        self.assertEqual(evidence["quota"]["state"], "unverified")
        self.assertNotIn("999", str(result))
        self.fixture.fail = "stats_v2"
        failed = self.source.health()["evidence"]
        self.assertEqual(failed["outcomes"]["reason"], "permission_denied")
        self.assertIsNone(failed["projects"][0]["components"][0]["accepted_errors_24h"])
        self.assertEqual(failed["alerts"]["state"], "observed")

    def test_mounted_grant_is_required_and_rechecked(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            grant = ReadGrants(root, REVISION, {"repository": "sample/fixture"})
            grant._sentry_budget = SentryReadBudget(transport=self.fixture)
            self.assertEqual(
                grant.call("get_sentry", {"project": LINEAR})["state"], "unavailable"
            )
            settings = {
                "release": REVISION,
                "expires": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                "sentry": config(),
            }
            for name, content in [
                ("sources.json", json.dumps(settings)),
                ("operations-sentry-read", TOKEN),
            ]:
                path = root / name
                path.touch(mode=0o600)
                path.write_text(content)
            health = next(
                item
                for item in grant.call("get_integrations", {})["items"]
                if item["name"] == "sentry"
            )
            self.assertEqual(health["state"], "degraded")
            self.assertEqual(
                grant.call("get_sentry", {"project": LINEAR})["state"], "observed"
            )
            with self.assertRaises(PermissionError):
                grant.call("get_sentry", {"project": LINEAR, "component": "102"})

            def change_grant(*args):
                result = self.fixture(*args)
                settings["sentry"]["projects"].pop(LINEAR)
                (root / "sources.json").write_text(json.dumps(settings))
                return result

            grant._sentry_budget = SentryReadBudget(transport=change_grant)
            with self.assertRaisesRegex(RuntimeError, "grant or source unavailable"):
                grant.call("get_sentry", {"project": LINEAR})

    def test_project_binding_rejects_ambiguous_ids(self):
        for mapping in (
            {LINEAR: ["101", "101"]},
            {LINEAR: ["101"], OTHER_LINEAR: ["101"]},
            {LINEAR: ["-1"]},
            {"anqr": ["101"]},
        ):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                normalize_project_map(mapping)

    def test_credential_rotation_discards_results_in_flight(self):
        tokens = iter([TOKEN, "rotated_test_token_value"])
        source = SentrySource(config(), lambda: next(tokens), request=self.fixture)
        result = source.get_sentry(LINEAR)
        self.assertEqual(result["reason"], "credential_changed")
        self.assertEqual(result["items"], [])

    def test_http_never_follows_redirects_and_uses_only_validated_cursor(self):
        with patch("uif.ops_sentry.http.client.HTTPSConnection") as connection:
            instance = connection.return_value
            response = MagicMock(status=302)
            instance.getresponse.return_value.__enter__.return_value = response
            with self.assertRaisesRegex(SentryUnavailable, "source_unavailable"):
                _request("us.sentry.io", "/api/0/", TOKEN)
            self.assertEqual(instance.request.call_count, 1)
            response.read.assert_not_called()
            response.status = 200
            response.read.return_value = b"[]"
            response.getheader.return_value = (
                '<https://untrusted.test>; rel="next"; results="true"; cursor="0:4:0"'
            )
            self.assertEqual(_request("us.sentry.io", "/api/0/", TOKEN), ([], "0:4:0"))
            self.assertEqual(instance.request.call_args.args, ("GET", "/api/0/"))
            instance.close.assert_called()

    def test_provider_retry_after_blocks_further_reads_through_same_budget(self):
        now = [0.0]
        calls = []

        def transport(*args):
            calls.append(True)
            if len(calls) == 1:
                raise SentryRateLimited("120")
            return [], None

        budget = SentryReadBudget(transport=transport, clock=lambda: now[0])
        with self.assertRaises(SentryRateLimited):
            budget.request("us.sentry.io", "/api/0/", TOKEN)
        now[0] = 119
        with self.assertRaisesRegex(SentryUnavailable, "rate_limited"):
            budget.request("us.sentry.io", "/api/0/", TOKEN)
        self.assertEqual(len(calls), 1)
        now[0] = 120
        self.assertEqual(budget.request("us.sentry.io", "/api/0/", TOKEN), ([], None))
