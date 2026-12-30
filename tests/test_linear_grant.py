"""Offline contracts for the independently custodied Linear app grant."""

import io
import json
import os
import stat
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs
from uuid import uuid4

from uif import linear_grant, service
from uif.tracker import (
    LinearError,
    LinearNotSubmitted,
    LinearUnauthorized,
    LinearUncertain,
)

SCOPES = ["read", "issues:create", "comments:create"]
TOKEN_URL = "/oauth/token"
GRAPHQL_URL = "https://api.linear.app/graphql"


def dummy():
    return f"fixture-{uuid4().hex}"


class GraphQLResponse(io.BytesIO):
    def __init__(self, data, **extra):
        super().__init__(json.dumps({"data": data, **extra}).encode())
        self.headers = {}


class LinearGrantTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.root / "linear-writer"
        self.directory.mkdir(mode=0o700)
        self.path = self.directory / "token.json"
        self.now = datetime(2026, 12, 31, 1, tzinfo=UTC)
        self.access, self.refresh = dummy(), dummy()
        self.next_access, self.next_refresh = dummy(), dummy()
        self.workspace, self.team, self.viewer, self.creator = (str(uuid4()) for _ in range(4))
        self.descriptor = {
            "schema": "uif-linear-pkce-v1",
            "client_id": dummy(),
            "workspace_id": self.workspace,
            "team_id": self.team,
            "viewer_id": self.viewer,
        }
        self.binding = {
            **{key: self.descriptor[key] for key in ("workspace_id", "team_id", "viewer_id")},
            "workspace_key": dummy(),
            "team_key": "T" + uuid4().hex[:7].upper(),
            "creator_ids": [self.creator],
        }
        self.identity = {
            "organization": {
                "id": self.workspace,
                "urlKey": self.binding["workspace_key"],
                "archivedAt": None,
            },
            "viewer": {
                "id": self.viewer,
                "app": True,
                "active": True,
                "archivedAt": None,
                "organization": {"id": self.workspace},
            },
            "teams": {
                "nodes": [
                    {
                        "id": self.team,
                        "key": self.binding["team_key"],
                        "archivedAt": None,
                        "organization": {"id": self.workspace},
                    }
                ],
                "pageInfo": {"hasNextPage": False},
            },
        }
        self.state = {
            "schema": 1,
            "actor": "app",
            "verified_for": {k: v for k, v in self.binding.items() if k != "creator_ids"},
            "client_id": self.descriptor["client_id"],
            "redirect_uri": "http://127.0.0.1:8765/oauth/callback",
            "scope": SCOPES.copy(),
            "token_type": "Bearer",
            "access_token": self.access,
            "refresh_token": self.refresh,
            "expires_at": (self.now + timedelta(hours=1)).isoformat(),
        }
        self.save()
        self.graphql = Mock()
        self.graphql.open.side_effect = self.graphql_response
        self.graphql_calls = []
        self.token_response = Mock(status=200)
        self.set_token_reply()
        self.connection = Mock()
        self.connection.getresponse.return_value = self.token_response
        self.https = self.enterContext(
            patch.object(linear_grant, "HTTPSConnection", return_value=self.connection)
        )
        self.enterContext(patch("uif.tracker.build_opener", return_value=self.graphql))
        self.enterContext(patch.object(linear_grant, "_now", side_effect=lambda: self.now))

    def save(self, **overrides):
        self.path.write_text(json.dumps(self.state | overrides))
        self.path.chmod(0o600)

    def read(self):
        return json.loads(self.path.read_text())

    def grant(self):
        return linear_grant.AppGrant(self.root, self.descriptor, self.binding)

    def tracker(self):
        with patch.object(service, "ROOT", self.root):
            return service.linear_tracker(json.dumps(self.descriptor), self.binding)

    def set_token_reply(self, **overrides):
        payload = {
            "token_type": "Bearer",
            "scope": " ".join(SCOPES),
            "expires_in": 86400,
            "access_token": self.next_access,
            "refresh_token": self.next_refresh,
        }
        self.token_response.read.return_value = json.dumps(payload | overrides).encode()

    def graphql_response(self, request, *, timeout):
        self.assertEqual(request.full_url, GRAPHQL_URL)
        self.assertEqual(request.method, "POST")
        self.assertEqual(timeout, 20)
        envelope = json.loads(request.data)
        query = envelope["query"]
        token = request.get_header("Authorization")
        self.assertIn(token, {f"Bearer {self.access}", f"Bearer {self.next_access}"})
        self.graphql_calls.append((query, token))
        if "query Writer" in query:
            self.assertIn("teams(first: 2)", query)
            self.assertNotIn("filter:", query)
        return GraphQLResponse(self.identity)

    def assert_unavailable(self, operation):
        with self.assertRaisesRegex(LinearError, "^Linear app authorization unavailable$") as exc:
            operation()
        self.assertTrue(exc.exception.__suppress_context__)

    def test_service_selects_app_and_sends_the_verified_bearer(self):
        tracker = self.tracker()
        for _ in range(2):
            self.assertEqual(tracker.identity()["viewer_id"], self.viewer)
        self.assertEqual(len(self.graphql_calls), 3)
        self.assertIn("query Writer", self.graphql_calls[0][0])
        self.assertTrue(all(token == f"Bearer {self.access}" for _, token in self.graphql_calls))
        self.https.assert_not_called()
        self.assertEqual(self.read(), self.state)

    def test_no_human_fallback_when_app_is_missing_mismatched_or_unavailable(self):
        self.path.unlink()
        self.assert_unavailable(self.tracker().identity)
        self.save()
        self.identity["viewer"]["app"] = False
        self.assert_unavailable(self.tracker().identity)
        self.assertEqual(len(self.graphql_calls), 1)
        self.assertIn("query Writer", self.graphql_calls[0][0])
        self.https.assert_not_called()
        with self.assertRaises(LinearError):
            linear_grant.AppGrant(self.root, self.descriptor, self.binding | {"creator_ids": [self.viewer]})
        with self.assertRaises(LinearError):
            linear_grant.AppGrant(self.root, self.descriptor | {"viewer_id": str(uuid4())}, self.binding)

    def test_exact_active_app_workspace_and_unfiltered_team_are_required(self):
        for section, changes in (
            ("viewer", {"active": False}),
            ("viewer", {"archivedAt": self.now.isoformat()}),
            ("viewer", {"id": str(uuid4())}),
            ("organization", {"id": str(uuid4())}),
            ("organization", {"archivedAt": self.now.isoformat()}),
            ("teams", {"nodes": []}),
            (
                "teams",
                {
                    "nodes": [
                        {
                            "id": str(uuid4()),
                            "key": "OTHER",
                            "archivedAt": None,
                            "organization": {"id": self.workspace},
                        }
                    ]
                },
            ),
            ("teams", {"pageInfo": {"hasNextPage": True}}),
            ("teams", {"nodes": self.identity["teams"]["nodes"] * 2}),
        ):
            with self.subTest(section=section, changes=changes), patch.dict(self.identity[section], changes):
                self.save()
                self.assert_unavailable(self.grant())
                self.assertTrue(self.read()["refused"])
        self.https.assert_not_called()

    def test_grant_requires_private_directory_single_link_and_regular_owner_file(self):
        self.path.chmod(0o640)
        self.assert_unavailable(self.grant())
        self.path.chmod(0o600)
        self.directory.chmod(0o750)
        self.assert_unavailable(self.grant())
        self.directory.chmod(0o700)
        other = self.root / "other.json"
        os.link(self.path, other)
        self.assert_unavailable(self.grant())
        self.path.unlink()
        self.path.symlink_to(other)
        self.assert_unavailable(self.grant())
        self.assertEqual(json.loads(other.read_text()), self.state)
        self.path.unlink()
        os.mkfifo(self.path, 0o600)
        self.assert_unavailable(self.grant())
        self.path.unlink()
        self.save()
        alternate = self.root / "alternate"
        self.directory.rename(alternate)
        self.directory.symlink_to(alternate, target_is_directory=True)
        self.assert_unavailable(self.grant())
        self.graphql.open.assert_not_called()
        self.https.assert_not_called()

    def test_grant_rejects_extra_scopes_and_invalid_typed_state_without_transport(self):
        for invalid in (
            {"schema": True},
            {"actor": "user"},
            {"token_type": "Basic"},
            {"client_id": dummy()},
            {"scope": SCOPES + ["write"]},
            {"scope": ["read", "issues:create", "issues:create"]},
            {"expires_at": (self.now + timedelta(days=2)).isoformat()},
        ):
            with self.subTest(invalid=invalid):
                self.save(**invalid)
                self.assert_unavailable(self.grant())
        self.graphql.open.assert_not_called()
        self.https.assert_not_called()

    def test_refresh_writes_a_preimage_then_atomically_replaces_the_pair(self):
        margin = self.now + timedelta(minutes=5)
        self.save(expires_at=(margin + timedelta(seconds=1)).isoformat())
        grant = self.grant()
        self.assertEqual(grant(), self.access)
        self.https.assert_not_called()
        self.now += timedelta(seconds=1)
        original_fd = os.open(self.path, os.O_RDONLY)
        with os.fdopen(original_fd) as original:

            def receive_refresh_reply():
                pending = self.read()
                self.assertEqual(pending["pending_at"], self.now.isoformat())
                self.assertEqual(
                    (pending["access_token"], pending["refresh_token"]), (self.access, self.refresh)
                )
                return self.token_response

            self.connection.getresponse.side_effect = receive_refresh_reply
            grant.keep_current()
            self.assertEqual(grant(), self.next_access)
            self.assertEqual(json.load(original)["refresh_token"], self.refresh)
            self.assertNotEqual(os.fstat(original.fileno()).st_ino, self.path.stat().st_ino)
        self.https.assert_called_once_with("api.linear.app", timeout=20)
        self.connection.request.assert_called_once()
        args, kwargs = self.connection.request.call_args
        self.assertEqual(args, ("POST", TOKEN_URL))
        self.assertEqual(
            parse_qs(kwargs["body"].decode()),
            {
                "grant_type": ["refresh_token"],
                "client_id": [self.descriptor["client_id"]],
                "refresh_token": [self.refresh],
            },
        )
        self.assertEqual(kwargs["headers"]["Content-Type"], "application/x-www-form-urlencoded")
        self.connection.close.assert_called_once()
        self.assertEqual(
            self.read(),
            self.state
            | {
                "access_token": self.next_access,
                "refresh_token": self.next_refresh,
                "expires_at": (self.now + timedelta(days=1)).isoformat(),
            },
        )
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(self.graphql_calls[-1][1], f"Bearer {self.next_access}")

    def test_lost_response_recovers_original_refresh_within_window(self):
        self.save(expires_at=self.now.isoformat())
        original_time = self.now.isoformat()
        self.connection.getresponse.side_effect = OSError(self.refresh)
        self.assert_unavailable(self.grant())
        before = self.read()
        self.assertEqual(before["pending_at"], original_time)
        self.assertEqual(before["refresh_token"], self.refresh)
        self.now += timedelta(minutes=15)
        self.assert_unavailable(self.grant())
        self.assertEqual(self.read()["pending_at"], original_time)
        self.now += timedelta(minutes=13, seconds=59)
        self.connection.getresponse.side_effect = None
        self.assertEqual(self.grant()(), self.next_access)
        first, retry, recovered = self.connection.request.call_args_list
        self.assertEqual(first, retry)
        self.assertEqual(first, recovered)
        self.assertNotIn("pending_at", self.read())
        self.assertEqual(self.read()["refresh_token"], self.next_refresh)

    def test_expired_or_backwards_refresh_window_never_submits(self):
        for elapsed in (timedelta(minutes=29), timedelta(minutes=30), timedelta(seconds=-1)):
            with self.subTest(elapsed=elapsed):
                pending = (self.now - elapsed).isoformat()
                self.save(pending_at=pending)
                self.assert_unavailable(self.grant())
                self.assertEqual(self.read()["pending_at"], pending)
                self.https.assert_not_called()
                self.graphql.open.assert_not_called()

    def test_replacement_failure_preserves_original_pending_pair(self):
        self.save(expires_at=self.now.isoformat())
        replace = os.replace
        checked = Mock()

        def disrupt_replacement(source, target):
            draft = json.loads(Path(source).read_text())
            if draft["access_token"] == self.next_access:
                checked()
                raise OSError("replacement refused")
            replace(source, target)

        with patch.object(linear_grant.os, "replace", side_effect=disrupt_replacement):
            self.assert_unavailable(self.grant())
        checked.assert_called_once()
        self.assertEqual(
            self.read(),
            self.state
            | {
                "expires_at": self.now.isoformat(),
                "pending_at": self.now.isoformat(),
            },
        )
        self.assertEqual(list(self.directory.glob(".writer-*")), [])
        self.graphql.open.assert_not_called()

    def test_failed_app_corroboration_keeps_replacement_without_replaying_refresh(self):
        self.save(expires_at=self.now.isoformat())
        self.identity["viewer"]["id"] = self.creator
        self.assert_unavailable(self.grant())
        self.assertEqual(self.read()["refresh_token"], self.next_refresh)
        self.assertNotIn("pending_at", self.read())
        self.assert_unavailable(self.grant())
        self.connection.request.assert_called_once()

    def test_mismatched_actor_stays_quarantined_past_renewal_and_restart(self):
        self.save(expires_at=self.now.isoformat())
        with patch.dict(self.identity["viewer"], {"id": self.creator}):
            self.assert_unavailable(self.grant())
        self.assertTrue(self.read()["refused"])
        self.now += timedelta(days=1)
        self.assert_unavailable(self.grant())
        self.connection.request.assert_called_once()

    def test_pending_corroboration_precedes_rotation_after_a_restart(self):
        self.save(expires_at=self.now.isoformat())
        self.graphql.open.side_effect = OSError("unavailable")
        self.assert_unavailable(self.grant())
        self.assertTrue(self.read()["verify_pending"])
        self.graphql.open.side_effect = self.graphql_response
        self.assertEqual(self.grant()(), self.next_access)
        self.assertNotIn("verify_pending", self.read())
        self.connection.request.assert_called_once()

    def test_unverified_import_is_bound_before_renewal_and_survives_cold_start(self):
        identity = self.state.pop("verified_for")
        self.save(expires_at=(self.now + timedelta(seconds=20)).isoformat())

        def acknowledged():
            self.assertEqual(self.read()["verified_for"], identity)
            self.assertEqual(self.graphql_calls[0][1], f"Bearer {self.access}")
            return self.token_response

        self.connection.getresponse.side_effect = acknowledged
        self.assertEqual(self.grant()(), self.next_access)
        self.assertEqual(self.read()["verified_for"], identity)
        self.assertEqual(self.grant()(), self.next_access)
        self.connection.request.assert_called_once()
        self.assertEqual(self.graphql_calls[-1][1], f"Bearer {self.next_access}")

    def test_cold_near_expiry_wrong_actor_never_submits_a_refresh(self):
        for prior in (True, False):
            with self.subTest(prior=prior):
                if not prior:
                    self.state.pop("verified_for")
                self.save(expires_at=(self.now + timedelta(seconds=5)).isoformat())
                with patch.dict(self.identity["viewer"], {"id": self.creator}):
                    self.assert_unavailable(self.grant())
                self.assertTrue(self.read()["refused"])
                self.assertEqual(self.read()["refresh_token"], self.refresh)
                self.https.assert_not_called()

    def test_different_prior_writer_or_expired_unverified_import_never_renews(self):
        self.save(verified_for=self.state["verified_for"] | {"viewer_id": self.creator})
        self.assert_unavailable(self.grant())
        self.state.pop("verified_for")
        self.save(expires_at=self.now.isoformat())
        self.assert_unavailable(self.grant())
        self.https.assert_not_called()
        self.graphql.open.assert_not_called()

    def test_expired_uncorroborated_pair_never_renews(self):
        self.state.pop("verified_for")
        self.save(verify_pending=True, expires_at=self.now.isoformat())
        self.assert_unavailable(self.grant())
        self.https.assert_not_called()
        self.graphql.open.assert_not_called()

    def test_truncated_success_is_recovered_with_same_refresh_input(self):
        self.save(expires_at=self.now.isoformat())
        self.token_response.read.return_value = b'{"access_token":"'
        self.assert_unavailable(self.grant())
        self.assertEqual(self.read()["pending_at"], self.now.isoformat())
        self.assertNotIn("refused", self.read())
        self.now += timedelta(seconds=37)
        self.set_token_reply()
        self.assertEqual(self.grant()(), self.next_access)
        first, second = self.connection.request.call_args_list
        self.assertEqual(first, second)

    def test_early_unauthorized_read_or_mutation_never_replays_inline(self):
        for write, graphql in ((False, False), (True, False), (False, True), (True, True)):
            with self.subTest(write=write, graphql=graphql):
                self.save()
                tracker = self.tracker()
                self.assertEqual(tracker.identity()["viewer_id"], self.viewer)
                self.connection.request.reset_mock()
                marker = Mock()
                self.graphql.open.reset_mock()
                if graphql:
                    self.graphql.open.side_effect = [
                        GraphQLResponse(None, errors=[{"extensions": {"type": "authentication error"}}])
                    ]
                else:
                    self.graphql.open.side_effect = HTTPError(GRAPHQL_URL, 401, self.access, {}, io.BytesIO())
                with self.assertRaises(LinearUncertain if write else LinearUnauthorized):
                    tracker._request("synthetic", {}, write=write, before_transport=marker if write else None)
                self.assertEqual(marker.call_count, int(write))
                self.graphql.open.assert_called_once()
                self.connection.request.assert_not_called()
                self.graphql.open.side_effect = self.graphql_response
                self.assertEqual(tracker.identity()["viewer_id"], self.viewer)
                self.connection.request.assert_called_once()
                self.assertEqual(self.graphql_calls[-1][1], f"Bearer {self.next_access}")
                tracker.grant.rejected(self.access)
                self.assertEqual(tracker.grant(), self.next_access)
                tracker.grant.rejected(self.next_access)
                self.assert_unavailable(tracker.grant)
                self.connection.request.assert_called_once()

    def test_partial_or_permission_errors_do_not_rotate_the_writer(self):
        auth = {"extensions": {"type": "authentication error"}}
        denied = {"extensions": {"type": "forbidden"}}
        for data, errors in ((None, [denied]), (None, [denied, auth]), ({"some": "result"}, [auth])):
            with self.subTest(data=data, errors=errors):
                self.save()
                tracker = self.tracker()
                self.assertEqual(tracker.identity()["viewer_id"], self.viewer)
                self.graphql.open.side_effect = [GraphQLResponse(data, errors=errors)]
                with self.assertRaises(LinearError):
                    tracker.identity()
                self.graphql.open.side_effect = self.graphql_response
                self.assertEqual(tracker.identity()["viewer_id"], self.viewer)
                self.connection.request.assert_not_called()

    def test_directory_lock_serializes_renewal_across_grant_instances(self):
        self.save(expires_at=self.now.isoformat())
        renewing, release = Event(), Event()
        first, second = self.grant(), self.grant()

        def blocked_response():
            renewing.set()
            if not release.wait(5):
                raise AssertionError("test did not release refresh")
            return self.token_response

        self.connection.getresponse.side_effect = blocked_response
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(first)
            try:
                self.assertTrue(renewing.wait(5))
                self.assert_unavailable(second)
                self.connection.request.assert_called_once()
            finally:
                release.set()
            self.assertEqual(future.result(timeout=5), self.next_access)
        self.assertEqual(second(), self.next_access)
        self.connection.request.assert_called_once()

    def test_invalid_or_secret_bearing_refresh_failure_is_redacted(self):
        self.save(expires_at=self.now.isoformat())
        self.token_response.status = 400
        self.token_response.read.return_value = json.dumps({"error": self.refresh}).encode()
        self.assert_unavailable(self.grant())
        self.token_response.read.assert_not_called()
        self.assertEqual(self.read()["refresh_token"], self.refresh)
        self.token_response.status = 200
        self.set_token_reply(scope="read write issues:create comments:create")
        self.assert_unavailable(self.grant())
        self.assertEqual(self.read()["refresh_token"], self.refresh)
        self.graphql.open.assert_not_called()

    def test_confidential_client_is_explicit_and_never_downgrades(self):
        self.descriptor["schema"] = "uif-linear-confidential-pkce-v1"
        self.save(expires_at=self.now.isoformat())
        grant = self.grant()
        self.assert_unavailable(grant)
        self.assertNotIn("pending_at", self.read())
        protected = self.directory / "client-secret"
        value = dummy()
        protected.write_text(value)
        protected.chmod(0o644)
        self.assert_unavailable(grant)
        self.https.assert_not_called()
        protected.chmod(0o600)
        self.assertEqual(grant(), self.next_access)
        fields = parse_qs(self.connection.request.call_args.kwargs["body"].decode())
        self.assertEqual(fields["client_secret"], [value])
        self.assertNotIn(value, self.path.read_text())
        self.assertNotIn(value, repr(self.graphql_calls))

    def test_refused_refresh_is_not_retried_as_a_lost_reply(self):
        for status in (301, 400, 401, 403):
            with self.subTest(status=status):
                self.save(expires_at=self.now.isoformat())
                self.connection.request.reset_mock()
                self.token_response.status = status
                self.assert_unavailable(self.grant())
                self.assertTrue(self.read()["refused"])
                self.assert_unavailable(self.grant())
                self.connection.request.assert_called_once()

    def test_transient_failure_keeps_the_original_expiry_bound(self):
        self.save(expires_at=self.now.isoformat())
        original = self.now
        self.token_response.status = 503
        self.assert_unavailable(self.grant())
        self.now += timedelta(minutes=2)
        self.token_response.status = 429
        self.assert_unavailable(self.grant())
        self.now += timedelta(minutes=8)
        self.token_response.status = 200
        self.assertEqual(self.grant()(), self.next_access)
        self.assertEqual(datetime.fromisoformat(self.read()["expires_at"]), original + timedelta(days=1))

    def test_invalid_refresh_or_duplicate_field_requires_reconciliation(self):
        for case in ("same_pair", "drift", "duplicate", "ambiguous"):
            with self.subTest(case=case):
                self.save(expires_at=self.now.isoformat())
                self.connection.request.reset_mock()
                if case == "same_pair":
                    self.set_token_reply(refresh_token=self.refresh)
                elif case == "drift":
                    self.set_token_reply(scope=SCOPES + ["admin"])
                elif case == "ambiguous":
                    self.set_token_reply(error="invalid_grant")
                else:
                    self.set_token_reply()
                    raw = self.token_response.read.return_value
                    self.token_response.read.return_value = b'{"expires_in":300,' + raw[1:]
                self.assert_unavailable(self.grant())
                self.assertTrue(self.read()["refused"])
                self.assert_unavailable(self.grant())
                self.connection.request.assert_called_once()

    def test_stop_arriving_during_refresh_prevents_marker_and_mutation(self):
        self.save(expires_at=self.now.isoformat())
        tracker = self.tracker()
        tracker.stopping = Event()
        marker = Mock()

        def stop_during_refresh():
            tracker.stopping.set()
            return self.token_response

        self.connection.getresponse.side_effect = stop_during_refresh
        with self.assertRaisesRegex(LinearError, "stopping before tracker submission"):
            tracker._request("mutation NeverSent { __typename }", {}, write=True, before_transport=marker)
        marker.assert_not_called()
        self.assertTrue(all(query.startswith("query Writer") for query, _ in self.graphql_calls))
        self.assertEqual(self.read()["refresh_token"], self.next_refresh)

    def test_stop_before_preparation_or_during_marker_never_sends_mutation(self):
        tracker = self.tracker()
        tracker.stopping = Event()
        tracker.stopping.set()
        marker = Mock(side_effect=tracker.stopping.set)
        with self.assertRaisesRegex(LinearError, "stopping before tracker preparation"):
            tracker._request("mutation NeverSent { __typename }", {}, write=True, before_transport=marker)
        self.graphql.open.assert_not_called()
        marker.assert_not_called()

        tracker.stopping.clear()
        with self.assertRaises(LinearNotSubmitted):
            tracker._request("mutation NeverSent { __typename }", {}, write=True, before_transport=marker)
        marker.assert_called_once_with()
        self.assertEqual(len(self.graphql_calls), 1)
        self.assertTrue(self.graphql_calls[0][0].startswith("query Writer"))
        self.https.assert_not_called()


if __name__ == "__main__":
    unittest.main()
