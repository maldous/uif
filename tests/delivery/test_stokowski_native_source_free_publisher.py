from dataclasses import replace
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock

from uif.native_model_adapter import Unavailable
from uif.stokowski_native_provider_runner import ModelCall, NativeStage
from uif.stokowski_native_source_free_publisher import register_native_source_free_publication

try:
    from stokowski import publication, report
except ImportError:
    publication = report = None


@skipUnless(publication is not None and os.getuid() == 1000, "pinned Foo Core and UID 1000 required")
class NativeSourceFreePublisherTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.git("init", "--quiet")
        self.git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.org",
                 "commit", "--allow-empty", "--quiet", "-m", "Fixture baseline")
        self.git("update-ref", "refs/remotes/origin/develop", "HEAD")
        self.issue = SimpleNamespace(id="fixture-id", identifier="UIF-fixture",
                                     title="Source-free test", description="Synthetic test scope")
        self.stage = NativeStage(self.issue.id, self.issue.identifier, "publish", "publish",
                                 3, 0, publication.scope(self.issue), "plan", self.workspace)
        self.binding = publication.source_free_checkpoint(self.workspace, self.issue, 3, [])
        self.review = {"summary": "Verified the synthetic documentary scope", "verdict": "approve",
                       "routing": {**self.binding, "scope": "full-original-issue",
                                   "unresolved_findings": [], "remaining_human_decision": False,
                                   "scope_complete": True}}
        self.assertTrue(publication.retain_acceptance(self.workspace, self.issue, 3, self.review))
        accepted = publication.accepted(self.workspace, self.issue, 3, {"role": "publish"})
        self.intent = publication.publication_intent(accepted)
        self.record = {**accepted, "publication_intent": self.intent}
        publication.save(self.workspace, publication.RECORD, self.record)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.workspace, check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=4)

    def register(self):
        return register_native_source_free_publication(
            self.stage, runner="native", model="source-free", publication=publication,
        )

    def call(self, sender):
        return ModelCall(sender.turn, self.stage, "Synthetic native prompt", None, None, AsyncMock())

    async def test_returns_exact_review_through_real_core_report_contract(self):
        sender = self.register()
        call = self.call(sender)
        before = (self.workspace / publication.RECORD).read_bytes()
        result = await sender(call)
        self.assertEqual(result.turn.invocation, self.intent["operation"])
        loaded = report.load(self.workspace, result.text)
        self.assertEqual(loaded, self.review)
        self.assertTrue(publication.full_accept(loaded, self.binding))
        self.assertEqual((self.workspace / publication.RECORD).read_bytes(), before)
        call.assert_current.assert_awaited_once()

    async def test_rejects_wrong_turn_and_changed_accepted_report(self):
        sender = self.register()
        call = self.call(sender)
        with self.assertRaises(Unavailable):
            await sender(replace(call, turn=replace(sender.turn, invocation="1" * 32)))
        changed = {**self.record, "accepted_review": {**self.review, "summary": "Different review"}}
        publication.save(self.workspace, publication.RECORD, changed)
        with self.assertRaisesRegex(Unavailable, "changed after registration"):
            await sender(call)

    async def test_rejects_dirty_workspace_and_symlinked_review_binding(self):
        sender = self.register()
        dirty = self.workspace / "unreviewed.txt"
        dirty.write_text("Unreviewed source")
        with self.assertRaises(Unavailable):
            await sender(self.call(sender))
        dirty.unlink()
        binding = self.workspace / publication.BINDING
        renamed = binding.rename(binding.with_suffix(".retained"))
        binding.symlink_to(renamed.name)
        with self.assertRaises(Unavailable):
            await sender(self.call(sender))

    async def test_rejects_report_file_that_would_override_exact_accepted_bytes(self):
        sender = self.register()
        location = self.workspace / report.REPORT_PATH
        alternate = {**self.review, "summary": "Different full-accept report"}
        publication.save(self.workspace, report.REPORT_PATH, alternate)
        self.assertEqual(report.load(self.workspace), alternate)
        self.assertTrue(publication.full_accept(alternate, self.binding))
        with self.assertRaises(Unavailable):
            await sender(self.call(sender))
        with self.assertRaises(ValueError):
            self.register()
        location.unlink()
        location.symlink_to("missing-report.json")
        with self.assertRaises(Unavailable):
            await sender(self.call(sender))
