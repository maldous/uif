"""The terminal observer must never grant a new publication."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch, Mock


class SourceDoneAdmission(unittest.TestCase):
    def setUp(self):
        self.admit = runpy.run_path(str(Path(__file__).with_name("finish-document")))["source_done_admission"]
        g = self.admit.__globals__
        uid, key, branch = "147962b7-3ee9-4c02-82fe-01c9ece136ad", "UIF-9", "feature/uif-9-repair"
        self.op = ("linear-publication", uid, "run-abc", branch, "a"*40, "b"*40, "state", "Done")
        self.item = dict(Identifier=key, ID=uid, State="Done", TeamKey="UIF", TeamID=g["UIF_TEAM"],
                         ProjectID=g["UIF_PROJECT"], ProjectSlug=g["UIF_PROJECT_SLUG"],
                         Title="Original", BranchName=branch)
        self.stage = dict(issue_id=uid, run_id="run-abc", identifier=key, branch=branch, head="a"*40)
        self.run = dict(runID="run-abc", Identifier=key, Title="Original", Status="succeeded",
                        publicationPending=self.stage, branchName=branch)
        self.check = Mock()
        self.context = patch.dict(g, read=lambda _: {"Issues": {uid: self.item}},
                                  latest=lambda: {key: self.run}, pending=lambda _: False,
                                  public_selector=lambda _: None, native_uif_stage=self.check,
                                  native_uif_binding=lambda *_: {"route": {"key": "uif-included"}})
        self.context.start()
        self.addCleanup(self.context.stop)

    def test_done_is_not_a_watcher_wake(self):
        self.assertTrue(self.admit(self.op))
        self.check.assert_called_once()
        with self.assertRaises(SystemExit):
            self.admit.__globals__["source_watch_admission"](self.item, self.run)

    def test_hold_before_stage(self):
        for row, changes in (
            (self.item, dict(State="In Review", ProjectSlug="36ab0f59f007", TeamID="other",
                             Title="Changed", BranchName="other")),
            (self.run, dict(runID="run-def", Status="failed", Kind="review",
                            evidencePending={}, nativeClaimStage="successor")),
            (self.stage, dict(issue_id="other", head="c"*40, run_id="other", branch="other",
                              identifier="UIF-10"))):
            for field, value in changes.items():
                with self.subTest(field=field), patch.dict(row, {field: value}), self.assertRaises(SystemExit):
                    self.admit(self.op)
        with patch.dict(self.admit.__globals__, pending=lambda _: True), self.assertRaises(SystemExit):
            self.admit(self.op)
        self.check.assert_not_called()

    def test_ordinary_sibling_requires_exact_registered_selector(self):
        for owner, slug in (("anqr", "d89f5658aa84"), ("cloud", "8f2fed722b90")):
            self.item.update(ProjectSlug=slug, ProjectID="project")
            selected = "original-" + self.item["ID"]
            route = {"key": owner+"-included", "team_id": self.item["TeamID"]}
            verify = Mock()
            with patch.dict(self.admit.__globals__, public_selector=lambda _: selected,
                            _GENERIC_ORIGINALS={selected: {"route": route, "identifier": self.item["Identifier"]}},
                            _REGISTERED_SOURCES={selected: ("UIF-9", self.item["ID"], "project", "org/test", None)},
                            _PUBLIC_TRANSPORTS={selected: owner}, verify_public_stage=verify):
                self.assertTrue(self.admit(self.op))
                verify.assert_called_once_with(selected, self.item, self.run)
                with patch.dict(route, source_evidence_only=True), self.assertRaises(SystemExit):
                    self.admit(self.op)
                with patch.dict(self.admit.__globals__, recovery_route=lambda _: "linear"):
                    self.assertFalse(self.admit(self.op))
