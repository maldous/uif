from dataclasses import asdict, replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_shared_issue_coordinator import CLOUD, PINS, SCOPE, SOURCE
from uif.effect_authority import (
    ClaimFence, ClaimRequest, Lease, LeaseReceipt, transition_request_sha256,
)
from uif.handoff_store import Hold, wire
from uif import morgan_claim_curl as managed
from uif.stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)


class MorganManagedClaimTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.claim = ClaimRequest(CLOUD, SCOPE, SOURCE, "fixture-original", 2, PINS[2])
        self.attempt = "fixture-attempt"
        fence = ClaimFence(SCOPE, SOURCE, CLOUD.session_id, 2, 1, "fixture-lease",
                           CLOUD.authority_id, CLOUD.deployment_sha256, CLOUD.policy_sha256)
        self.receipt = LeaseReceipt(self.claim.kind, self.claim.request_id,
                                    transition_request_sha256(self.claim), Lease(fence, 1000))
        self.placeholders = ('synthetic-"id"', r"synthetic-\secret")
        self.env = self.enterContext(patch.dict(os.environ, dict(zip(managed._KEYS, self.placeholders)),
                                               clear=True))
        self.enterContext(patch.object(managed.request, "getproxies",
                                      return_value={"https": "http://proxy.invalid:8080"}))
        self.bypass = self.enterContext(patch.object(managed.request, "proxy_bypass", return_value=False))
        self.curl = self.enterContext(patch.object(managed.subprocess, "run", side_effect=self.exchange))
        self.calls = []
        self.original = None
        self.available = False

    def journal_handle(self):
        directory = self.directory

        def reserve(request_id, original):
            with _handoff_directory(directory) as fd:
                try:
                    _publish_private_original(fd, request_id, original, prefix=".fixture-")
                    return True
                except FileExistsError:
                    if original != _retained_handoff_bytes(fd, request_id, 16384):
                        raise Hold("fixture_original_changed") from None
                    return False

        return reserve

    def exchange(self, argv, *, input, env, timeout, check, stdout, stderr):
        path = argv[-1].removeprefix("https://" + managed._AUTHORITY)
        id_header, secret_header, body = [
            json.loads(line.partition(" = ")[2]) for line in input.decode("ascii").splitlines()
        ]
        self.assertEqual(id_header, "CF-Access-Client-Id: " + self.placeholders[0])
        self.assertEqual(secret_header, "CF-Access-Client-Secret: " + self.placeholders[1])
        for key, value in zip(managed._KEYS, self.placeholders):
            self.assertNotIn(key, env)
            self.assertFalse(any(value in arg for arg in argv))
        self.assertEqual(argv[:4], ["curl", "-q", "--config", "-"])
        self.assertEqual(argv[argv.index("--proxy") + 1], "http://proxy.invalid:8080")
        self.assertEqual(argv[argv.index("--proto") + 1], "=https")
        self.assertEqual(argv[argv.index("--max-redirs") + 1], "0")
        for option in ("--location", "--insecure", "--proxy-insecure", "--trace", "--verbose"):
            self.assertNotIn(option, argv)
        self.assertEqual(timeout, managed._TIMEOUT + 1)
        self.assertTrue(check)
        self.assertEqual(stderr, managed.subprocess.DEVNULL)

        self.calls.append((path, body))
        if path == "/v1/claim":
            self.assertIsNone(self.original)
            admitted = dict(asdict(self.claim), attempt_id=self.attempt)
            self.assertEqual((self.directory / self.claim.request_id).read_bytes(), wire(admitted))
            del admitted["authority"]
            self.assertEqual(body.encode(), wire(admitted))
            self.original = body
        self.assertEqual(body, self.original)
        if not self.available:
            raise managed.subprocess.TimeoutExpired(["curl"], timeout)
        return SimpleNamespace(stdout=wire(asdict(self.receipt)) + managed._METADATA
                               + b"200\napplication/json; charset=utf-8\n0")

    def test_second_invocation_recovers_exact_original_from_reopened_journal(self):
        with self.assertRaisesRegex(Hold, "^morgan_claim_outcome_unknown$"):
            managed.reconcile_managed_claim(self.claim, self.attempt, reserve_original=self.journal_handle())
        self.available = True
        self.assertEqual(managed.reconcile_managed_claim(
            self.claim, self.attempt, reserve_original=self.journal_handle()), self.receipt)
        self.assertEqual([path for path, _ in self.calls],
                         ["/v1/claim", "/v1/claim/observe", "/v1/claim/observe"])
        self.assertEqual(len({body for _, body in self.calls}), 1)

        other = replace(self.receipt.lease.fence, owner_session="other-session")
        self.receipt = replace(self.receipt, lease=replace(self.receipt.lease, fence=other))
        with self.assertRaisesRegex(Hold, "^shared_claim_owner$"):
            managed.reconcile_managed_claim(self.claim, self.attempt, reserve_original=self.journal_handle())
        self.assertEqual(self.calls[-1][0], "/v1/claim/observe")

    def test_missing_binding_or_bypassed_proxy_does_not_reserve(self):
        del self.env[managed._KEYS[0]]
        with self.assertRaisesRegex(Hold, "^morgan_claim_bindings_unavailable$"):
            managed.reconcile_managed_claim(self.claim, self.attempt, reserve_original=self.journal_handle())
        self.env[managed._KEYS[0]] = self.placeholders[0]
        self.bypass.return_value = True
        with self.assertRaisesRegex(Hold, "^morgan_claim_managed_proxy_required$"):
            managed.reconcile_managed_claim(self.claim, self.attempt, reserve_original=self.journal_handle())
        self.assertEqual(list(self.directory.iterdir()), [])
        self.curl.assert_not_called()
