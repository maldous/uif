"""Detached Morgan launcher fixture. The curl subprocess is always synthetic."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_shared_issue_coordinator import CLOUD, PINS, SCOPE, SOURCE
from uif import morgan_claim_curl as managed
from uif.effect_authority import (
    AuthorityIdentity, ClaimFence, ClaimRequest, Lease, LeaseReceipt, Scope, SourcePin,
    transition_request_sha256,
)
from uif.handoff_store import Hold, decode, wire
from uif.quota_handoff import LinearKey, token
from uif.stokowski_cloudflare.native_composition import (
    _handoff_directory, _publish_private_original, _retained_handoff_bytes,
)

_LIMIT = 16384
_ORIGINAL = "fixture-morgan-replacement-original"
_ATTEMPT = "fixture-morgan-replacement-attempt"


def launch_fixture(journal, authority, message):
    """Run the real composition with isolated, owner-supplied fixture storage."""
    replacing = set(message) == {"request_id"}
    request_id = token(message["request_id"])
    if replacing:
        with _handoff_directory(journal) as fd:
            message = decode(_retained_handoff_bytes(fd, request_id, _LIMIT))
    scope = message["scope"]
    claim = ClaimRequest(
        AuthorityIdentity(**message["authority"]),
        Scope(scope["repository_id"], LinearKey.from_record(scope["key"])),
        SourcePin(**message["source"]), request_id, message["expected_coordinator_epoch"],
        message["reconstruction_sha256"],
    )
    attempt_id = message["attempt_id"]
    fence = ClaimFence(claim.scope, claim.source, claim.authority.session_id,
                       claim.expected_coordinator_epoch, 1, "fixture-replacement-lease",
                       claim.authority.authority_id, claim.authority.deployment_sha256,
                       claim.authority.policy_sha256)
    receipt = LeaseReceipt(claim.kind, claim.request_id, transition_request_sha256(claim),
                           Lease(fence, 1000))

    def reserve(original_id, raw):
        with _handoff_directory(journal) as fd:
            try:
                _publish_private_original(fd, original_id, raw, prefix=".fixture-journal-")
            except FileExistsError:
                if _retained_handoff_bytes(fd, original_id, _LIMIT) != raw:
                    raise Hold("fixture_original_changed") from None
                return False
        return True

    def exchange(argv, *, input, **kwargs):
        path = argv[-1].removeprefix("https://" + managed._AUTHORITY)
        body = json.loads(input.decode("ascii").splitlines()[-1].partition(" = ")[2]).encode("ascii")
        with _handoff_directory(authority) as fd:
            if path == "/v1/claim":
                if replacing:
                    raise AssertionError("replacement submitted a claim")
                _publish_private_original(fd, request_id, body, prefix=".fixture-authority-")
                _publish_private_original(fd, "receipt", wire(asdict(receipt)),
                                          prefix=".fixture-authority-")
                raise managed.subprocess.TimeoutExpired(["curl"], 4)
            if path != "/v1/claim/observe":
                raise AssertionError("unexpected fixture route")
            if _retained_handoff_bytes(fd, request_id, _LIMIT) != body:
                raise AssertionError("observation changed the original")
            if not replacing:
                raise managed.subprocess.TimeoutExpired(["curl"], 4)
            retained_receipt = _retained_handoff_bytes(fd, "receipt", _LIMIT)
        return SimpleNamespace(stdout=retained_receipt + managed._METADATA + b"200\napplication/json\n0")

    placeholders = dict(zip(managed._KEYS, ("fixture-id", "fixture-secret")))
    with (patch.dict(os.environ, placeholders, clear=True),
          patch.object(managed.request, "getproxies", return_value={"https": "http://proxy.invalid:8080"}),
          patch.object(managed.request, "proxy_bypass", return_value=False),
          patch.object(managed.subprocess, "run", side_effect=exchange)):
        return managed.reconcile_managed_claim(claim, attempt_id, reserve_original=reserve)


class MorganReplacementFixtureTests(unittest.TestCase):
    def test_new_process_recovers_from_independent_storage_after_workspace_loss(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        journal, authority = root / "journal", root / "authority"
        for path in (journal, authority):
            path.mkdir(mode=0o700)

        def launch(workspace, message):
            # Give the child only the two fixture bindings and its input. No
            # credentials, in-process mocks or first-workspace state are inherited.
            env = {"PYTHONPATH": os.pathsep.join(str(Path(p).resolve()) for p in sys.path if p)}
            result = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), str(journal), str(authority)],
                cwd=workspace, env=env, input=wire(message), stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, timeout=10, check=True,
            )
            return json.loads(result.stdout)

        admitted = dict(asdict(ClaimRequest(CLOUD, SCOPE, SOURCE, _ORIGINAL, 2, PINS[2])),
                        attempt_id=_ATTEMPT)
        with TemporaryDirectory(dir=root) as workspace:
            self.assertEqual(launch(workspace, admitted), {"hold": "morgan_claim_outcome_unknown"})
        self.assertFalse(Path(workspace).exists())
        self.assertEqual((journal / _ORIGINAL).read_bytes(), wire(admitted))

        with TemporaryDirectory(dir=root) as replacement:
            self.assertEqual(launch(replacement, {"request_id": _ORIGINAL}), {
                "owner": CLOUD.session_id, "epoch": 2, "generation": 1,
            })
        self.assertEqual({entry.name for entry in journal.iterdir()}, {_ORIGINAL})
        self.assertEqual({entry.name for entry in authority.iterdir()}, {_ORIGINAL, "receipt"})


if __name__ == "__main__":
    try:
        journal_path, authority_path = map(Path, sys.argv[1:])
        observed = launch_fixture(journal_path, authority_path, decode(sys.stdin.buffer.read(_LIMIT + 1)))
    except Hold as exc:
        print(json.dumps({"hold": str(exc)}))
    else:
        fence = observed.lease.fence
        print(json.dumps({"owner": fence.owner_session, "epoch": fence.coordinator_epoch,
                          "generation": fence.generation}))
