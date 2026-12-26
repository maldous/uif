"""Prefix syntax is generic; enrolled identity checks remain exact."""
from contextlib import nullcontext
import json
from pathlib import Path
import runpy
import tempfile
import unittest

from coordinator_election import DeliveryScope
import original_reentry


class GenericIdentifierSyntax(unittest.TestCase):
    def test_delivery_scope_accepts_generic_uppercase_prefix_only(self):
        scope = DeliveryScope("ANQR-9", "run-0123456789abcdef", "a" * 64)
        self.assertEqual(scope.issue, "ANQR-9")
        for issue in ("anqr-9", "ANQR-0", "ANQR-09", "ANQR-9/other"):
            with self.subTest(issue=issue):
                with self.assertRaises(ValueError):
                    DeliveryScope(issue, "run-0123456789abcdef", "a" * 64)

    def test_original_reentry_marker_syntax_is_generic_but_exact(self):
        marker = dict(issue="CIX-9", issue_id="issue-uuid", run_id="run-original",
                      run_identity="a" * 64, branch="feature/cix-9-fixture",
                      staged_head="b" * 40, pr="17", node="PR-17", owner=42,
                      public_branch="feature/cix-9-" + "b" * 12,
                      remote_head="c" * 40, remote_base="d" * 40, tree="e" * 40)
        self.assertEqual(original_reentry.validate_marker(marker), marker)
        for issue in ("cix-9", "CIX-0", "CIX-9/other"):
            with self.subTest(issue=issue):
                invalid = dict(marker, issue=issue)
                with self.assertRaises(original_reentry.ReentryError):
                    original_reentry.validate_marker(invalid)

    def test_read_only_recovery_accepts_generic_prefix_but_keeps_exact_receipt(self):
        module = runpy.run_path(str(Path(__file__).with_name("publish-document")))
        recover = module["recover_original_merges"]
        with tempfile.TemporaryDirectory() as directory:
            receipts = Path(directory)
            key, pr, staged = "ANQR-9", "17", "a" * 40
            branch = "feature/anqr-9-" + staged[:12]
            original = dict(phase="sending", pr=pr, issue=key, repo=module["REPO"],
                            base="b" * 40, head="c" * 40, tree="d" * 40,
                            binding=["e" * 64, staged, "feature/anqr-9-fixture"],
                            branch=branch, node="PR-17", owner=42)
            (receipts / "merge-17.json").write_text(json.dumps(original))
            (receipts / "17.json").write_text(json.dumps({
                key: original[key] for key in ("binding", "node", "owner", "base", "head", "tree")
            }))
            writes = []
            def api(endpoint, **_):
                if endpoint == "user":
                    return {"id": 42}
                return dict(node_id="PR-17", user={"id": 42}, head={"sha": "c" * 40, "ref": branch},
                            base={"ref": "develop"}, state="closed", merged_at="now",
                            merge_commit_sha="f" * 40)
            recover.__globals__.update(RECEIPTS=receipts, api=api,
                run_tool_readback=lambda *_args, **_kwargs: json.dumps({"tree": "d" * 40, "merge": "f" * 40}),
                record=lambda path, value: writes.append((path.name, value)))
            result = recover(readback=nullcontext, snapshot=("merge-17.json",))
            self.assertEqual(result, [{"issue": key, "pr": pr, "state": "verified", "merge": "f" * 40}])
            self.assertEqual(writes, [("merge-17.json", dict(original, phase="verified"))])


if __name__ == "__main__":
    unittest.main()
