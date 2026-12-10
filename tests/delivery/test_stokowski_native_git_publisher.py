import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from uif.native_model_adapter import TurnKey, Unavailable, UnconfirmedTurn
from uif.stokowski_native_git_publisher import (
    GitPublicationBinding,
    NativeGitPublisherSender,
    ProtectedGitPublicationReceipt,
    register_native_git_publication,
)
from uif.stokowski_native_provider_runner import ModelCall, NativeStage


class FakePublication:
    RECORD = Path(".stokowski/publication.json")

    def __init__(self, record):
        self.record = record
        self.observations = ["absent", "merged"]
        self.canonical_value = None
        self.clean = True

    def read(self, _workspace, _relative):
        return json.loads(json.dumps(self.record))

    def full_accept(self, report, binding):
        return report == {"verdict": "approve", "routing": binding}

    def clean_head(self, _workspace, _binding):
        return self.clean

    def observe(self, _workspace, _record):
        value = self.observations.pop(0)
        if isinstance(value, Exception):
            raise value
        return value

    def canonical(self, _workspace, _record):
        if isinstance(self.canonical_value, Exception):
            raise self.canonical_value
        return json.loads(json.dumps(self.canonical_value))


class NativeGitPublisherTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.workspace = Path(self.temporary.name).resolve()
        self.binding = {
            "issue": "UIF-1",
            "issue_id": "issue-id",
            "state": "independent-review",
            "run": 3,
            "scope_sha256": "a" * 64,
            "candidate": "b" * 40,
            "branch": "stokowski/uif-1-run-3",
            "repo": "maldous/uif",
            "base": "develop",
            "kind": "git",
            "invocation": "c" * 32,
            "integration_baseline": "d" * 40,
            "human_context_sha256": "e" * 64,
        }
        self.operation = "f" * 32
        self.record = {
            "binding": self.binding,
            "accepted_review": {"verdict": "approve", "routing": self.binding},
            "publication_intent": {"binding": self.binding, "operation": self.operation},
        }
        self.publication = FakePublication(self.record)
        self.canonical = {
            "binding": self.binding,
            "pr": {"url": "https://github.com/maldous/uif/pull/123"},
            "integration_status": "ahead",
        }
        self.publication.canonical_value = self.canonical
        self.stage = NativeStage(
            "issue-id", "UIF-1", "publish", "publish", 3, 0, "a" * 64,
            "plan", self.workspace,
        )
        self.registered = register_native_git_publication(
            self.stage, runner="github", model="protected-native-git",
            publication=self.publication,
        )
        self.turn = TurnKey(
            "issue-id", "publish", 3, 0, self.operation,
            "github", "protected-native-git",
        )
        self.call = ModelCall(self.turn, self.stage, "Pinned shared publisher prompt", None, None)
        self.assert_current = AsyncMock()
        object.__setattr__(self.call, "assert_current", self.assert_current)

    def receipt(self, *, operation=None, pr_url=None):
        return ProtectedGitPublicationReceipt(
            GitPublicationBinding(**self.binding), operation or self.operation,
            self.binding["candidate"],
            pr_url or self.canonical["pr"]["url"],
        )

    async def test_exact_absent_candidate_uses_one_driver_then_canonical_readback(self):
        async def publish(request):
            self.assertEqual(request.workspace, self.workspace)
            self.assertEqual(request.operation, self.operation)
            self.assertEqual(request.binding, GitPublicationBinding(**self.binding))
            self.assertEqual(request.observation, "absent")
            self.assertEqual(len(request.record_sha256), 64)
            await request.assert_current()
            return self.receipt()

        result = await NativeGitPublisherSender(
            self.registered, self.publication, publish
        )(self.call)

        self.assertEqual(result.turn, self.turn)
        self.assertEqual(result.session_id, "github-publication:" + self.operation)
        report = json.loads(result.text.split("```json\n", 1)[1].rsplit("\n```", 1)[0])
        self.assertEqual(report["verdict"], "complete")
        self.assertEqual(report["claims"][0]["evidence"], self.canonical["pr"]["url"])
        self.assertEqual(self.publication.observations, [])
        self.assert_current.assert_awaited_once()

    async def test_existing_exact_merge_is_reconciled_without_writer(self):
        self.publication.observations = ["merged"]
        publish = AsyncMock()

        result = await NativeGitPublisherSender(
            self.registered, self.publication, publish
        )(self.call)

        self.assertEqual(result.turn, self.turn)
        publish.assert_not_awaited()

    async def test_merge_before_lost_ack_recovers_same_original_without_second_write(self):
        async def publish(_request):
            # Destination accepted the original; the caller never received its
            # acknowledgement and must recover it through canonical readback.
            raise ConnectionError("lost acknowledgement after merge")

        writer = AsyncMock(side_effect=publish)
        first = NativeGitPublisherSender(self.registered, self.publication, writer)
        self.publication.observations = ["absent"]
        with self.assertRaises(UnconfirmedTurn):
            await first(self.call)
        self.publication.observations = ["merged"]
        recovered = register_native_git_publication(
            self.stage, runner=self.turn.runner, model=self.turn.model, publication=self.publication,
        )
        self.assertEqual(recovered, self.registered)
        result = await NativeGitPublisherSender(recovered, self.publication, writer)(self.call)
        self.assertEqual(result.turn.invocation, self.operation)
        writer.assert_awaited_once()

    async def test_registration_rejects_non_full_or_mismatched_records(self):
        invalid = []
        source_free = json.loads(json.dumps(self.record))
        source_free["binding"]["kind"] = "source-free"
        invalid.append(source_free)
        contribution = json.loads(json.dumps(self.record))
        contribution["acceptance_kind"] = "finite-source-contribution"
        invalid.append(contribution)
        no_intent = json.loads(json.dumps(self.record))
        del no_intent["publication_intent"]
        invalid.append(no_intent)
        wrong_issue = json.loads(json.dumps(self.record))
        wrong_issue["binding"]["issue_id"] = "another"
        wrong_issue["publication_intent"]["binding"]["issue_id"] = "another"
        wrong_issue["accepted_review"]["routing"]["issue_id"] = "another"
        invalid.append(wrong_issue)

        for record in invalid:
            with self.subTest(keys=record.keys(), kind=record.get("binding", {}).get("kind")):
                with self.assertRaises(ValueError):
                    register_native_git_publication(
                        self.stage, runner="github", model="protected-native-git",
                        publication=FakePublication(record),
                    )

    async def test_changed_registration_and_wrong_turn_refuse_before_writer(self):
        publish = AsyncMock()
        self.publication.record["publication_intent"]["operation"] = "0" * 32
        with self.assertRaisesRegex(Unavailable, "changed before dispatch"):
            await NativeGitPublisherSender(
                self.registered, self.publication, publish
            )(self.call)
        publish.assert_not_awaited()

        self.publication.record = json.loads(json.dumps(self.record))
        wrong = ModelCall(
            TurnKey("issue-id", "publish", 3, 0, "0" * 32,
                    "github", "protected-native-git"),
            self.stage, self.call.prompt, None, None,
        )
        with self.assertRaisesRegex(Unavailable, "registered native Git publication"):
            await NativeGitPublisherSender(
                self.registered, self.publication, publish
            )(wrong)
        publish.assert_not_awaited()

    async def test_changed_candidate_head_refuses_before_writer(self):
        self.publication.clean = False
        publish = AsyncMock()
        with self.assertRaisesRegex(Unavailable, "changed before dispatch"):
            await NativeGitPublisherSender(
                self.registered, self.publication, publish
            )(self.call)
        publish.assert_not_awaited()

    async def test_missing_fresh_custody_assertion_refuses_before_writer(self):
        call = ModelCall(self.turn, self.stage, self.call.prompt, None, None)
        publish = AsyncMock()
        with self.assertRaisesRegex(Unavailable, "registered native Git publication"):
            await NativeGitPublisherSender(
                self.registered, self.publication, publish
            )(call)
        publish.assert_not_awaited()

    async def test_fresh_assertion_rechecks_bound_record_and_operation(self):
        async def publish(request):
            self.publication.record["publication_intent"]["operation"] = "0" * 32
            await request.assert_current()

        with self.assertRaisesRegex(UnconfirmedTurn, "outcome is unknown"):
            await NativeGitPublisherSender(
                self.registered, self.publication, publish
            )(self.call)
        self.assert_current.assert_awaited_once()

    async def test_unavailable_observation_or_proved_pre_send_refusal_is_not_a_write(self):
        self.publication.observations = [RuntimeError("read unavailable")]
        publish = AsyncMock()
        with self.assertRaisesRegex(Unavailable, "cannot be observed"):
            await NativeGitPublisherSender(
                self.registered, self.publication, publish
            )(self.call)
        publish.assert_not_awaited()

        self.publication.observations = ["open"]
        publish.side_effect = Unavailable("driver refused before send")
        with self.assertRaisesRegex(Unavailable, "before send"):
            await NativeGitPublisherSender(
                self.registered, self.publication, publish
            )(self.call)
        publish.assert_awaited_once()

    async def test_every_post_driver_ambiguity_preserves_the_original_operation(self):
        cases = []
        cases.append((RuntimeError("lost response"), ["absent"], self.canonical))
        cases.append((self.receipt(operation="0" * 32), ["absent"], self.canonical))
        cases.append((self.receipt(), ["absent", "open"], self.canonical))
        cases.append((self.receipt(), ["absent", "merged"], RuntimeError("gh unavailable")))
        cases.append((self.receipt(pr_url="https://github.com/maldous/uif/pull/999"),
                      ["absent", "merged"], self.canonical))

        for driver_result, observations, canonical in cases:
            with self.subTest(driver_result=driver_result, observations=observations):
                self.publication.observations = list(observations)
                self.publication.canonical_value = canonical
                publish = AsyncMock()
                if isinstance(driver_result, Exception):
                    publish.side_effect = driver_result
                else:
                    publish.return_value = driver_result
                with self.assertRaises(UnconfirmedTurn):
                    await NativeGitPublisherSender(
                        self.registered, self.publication, publish
                    )(self.call)
                publish.assert_awaited_once()
