from copy import deepcopy
from hashlib import sha256
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from uif import stokowski_trial_dependency_correction as correction
from uif.stokowski_trial_unknown_recovery import ISSUE_ID, SCOPE_SHA256


class TrialDependencyCorrectionTests(unittest.TestCase):
    def test_installed_reader_drops_only_historical_context_for_exact_assessment(self):
        try:
            from stokowski import orchestrator, publication
        except ImportError:
            self.skipTest("requires installed native Core and its dependencies")
        stale = {"identifier": "UIF-1359", "comment_id": "293dce2e-29d7-4fcc-9b80-ffca7583fbc8"}
        genuine = {"identifier": "UIF-1", "comment_id": "fixture-genuine"}
        issue = NS(id=ISSUE_ID, blocked_by=[])
        early = {"id": "report", "body": "<!-- stokowski:report -->\nHistoric source", "createdAt": "1"}
        old = {"id": "old-gate", "body": "<!-- stokowski:gate {\"state\": \"delivery-exception\"} -->",
               "createdAt": "2"}
        prior = {"state": "delivery-exception", "run": 9, "assessed_input": {
            "issue_id": ISSUE_ID, "scope_sha256": SCOPE_SHA256,
            "dependency_sources": [stale, genuine],
        }}
        history = [
            early, old,
            {"id": "late-gate", "body": "<!-- stokowski:gate " + json.dumps(prior) + " -->", "createdAt": "3"},
            {"id": "next", "body": '<!-- stokowski:state {"state":"assess","run":10} -->', "createdAt": "4"},
        ]
        original = deepcopy(history)
        origins = tuple((row["id"], sha256(row["body"].encode()).hexdigest()) for row in (early, old))
        native = orchestrator.Orchestrator._prior_dependency_sources
        owner = NS(project_name="UIF", _issue_state_runs={ISSUE_ID: 10}, _delivery_tracking=lambda x: x)
        self.addCleanup(setattr, orchestrator.Orchestrator, "_prior_dependency_sources", native)
        with patch.object(publication, "scope", return_value=SCOPE_SHA256), patch.object(correction, "_ORIGINS", origins):
            correction.install_trial_dependency_correction(orchestrator, publication, 10)
            read = orchestrator.Orchestrator._prior_dependency_sources
            self.assertEqual(read(owner, issue, history), [genuine])
            self.assertEqual(history, original)
            self.assertEqual(read(owner, NS(id=ISSUE_ID, blocked_by=[NS(identifier="UIF-1359")]), history),
                             [stale, genuine])
            self.assertEqual(read(owner, issue, history[1:]), [stale, genuine])
            owner._issue_state_runs[ISSUE_ID] = 11
            self.assertEqual(read(owner, issue, history), [stale, genuine])
