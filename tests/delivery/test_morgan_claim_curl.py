from dataclasses import asdict, replace
import json
import multiprocessing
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

    def test_managed_replacement_loads_only_the_fixed_original_then_observes(self):
        dispatch = "a" * 64
        self.claim = replace(self.claim, request_id="morgan-claim:" + dispatch)
        self.receipt = replace(self.receipt, request_id=self.claim.request_id,
                               request_sha256=transition_request_sha256(self.claim))
        body = asdict(self.claim)
        authority = body.pop("authority")
        body["attempt_id"] = self.attempt
        record = {"dispatch_id": dispatch, "installation_sha256": "b" * 64,
                  "authority": authority, "claim": body}

        def transport(argv, *, input, **kwargs):
            path = argv[-1].removeprefix("https://" + managed._AUTHORITY)
            self.calls.append(path)
            sent = json.loads(json.loads(input.decode().splitlines()[-1].partition(" = ")[2]))
            if path == "/v1/morgan/dispatch/read":
                self.assertEqual(sent, {"dispatch_id": dispatch})
                reply = record
            else:
                self.assertEqual(path, "/v1/claim/observe")
                self.assertEqual(sent, body)
                reply = asdict(self.receipt)
            return SimpleNamespace(stdout=wire(reply) + managed._METADATA
                                   + b"200\napplication/json\n0")

        self.curl.side_effect = transport
        self.assertEqual(managed.launch_managed_claim(dispatch), self.receipt)
        self.assertEqual(self.calls, ["/v1/morgan/dispatch/read", "/v1/claim/observe"])
        self.calls.clear()
        record["dispatch_id"] = "c" * 64
        with self.assertRaisesRegex(Hold, "morgan_dispatch_unverified"):
            managed.launch_managed_claim(dispatch, first=True)
        self.assertEqual(self.calls, ["/v1/morgan/dispatch/read"])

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

    def test_separate_processes_share_one_original_and_restart_observes_only(self):
        context = multiprocessing.get_context("fork")
        start = context.Event()
        ready = context.Event()
        ledger = self.directory / "authority-calls"

        def authority(argv, *, input, **kwargs):
            path = argv[-1].removeprefix("https://" + managed._AUTHORITY)
            body = json.loads(input.decode("ascii").splitlines()[-1].partition(" = ")[2])
            call = wire({"path": path, "body": body, "pid": os.getpid()}) + b"\n"
            fd = os.open(ledger, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                os.write(fd, call)
            finally:
                os.close(fd)
            with _handoff_directory(self.directory) as fd:
                if path == "/v1/claim":
                    _publish_private_original(fd, "authority-original", body.encode("ascii"),
                                              prefix=".authority-")
                    raise managed.subprocess.TimeoutExpired(["curl"], 4)
                if not ready.is_set():
                    raise managed.subprocess.TimeoutExpired(["curl"], 4)
                self.assertEqual(
                    _retained_handoff_bytes(fd, "authority-original", 16384), body.encode("ascii"))
            return SimpleNamespace(stdout=wire(asdict(self.receipt)) + managed._METADATA
                                   + b"200\napplication/json\n0")

        def launch(result):
            try:
                if not start.wait(5):
                    raise TimeoutError()
                with patch.object(managed.subprocess, "run", side_effect=authority):
                    receipt = managed.reconcile_managed_claim(
                        self.claim, self.attempt, reserve_original=self.journal_handle())
                result.send(("receipt", asdict(receipt)))
            except Hold as exc:
                result.send(("hold", str(exc)))
            finally:
                result.close()

        def spawned():
            reader, writer = context.Pipe(duplex=False)
            child = context.Process(target=launch, args=(writer,))
            child.start()
            writer.close()
            self.addCleanup(reader.close)

            def cleanup():
                if child.is_alive():
                    child.terminate()
                child.join(timeout=5)
                child.close()

            self.addCleanup(cleanup)
            return child, reader

        def outcome(worker):
            child, reader = worker
            self.assertTrue(reader.poll(8), "child produced no result")
            response = reader.recv()
            child.join(timeout=5)
            self.assertEqual(child.exitcode, 0)
            return response

        workers = [spawned(), spawned()]
        start.set()
        for worker in workers:
            self.assertEqual(outcome(worker), ("hold", "morgan_claim_outcome_unknown"))

        ready.set()
        self.assertEqual(outcome(spawned()), ("receipt", asdict(self.receipt)))
        calls = [json.loads(line) for line in ledger.read_bytes().splitlines()]
        self.assertEqual(len({call["pid"] for call in calls}), 3)
        self.assertEqual(sum(call["path"] == "/v1/claim" for call in calls), 1)
        self.assertEqual([call["path"] for call in calls[-1:]], ["/v1/claim/observe"])
        admitted = dict(asdict(self.claim), attempt_id=self.attempt)
        self.assertEqual((self.directory / self.claim.request_id).read_bytes(), wire(admitted))
        del admitted["authority"]
        self.assertTrue(all(call["body"].encode("ascii") == wire(admitted) for call in calls))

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
