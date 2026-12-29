import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import test_ops_remote as remote
from uif.ops_admin import DEFINITIONS
from uif.ops_controls import Controls
from uif.ops_requests import Inbox, Requests, STATUS, TOOLS


def fixture(root):
    return SimpleNamespace(
        controls=Controls(Path(root) / "receipts"),
        project=dict(repository="maldous/uif", id=str(uuid4()), enrolled=True),
        revision="a" * 40,
    )


def example(schema):
    digest = "b" * 64
    samples = {
        "request_id": str(uuid4()),
        "project": "UIF",
        "segment": f"1-10-{digest}.jsonl.gz",
        "archive_sha256": digest,
        "snapshot_sha256": digest,
        "artifact_sha256": digest,
        "release_revision": "a" * 40,
        "operation": str(uuid4()),
    }
    return {
        key: samples.get(key, field.get("minimum", field.get("enum", ["sample"])[0]))
        for key, field in schema["properties"].items()
        if key in schema["required"]
    }


class RequestTests(unittest.TestCase):
    def test_manual_custody(self):
        with tempfile.TemporaryDirectory() as root:
            core = fixture(root)
            name = "request_restart_uif"
            r = Requests(core, remote.CONFIG, [name])
            args = {"request_id": str(uuid4())}
            reply = r.call(name, args)
            self.assertEqual(reply, r.call(name, args))
            ref = reply["reference"]
            with self.assertRaises(ValueError):
                r.call(name, {"request_id": str(uuid4())})
            with self.assertRaises(ValueError):
                r.call(name, args | {"qualification_only": True})
            with self.assertRaises(ValueError):
                Requests(
                    core, remote.CONFIG | {"email": "other@example.invalid"}, [name]
                ).call(STATUS, dict(reference=ref))
            owner = Inbox(Controls(Path(root) / "receipts"))
            self.assertEqual(len(owner.inspect()), 1)
            role = owner.inspect(ref)["owner"]
            with self.assertRaises(ValueError):
                owner.report(ref, "requested", "reviewing", "other", "one")
            for i, (old, new) in enumerate(
                [
                    ("requested", "reviewing"),
                    ("reviewing", "submitted"),
                    ("submitted", "uncertain"),
                    ("uncertain", "verified"),
                ]
            ):
                owner.report(ref, old, new, role, f"receipt-{i}")
                with self.assertRaises(ValueError):
                    owner.report(ref, old, new, role, f"other-{i}")
                status = r.call(STATUS, dict(reference=ref))
                self.assertEqual(status["state"], new)
                self.assertNotIn("receipt", str(status))
            self.assertFalse(owner.inspect())
            self.assertEqual(len(owner.inspect(ref)["reports"]), 4)
            self.assertFalse(core.controls.audit()["items"])

    def test_misconfiguration(self):
        with tempfile.TemporaryDirectory() as root:
            core = fixture(root)
            for names in [
                [],
                ["restart_uif"],
                ["request_confirm_action"],
                ["request_restart_uif"] * 2,
            ]:
                with self.assertRaises(ValueError):
                    Requests(core, remote.CONFIG, names)
            core.project["repository"] = "other/repo"
            with self.assertRaises(ValueError):
                Requests(core, remote.CONFIG, list(TOOLS))


@unittest.skipUnless(remote.HAS_REMOTE, "optional transport")
class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_pilot_expand_reverse_and_reopen(self):
        from uif.ops_remote import _OPERATOR
        from uif.ops_mcp import _READS

        case = remote.RemoteTests()
        case.setUpClass()
        case.setUp()
        with tempfile.TemporaryDirectory() as root:
            case.core.__dict__.update(vars(fixture(root)))
            headers = [(remote.HEADER, case.assertion())]
            self.assertEqual(set(_OPERATOR) | remote.TOOLS, _READS | {"ask"})
            self.assertEqual(set(TOOLS), {"request_" + n for n in DEFINITIONS})
            pilot = "request_verify_archive_retention"
            refs = {}
            for names in [[pilot], list(TOOLS), [], list(TOOLS)]:
                config = remote.CONFIG.copy()
                expected = remote.TOOLS.copy()
                if names:
                    config["request_tools"] = names
                    expected.update([STATUS, *names])
                if len(names) > 1:
                    config["operator_tools"] = sorted(_OPERATOR)
                    expected.update(_OPERATOR)
                async with case.client(config=config) as client:
                    discovery = await case.post(client, headers)
                    descriptors = {
                        d["name"]: d for d in discovery.json()["result"]["tools"]
                    }
                    self.assertEqual(set(descriptors), expected)

                    async def call(name, args):
                        result = await case.post(
                            client,
                            headers,
                            method="tools/call",
                            name=name,
                            arguments=args,
                        )
                        return result.json()["result"]

                    if not names:
                        self.assertTrue((await call(pilot, {}))["isError"])
                        self.assertTrue(
                            (await call(STATUS, dict(reference=refs[pilot])))["isError"]
                        )
                        continue
                    if len(names) > 1 and len(refs) == len(TOOLS):
                        for name, ref in refs.items():
                            status = (await call(STATUS, dict(reference=ref)))[
                                "structuredContent"
                            ]
                            self.assertEqual(
                                status["capability"], TOOLS[name].capability.value
                            )
                            self.assertEqual(status["state"], "qualification")
                        continue
                    for name in names:
                        desc = descriptors[name]
                        self.assertFalse(desc["annotations"]["readOnlyHint"])
                        args = example(desc["inputSchema"]) | {
                            "qualification_only": True
                        }
                        receipt = (await call(name, args))["structuredContent"]
                        self.assertEqual(receipt["state"], "qualification")
                        self.assertFalse(receipt["execution_authority"])
                        refs[name] = receipt["reference"]
                        self.assertEqual(
                            (await call(name, args))["structuredContent"], receipt
                        )
                        self.assertTrue(
                            (await call(name, args | {"confirm": True}))["isError"]
                        )
                        if "project" in args:
                            self.assertTrue(
                                (
                                    await call(
                                        name,
                                        args
                                        | {
                                            "project": "other",
                                            "request_id": str(uuid4()),
                                        },
                                    )
                                )["isError"]
                            )
            self.assertEqual(len(set(refs.values())), 29)
            self.assertFalse(case.core.calls)
            self.assertFalse(Inbox(case.core.controls).inspect())
            self.assertFalse(case.core.controls.audit()["items"])


class PublicSourceTests(unittest.TestCase):
    def test_public_reads_use_no_credentials(self):
        from uif.ops_github import GitHubSource
        from time import monotonic
        from unittest.mock import patch

        with self.assertRaises(ValueError):
            GitHubSource("other/other", lambda: None, public_uif=True)
        with self.assertRaises(ValueError):
            GitHubSource(
                "maldous/uif", lambda: None, public_uif=True, token=lambda: "sample"
            )
        source = GitHubSource("maldous/uif", lambda: None, public_uif=True)
        with patch("uif.ops_github.HTTPSConnection") as conn:
            response = conn.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"{}"
            self.assertEqual(source._get("/repos/maldous/uif", monotonic() + 4), {})
            self.assertNotIn(
                "Authorization", conn.return_value.request.call_args.kwargs["headers"]
            )
