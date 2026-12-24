"""Synthetic source-only fixture inputs; not real owner enrollment or execution."""
import copy
import unittest
import offmenu_validation_profiles as p
from test_offmenu_validation_profiles import fixture, plan

# Existing validator knows both exact Python variants; select each explicitly in
# a separate synthetic fixture. No real environment is selected by this test.
PYTHON_303 = "044f534896114956718be0948d5cdff133a050a1cd7c016019f78384b86f9c55"
PYTHON_304 = "2f04bdd77649912d4eaf0054a5ebbf04bcf671482322651fa97005e0fa87279b"
CASES = (
    ("python-affected", ("tools/source-processing/tests/test_gold_recipe_actions.py",), "tools/source-processing/tests/test_gold_recipe_actions.py"),
    ("python-affected", ("tests/test_afcd_import.py", "tools/data-processing/import_afcd.py"), "tests/test_afcd_import.py"),
    ("python-affected", ("tests/test_mext_collection.py", "tools/data-processing/collect_mext.py"), "tests/test_mext_collection.py"),
    ("edge-affected", ("apps/web/server/source-barcode-api/source-barcode-handler.mjs", "tests/edge/source-barcode-index-budget.test.mjs"), "tests/edge/source-barcode-index-budget.test.mjs"),
)

class FirstFourProfileFixtures(unittest.TestCase):
    def test_exact_distinct_synthetic_command_and_proof_shapes(self):
        operations = set()
        for ix, (profile, paths, test) in enumerate(CASES):
            envs = (PYTHON_303, PYTHON_304) if profile == "python-affected" else (p.EDGE_ENVIRONMENT,)
            for env in envs:
                with self.subTest(profile=profile, test=test, env=env):
                    f = fixture(profile, paths, [test])
                    # Distinct synthetic original, no real issue identifier.
                    f[0]["run_id"] = "run-" + format(ix + 1, "016x")
                    uid = "00000000-0000-4000-8000-" + format(ix + 1, "012x")
                    f[0]["issue_id"] = uid
                    f[1]["issue_id"] = uid
                    f[2]["source_authority_sha256"] = p.fingerprint(f[1])
                    f[2]["environment_sha256"] = env
                    f[3]["qualified_environment_sha256"] = env
                    expected = ([["python3", "-m", "unittest", "discover", "-s", test.rsplit("/", 1)[0], "-p", test.rsplit("/", 1)[1], "-v"]]
                                if profile == "python-affected" else [p.NPM_LOCKED, ["node", "--test", test]])
                    got = plan(f)
                    self.assertEqual(got["plan"]["commands"], expected)
                    self.assertEqual(plan(f), got)
                    self.assertNotIn(got["operation_key"], operations)
                    operations.add(got["operation_key"])
                    # Owner/profile/test proof is independent, not reconstructable
                    # from the command or an arbitrary selection.
                    wrong = copy.deepcopy(f)
                    wrong[1]["owner_id"] = "foreign"
                    wrong[2]["source_authority_sha256"] = p.fingerprint(wrong[1])
                    with self.assertRaises(ValueError):
                        plan(wrong)
                    for field, value in (("qualified_profile", None), ("qualified_environment_sha256", None), ("tracked_test_blobs", {})):
                        wrong = copy.deepcopy(f)
                        wrong[3][field] = value
                        with self.assertRaises(ValueError):
                            plan(wrong)
                    wrong = copy.deepcopy(f)
                    wrong[2]["test_blob_sha1"][test] = "0" * 40
                    with self.assertRaises(ValueError):
                        plan(wrong)
        self.assertEqual(len(operations), 7)

if __name__ == "__main__":
    unittest.main()
