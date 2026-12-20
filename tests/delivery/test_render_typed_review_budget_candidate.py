import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[2] / "tools/delivery"
sys.path.insert(0, str(TOOLS))
import render_typed_review_budget_candidate as candidate

FIXTURE = Path("/home/user/src/bugfix/uif-1348-reviewer-input.KjaZekDh")


@unittest.skipUnless(FIXTURE.is_dir(), "requires retained immutable reviewer inputs")
class TypedReviewBudgetCandidateTest(unittest.TestCase):
    def test_renders_closed_no_write_digest_chain(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); inputs = root / "inputs"; shutil.copytree(FIXTURE, inputs)
            result = candidate.prepare(inputs=inputs, staging=root / "proposal")
            stage = Path(result["staging"])
            policy = json.loads((stage / "no-write-review-policy-v128.json").read_text())
            self.assertEqual(policy["max_projection_bytes"], 134_217_728)
            self.assertEqual(policy["mode"], "read-only")
            self.assertEqual(policy["worker_uid"], 883)
            profile = json.loads((stage / "ordinary-no-write-profile-v128.json").read_text())
            provenance = json.loads((stage / "guarded-runner-provenance-v128.json").read_text())
            self.assertEqual(profile["role_policy_sha256"], result["files"]["no-write-review-policy-v128.json"])
            self.assertEqual(profile["runner_provenance_sha256"], result["files"]["guarded-runner-provenance-v128.json"])
            self.assertEqual(provenance["role_policy_sha256"], result["files"]["no-write-review-policy-v128.json"])
            starter = json.loads((stage / "owner-operation-starter.json").read_text())
            self.assertIn("rollback", starter)
            self.assertEqual(starter["helper_broker_substitution"]["base_stage"], candidate.EXISTING_HELPER_STAGE)

    def test_rejects_modified_immutable_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); inputs = root / "inputs"; shutil.copytree(FIXTURE, inputs)
            with (inputs / "no-write-review-policy.json").open("ab") as stream: stream.write(b" ")
            with self.assertRaisesRegex(ValueError, "immutable input pin differs"):
                candidate.prepare(inputs=inputs, staging=root / "proposal")
