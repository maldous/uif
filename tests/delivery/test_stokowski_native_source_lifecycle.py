import asyncio
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from uif.stokowski_native_source_lifecycle import supersede_prepared_source

publication = pytest.importorskip("stokowski.publication")
report_module = pytest.importorskip("stokowski.report")


@pytest.mark.parametrize("failure", [None, "claim", "revision", "archive", "gate", "unpinned"])
def test_prepared_source_successor(tmp_path, failure):
    issue = SimpleNamespace(id="fixture-id", identifier="UIF-FIXTURE", title="fixture", description="")
    selection = {"repo": "example/fixture", "ref": "refs/heads/develop", "commit": "a" * 40}
    scope = publication.scope(issue)
    branch = "stokowski-source/" + hashlib.sha256(
        json.dumps([issue.id, scope, 9, selection], sort_keys=True).encode(),
    ).hexdigest()
    tree = "b" * 40
    original = {
        "issue_id": issue.id, "scope_sha256": scope, "run": 9,
        "human_context_sha256": "prior-context", "phase": "prepared", "selection": selection,
        "resolved": {"branch": branch, "tree": tree}, "source_comment_id": "source",
    }
    source_comment = (
        "<!-- stokowski:report -->\n\n" + publication.WORKING_SOURCE_MARKER
        + json.dumps(publication.working_source_disposition(original)) + " -->"
    )
    gate = "fixture old gate"
    comments = [{"id": "source", "body": source_comment}, {"id": "gate", "body": gate}]
    active = tmp_path / publication.WORKING_SOURCE
    archive = active.with_name("working-source.run-9.archive.json")
    publication._save_working_source(tmp_path, original)
    old_bytes = active.read_bytes()
    settlement = {
        "issue_id": issue.id, "identifier": issue.identifier, "scope_sha256": scope,
        "run": 10, "kind": "worker", "phase": "complete", "target": "delivery-exception",
        "report_posted": True, "state_readback": {"id": issue.id, "state": "Blocked"},
        "gate_body": gate, "gate_readback": {"id": "gate", "sha256": hashlib.sha256(gate.encode()).hexdigest()},
    }
    settlement_bytes = json.dumps(settlement).encode()
    active.with_name("settlement.run-10.archive.json").write_bytes(settlement_bytes)
    if failure == "archive":
        archive.write_bytes(b"unexpected original")
    if failure == "gate":
        comments.pop()
    report = {
        "routing": {
            "issue": issue.identifier, "state": "assess", "run": 11, "working_source": selection,
            "actionable": True, "ownership_clear": True, "deferred": False,
            "owner_pause": False, "uncertain_effects": False, "missing_inputs": [],
        },
        "verdict": "complete", "data_sources": [{"name": "fixture", "how_verified": "fixture pin"}],
    }
    authorized = dict(selection)
    if failure == "revision":
        authorized["commit"] = "c" * 40

    async def run():
        attempt = SimpleNamespace(admission_context=publication.human_context(comments), publication_event=None)
        owner = SimpleNamespace(
            _tasks={issue.id: asyncio.current_task()}, running={issue.id: attempt},
            claimed=set() if failure == "claim" else {issue.id},
            _issue_current_state={issue.id: "assess"}, _issue_state_runs={issue.id: 11},
            _pending_gates={}, _settlement_path=lambda issue: tmp_path,
            cfg=SimpleNamespace(delivery={"repo": selection["repo"]}),
        )
        supersede_prepared_source(
            publication, report_module.admission_event, owner=owner, attempt=attempt, issue=issue,
            path=tmp_path, run=11, report=report, comments=comments, authorized_selection=authorized,
            source_sha256=hashlib.sha256(old_bytes).hexdigest(),
            settlement_sha256="" if failure == "unpinned" else hashlib.sha256(settlement_bytes).hexdigest(),
        )

    with patch.object(publication, "git", side_effect=[tree, "https://github.com/example/fixture.git"]):
        with patch.object(publication, "clean_head", return_value=True):
            if failure:
                with pytest.raises((ValueError, RuntimeError)):
                    asyncio.run(run())
            else:
                asyncio.run(run())

    if failure:
        assert active.read_bytes() == old_bytes
        if failure == "archive":
            assert archive.read_bytes() == b"unexpected original"
    else:
        assert archive.read_bytes() == old_bytes
        published = active.read_bytes()
        assert json.loads(published)["run"] == 11
        assert json.loads(published)["phase"] == "selected"
        publication.retain_working_source(tmp_path, issue, 11, selection, selection["repo"], comments)
        assert active.read_bytes() == published


def test_core_first_settlement_save_is_the_archive_seam(tmp_path):
    orchestrator = pytest.importorskip("stokowski.orchestrator")
    retry = pytest.importorskip("uif.stokowski_native_uif93_run16_retry")
    issue = SimpleNamespace(id="fixture-id", identifier="UIF-FIXTURE", title="fixture", description="")
    relative = publication.WORKING_SOURCE.parent / "settlement.json"
    archive = relative.with_name("settlement.run-10.archive.json")
    old = {
        "issue_id": issue.id, "identifier": issue.identifier, "run": 10,
        "phase": "complete", "target": "delivery-exception", "scope_sha256": publication.scope(issue),
    }
    publication.save(tmp_path, relative, old)
    original = (tmp_path / relative).read_bytes()
    attempt = SimpleNamespace(
        state_name="assess", status="succeeded", report={}, result_text="",
        attempt=0, report_posted=False, publication_event=None, session_id="fixture",
    )
    observed = []

    def save(record):
        active = publication.read(tmp_path, relative)
        assert owner.running[issue.id] is attempt
        assert attempt.settlement_record is record
        assert record["run"] == 11 and record["state"] == "assess"
        observed.append((active["run"], record["phase"]))
        if active["run"] == 10:
            retry._archive_pinned(
                publication, tmp_path, relative, archive, hashlib.sha256(original).hexdigest(),
            )
        orchestrator.Orchestrator._save_settlement(owner, issue, record)

    owner = SimpleNamespace(
        running={issue.id: attempt}, _issue_state_runs={issue.id: 11},
        _save_settlement=lambda caller_issue, record: save(record),
        _settlement_path=lambda caller_issue: tmp_path,
    )
    fresh = orchestrator.Orchestrator._new_settlement(owner, issue, attempt)
    fresh["phase"] = "report-unknown"
    orchestrator.Orchestrator._save_settlement(owner, issue, fresh)
    assert observed == [(10, "transition")]
    assert (tmp_path / archive).read_bytes() == original
    assert publication.read(tmp_path, relative)["phase"] == "report-unknown"
