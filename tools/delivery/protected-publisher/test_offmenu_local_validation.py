"""Exact local OffMenu validation receipts never become a dispatch transport."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from offmenu_source_authority import OWNER, PROJECT, REPO, TEAM, URL, project_original
from offmenu_validation import COMMANDS, request_for, fingerprint


class OffMenuLocalValidation(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.tmp) / "receipts"
        self.root.mkdir(mode=0o700)
        self.cache = Path(self.tmp) / "cache"
        self.cache.mkdir(mode=0o700)
        self.repo = Path(self.tmp) / "repo"
        self.repo.mkdir(mode=0o700)
        self.uid = "aaaabbbb-cccc-4ddd-8eee-ffffffffffff"
        self.key = "UIF-9001"
        self.path = "tests/web/fixture.test.mjs"
        self.stage = dict(
            issue_id=self.uid, identifier=self.key,
            branch="feature/uif-9001-owned", route_key="offmenu", repository=REPO,
            stage="/fixture/offmenu/outgoing.git", run_id="run-" + "c" * 16,
            base="1" * 40, head="2" * 40, tree="3" * 40,
            handoff_sha256="4" * 64, paths=[self.path],
            public_branch="feature/uif-9001-" + "2" * 12,
        )
        authority = dict(
            owner_id=OWNER, issue_id=self.uid, team_id=TEAM, project_id=PROJECT,
            repository=URL, public=True, ordinary_source=True,
            description_sha256="a" * 64, paths=[self.path],
        )
        original = dict(
            issue_id=self.uid, identifier=self.key, branch_name=self.stage["branch"],
            route=dict(
                key="offmenu", team_id=TEAM, project_id=PROJECT,
                source_owner_id=OWNER, clone_url=URL, base_branch="develop",
                reviewer_profile="offmenu-reviewer", source_roots=["tests/web"],
                owner_validation_root="/fixture/private/validation",
                staging_url=self.stage["stage"],
            ),
            source_authority=authority, native_launch={"run_id": self.stage["run_id"]},
        )
        self.stage["owner_source_projection"] = project_original(self.stage, original, authority)
        self.request = request_for(self.stage)
        self.outputs = {self.path: "f" * 64}
        self.checks = [dict(id="source-" + str(i), argv=argv, exit_code=0,
                            timed_out=False, output_limit_exceeded=False,
                            required=True, skipped=False, status="succeeded",
                            log_sha256=(str(i + 1) * 64)[:64])
                       for i, argv in enumerate(COMMANDS)]
        self.policies = ({"project": "fixture"}, {"capacity": 1})
        self.policy, self.capacity = map(fingerprint, self.policies)
        self.policy_read = self.enterContext(patch("offmenu_local_validation.policy_objects",
                                                    return_value=self.policies))
        preflight = patch("offmenu_local_validation.check_toolchain")
        self.probe = preflight.start()
        self.addCleanup(preflight.stop)
        self.checked = dict(versions={"node": "v24.22.3", "npm": "11.19.1"}, checks=self.checks, environment_sha256="e" * 64,
                            dependencies_sha256="d" * 64)

    def test_policy_drift_precedes_reservation(self):
        import offmenu_local_validation as module
        for i in range(2):
            changed = list(self.policies)
            changed[i] = {"unapproved": True}
            self.policy_read.return_value = changed
            with self.assertRaisesRegex(ValueError, "canonical base policies differ"):
                self.call(module)
            self.assertEqual(list(self.root.iterdir()), [])
            self.probe.assert_not_called()

    def call(self, module):
        return module.validate(
            self.stage, repo=self.repo, tools=self.cache, cache=self.cache, root=self.root,
            policy_sha256=self.policy, capacity_policy_sha256=self.capacity,
            implementation_actors=["native:" + self.stage["run_id"]],
        )

    def test_unqualified_host_does_not_reserve(self):
        import offmenu_local_validation as module
        self.probe.side_effect = ValueError("unqualified node version")
        with self.assertRaisesRegex(ValueError, "unqualified"):
            self.call(module)
        self.assertEqual(list(self.root.glob("offmenu-validation-*")), [])

    def test_non_web_identity_is_rejected_before_policy_or_reservation(self):
        import offmenu_local_validation as module
        request = deepcopy(self.request)
        request["identity"]["paths"] = ["src/offmenu/refresh/reference_adapters.py"]
        with patch.object(module, "request_for", return_value=request):
            with self.assertRaisesRegex(ValueError, "synthetic web paths only"):
                self.call(module)
        self.policy_read.assert_not_called()
        self.probe.assert_not_called()
        self.assertEqual(list(self.root.glob("offmenu-validation-*")), [])

    def test_mismatched_executor_versions_rejected(self):
        import offmenu_local_validation as module
        self.checked["versions"]["npm"] = "11.21.3"
        with self.assertRaisesRegex(ValueError, "toolchain"):
            module._verify_result(self.checked, self.outputs, self.stage["paths"])

    def test_exact_local_receipt_is_independent_and_never_replayed(self):
        import offmenu_local_validation as module
        export = Mock(return_value=self.outputs)
        checks = Mock(return_value=self.checked)
        with patch.object(module, "export_source", export), patch.object(module, "run_checks", checks):
            receipt = self.call(module)
            with self.assertRaises(ValueError):
                self.call(module)
        # The source is exported once for the checked tree and once after the
        # checks; matching digests are the no-change evidence.
        self.assertEqual(export.call_count, 2)
        self.assertEqual(checks.call_count, 1)
        self.assertEqual(receipt["route"], "foo-local")
        self.assertEqual(receipt["executor_actor"], "foo-local/offmenu-web")
        self.assertTrue(receipt["independent"])
        self.assertEqual(receipt["checks"], self.checks)
        self.assertEqual(receipt["outputs"], self.outputs)
        self.assertNotIn("windmill_job_id", receipt)
        prefix = "offmenu-validation-" + self.request["operation_key"]
        reservation = self.root / (prefix + ".json")
        saved = self.root / (prefix + ".foo-local.receipt.json")
        self.assertTrue(reservation.is_file())
        self.assertEqual(__import__("json").loads(saved.read_text()), receipt)

    def test_any_prior_validation_reservation_blocks_without_adoption_or_run(self):
        import offmenu_local_validation as module
        prior = self.root / ("offmenu-validation-" + self.request["operation_key"] + ".json")
        prior.write_text('{"historical":"receipt"}\n')
        export = Mock(return_value=self.outputs)
        checks = Mock(return_value=self.checked)
        with patch.object(module, "export_source", export), patch.object(module, "run_checks", checks):
            with self.assertRaises(ValueError):
                self.call(module)
        export.assert_not_called()
        checks.assert_not_called()

    def test_failed_local_checks_hold_the_exact_reservation_without_retry(self):
        import offmenu_local_validation as module
        failed = deepcopy(self.checked)
        failed["checks"][1]["exit_code"] = 1
        export = Mock(return_value=self.outputs)
        checks = Mock(return_value=failed)
        with patch.object(module, "export_source", export), patch.object(module, "run_checks", checks):
            with self.assertRaises(ValueError):
                self.call(module)
            with self.assertRaises(ValueError):
                self.call(module)
        self.assertEqual(export.call_count, 1)
        self.assertEqual(checks.call_count, 1)
        self.assertTrue((self.root / ("offmenu-validation-" + self.request["operation_key"] + ".json")).exists())

    def test_missing_native_owner_projection_is_not_implicitly_adopted(self):
        import offmenu_local_validation as module
        stage = dict(self.stage)
        del stage["owner_source_projection"]
        export = Mock(return_value=self.outputs)
        checks = Mock(return_value=self.checked)
        with patch.object(module, "export_source", export), patch.object(module, "run_checks", checks):
            with self.assertRaises(ValueError):
                module.validate(stage, repo=self.repo, tools=self.cache, cache=self.cache, root=self.root,
                                policy_sha256=self.policy, capacity_policy_sha256=self.capacity,
                                implementation_actors=["native:" + self.stage["run_id"]])
        export.assert_not_called()
        checks.assert_not_called()

    def test_stage_or_export_mismatch_is_held_before_check_execution(self):
        import offmenu_local_validation as module
        export = Mock(return_value={"tests/web/unowned.test.mjs": "0" * 64})
        checks = Mock(return_value=self.checked)
        with patch.object(module, "export_source", export), patch.object(module, "run_checks", checks):
            with self.assertRaises(ValueError):
                self.call(module)
        self.assertEqual(export.call_count, 1)
        checks.assert_not_called()
        self.assertTrue((self.root / ("offmenu-validation-" + self.request["operation_key"] + ".json")).exists())

    def test_observe_rejects_tampered_outputs_without_running_again(self):
        import json
        import offmenu_local_validation as module
        export = Mock(return_value=self.outputs)
        checks = Mock(return_value=self.checked)
        with patch.object(module, "export_source", export), patch.object(module, "run_checks", checks):
            self.call(module)
            prefix = "offmenu-validation-" + self.request["operation_key"]
            receipt_path = self.root / (prefix + ".foo-local.receipt.json")
            receipt = json.loads(receipt_path.read_text())
            receipt["outputs"][self.path] = "0" * 64
            receipt_path.write_text(json.dumps(receipt) + "\n")
            with self.assertRaises(ValueError):
                module.observe(self.stage, root=self.root, policy_sha256=self.policy,
                               capacity_policy_sha256=self.capacity,
                               implementation_actors=["native:" + self.stage["run_id"]])
        self.assertEqual(export.call_count, 2)
        self.assertEqual(checks.call_count, 1)

    def test_controller_input_returns_exact_verified_triple_and_rejects_bad_completion(self):
        import json
        import offmenu_local_validation as module
        export = Mock(return_value=self.outputs)
        checks = Mock(return_value=self.checked)
        with patch.object(module, "export_source", export), patch.object(module, "run_checks", checks):
            receipt = self.call(module)
        triple = module.controller_input(
            self.stage, root=self.root, policy_sha256=self.policy,
            capacity_policy_sha256=self.capacity,
            implementation_actors=["native:" + self.stage["run_id"]],
        )
        self.assertEqual(set(triple), {"validation", "validation_request", "validation_complete"})
        self.assertEqual(triple["validation"], receipt)
        self.assertEqual(triple["validation_request"]["identity"], receipt["identity"])
        self.assertEqual(triple["validation_complete"], {
            "request_sha256": module.fingerprint(triple["validation_request"]),
            "receipt_sha256": module.fingerprint(receipt),
        })
        prefix = "offmenu-validation-" + self.request["operation_key"]
        complete_path = self.root / (prefix + ".foo-local.complete.json")
        complete_path.write_text(json.dumps({"request_sha256": "0" * 64,
                                             "receipt_sha256": module.fingerprint(receipt)},
                                            sort_keys=True, separators=(",", ":")) + "\n")
        with self.assertRaises(ValueError):
            module.controller_input(
                self.stage, root=self.root, policy_sha256=self.policy,
                capacity_policy_sha256=self.capacity,
                implementation_actors=["native:" + self.stage["run_id"]],
            )


if __name__ == "__main__":
    unittest.main()
