import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import runpy


HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
SPEC = importlib.util.spec_from_file_location("deferred_receipt_dispatch", HERE / "deferred_receipt_dispatch.py")
DISPATCH = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = DISPATCH
SPEC.loader.exec_module(DISPATCH)
import deferred_watcher as WATCHER
import deferred_author_lineage as LINEAGE
from deferred_owner_held_adapter import OWNER_HELD_SCHEMA, OwnerHeldPreparer


def compact(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def canonical(value):
    return compact(value) + b"\n"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class DeferredPortTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.registry = self.base / "registry"
        self.receipts = self.base / "receipts"
        self.registry.mkdir(mode=0o700)
        self.receipts.mkdir(mode=0o700)

    def tearDown(self):
        self.tmp.cleanup()

    def _git(self, *args, cwd=None):
        env = {key:value for key, value in os.environ.items() if not key.startswith("GIT_CONFIG_")}
        return subprocess.run(["/usr/bin/git", *args], cwd=cwd, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env).stdout.strip()

    def _write_private(self, path, raw):
        path.write_bytes(raw)
        path.chmod(0o600)

    def _fixture(self, suffix, *, owner_held=False):
        issue = f"11111111-2222-4333-8444-{suffix:012d}"
        branch = f"feature/abc-{suffix}-generated"
        work, bare = self.base / f"work-{suffix}", self.base / f"bare-{suffix}.git"
        self._git("init", str(work)); self._git("-C", str(work), "config", "user.name", "Fixture")
        self._git("-C", str(work), "config", "user.email", "fixture@example.invalid")
        paths = ["tests/web/a.mjs", "tests/web/b.mjs"]
        for path in paths:
            target = work / path; target.parent.mkdir(parents=True, exist_ok=True); target.write_text("base\n")
        self._git("-C", str(work), "add", "."); self._git("-C", str(work), "commit", "-m", "base")
        base = self._git("-C", str(work), "rev-parse", "HEAD")
        for path in paths:
            (work / path).write_text(f"head-{suffix}-{path}\n")
        self._git("-C", str(work), "commit", "-am", "head")
        head = self._git("-C", str(work), "rev-parse", "HEAD")
        tree = self._git("-C", str(work), "rev-parse", "HEAD^{tree}")
        self._git("init", "--bare", str(bare)); bare.chmod(0o700)
        self._git("-C", str(work), "push", str(bare), f"HEAD:refs/heads/{branch}")
        authority = sha(("authority-" + str(suffix)).encode())
        contract = self.base / f"contract-{suffix}"
        owner_descriptor = {"schema": OWNER_HELD_SCHEMA, "actor":"fixture/owner",
                            "owner_adapter_sha256":"d" * 64}
        contract.write_bytes(canonical(owner_descriptor) if owner_held else b"contract\n")
        contract.chmod(0o600)
        verifier = self.base / f"verifier-{suffix}"
        script = "#!/usr/bin/python3\nimport base64,hashlib,json,sys\nc=json.load(sys.stdin)\no={p:hashlib.sha256(base64.b64decode(v)).hexdigest() for p,v in c['source_blobs_base64'].items()}\nprint(json.dumps({'operation_key':c['marker']['operation_key'],'status':'succeeded','outputs':o},sort_keys=True,separators=(',',':')))\n"
        verifier.write_text(script); verifier.chmod(0o700)
        adapter = {"schema":"receipt/deferred-v2", "actor":"fixture/owner",
                   "contract_sha256":sha(contract.read_bytes()), "verifier_sha256":sha(verifier.read_bytes())}
        stage = {"issue_id":issue, "identifier":f"ABC-{suffix}", "route_key":"fixture-route",
                 "repository":"https://github.com/example/project.git", "stage":str(bare), "branch":branch,
                 "run_id":f"run-{suffix}", "head":head, "base":base, "tree":tree, "handoff_sha256":"a"*64}
        stage_raw = json.dumps(stage, separators=(",", ":")).encode()
        projection = {"version":2, "issue_id":issue, "identifier":stage["identifier"], "branch":branch,
                      "route_key":"fixture-route", "team_id":"team", "project_id":"project",
                      "repository":stage["repository"], "base_branch":"develop", "source_owner_id":"owner",
                      "authority_owner_id":"owner", "authority_issue_id":issue, "authority_team_id":"team",
                      "authority_project_id":"project", "authority_repository":stage["repository"],
                      "authority_sha256":authority, "paths":paths, "adapter":adapter}
        identity = {key:stage[key] for key in ("issue_id", "run_id", "repository", "branch", "base", "head", "tree")}
        identity["paths"] = paths
        marker = {"version":2, "identity":identity, "identity_sha256":sha(compact(identity)),
                  "authority_sha256":authority, "binding_sha256":sha(compact(projection)),
                  "stage_sha256":sha(stage_raw), "adapter":adapter, "paths":paths}
        marker["operation_key"] = sha(compact({key:marker[key] for key in
            ("version", "identity_sha256", "authority_sha256", "binding_sha256", "stage_sha256", "adapter", "paths")}))
        route = {"issue_id":issue, "identifier":stage["identifier"], "branch_name":branch,
                 "route":{"key":"fixture-route", "team_id":"team", "project_id":"project",
                          "clone_url":stage["repository"], "base_branch":"develop", "staging_url":str(bare),
                          "source_owner_id":"owner", "source_paths":paths, "source_roots":[],
                          "exact_source_paths":True, "deferred_receipt_adapter":adapter},
                 "source_authority":{"owner_id":"owner", "issue_id":issue, "team_id":"team", "project_id":"project",
                                     "repository":stage["repository"], "public":True, "ordinary_source":True,
                                     "description_sha256":authority, "paths":paths}, "native_launch":{"run_id":stage["run_id"]}}
        self._write_private(self.registry / DISPATCH._named(issue, "stage"), stage_raw)
        self._write_private(self.registry / DISPATCH._named(issue, "route"), canonical(route))
        self._write_private(self.registry / ("deferred-receipt-" + marker["operation_key"] + ".json"), canonical(marker))
        return issue, stage, marker, {"path":str(verifier), "sha256":sha(verifier.read_bytes()),
                                      "contract_path":str(contract), "contract_sha256":sha(contract.read_bytes())}, route, owner_descriptor

    def _watch_config(self, verifier):
        return {"fixture-route": {"native_root":str(self.registry), "receipt_root":str(self.receipts),
                 "path":verifier["path"], "sha256":verifier["sha256"],
                 "contract_path":verifier["contract_path"], "contract_sha256":verifier["contract_sha256"],
                 "actor":"fixture/owner"}}

    def test_absent_enrollment_is_a_noop(self):
        self.assertIsNone(WATCHER.deferred_watch_proof({"route":{"key":"none"}}, {}, {}, {}, native_root=self.registry))

    def test_two_isolated_stages_emit_held_proofs_and_do_not_replay(self):
        for suffix in (41, 42):
            issue, stage, marker, verifier, _, _ = self._fixture(suffix)
            result = DISPATCH.verify_deferred_receipt(native_root=self.registry, issue_id=issue,
                verifier=verifier, receipt_root=self.receipts, expected_stage=stage)
            self.assertEqual((result["status"], result["effect_authorized"], result["dispatch"]), ("held", False, False))
            self.assertEqual(DISPATCH.read_deferred_receipt(native_root=self.registry, issue_id=issue,
                receipt_root=self.receipts, expected_stage=stage)["operation_key"], marker["operation_key"])
            with self.assertRaises(DISPATCH.DeferredReceiptDenied):
                DISPATCH.verify_deferred_receipt(native_root=self.registry, issue_id=issue,
                    verifier=verifier, receipt_root=self.receipts, expected_stage=stage)

    def test_forged_or_stale_inputs_refuse_before_any_receipt(self):
        issue, stage, marker, verifier, _, _ = self._fixture(43)
        stage_path = self.registry / DISPATCH._named(issue, "stage")
        self._write_private(stage_path, stage_path.read_bytes() + b" ")
        with self.assertRaises(DISPATCH.DeferredReceiptDenied):
            DISPATCH.verify_deferred_receipt(native_root=self.registry, issue_id=issue, verifier=verifier, receipt_root=self.receipts)
        self.assertEqual(list(self.receipts.glob("*.json")), [])
        # Restore then alter the pinned verifier: the immutable enrollment digest must reject it.
        self._write_private(stage_path, json.dumps(stage, separators=(",", ":")).encode())
        Path(verifier["path"]).write_text("#!/bin/sh\nexit 1\n"); Path(verifier["path"]).chmod(0o700)
        with self.assertRaises(DISPATCH.DeferredReceiptDenied):
            DISPATCH.verify_deferred_receipt(native_root=self.registry, issue_id=issue, verifier=verifier, receipt_root=self.receipts)
        self.assertEqual(list(self.receipts.glob("*.json")), [])

    def test_owner_held_contract_never_falls_through_to_capsule_preparation(self):
        issue, stage, _, verifier, binding, descriptor = self._fixture(44, owner_held=True)
        binding["route"]["owner_validation_root"] = str(self.receipts)
        held = {"operation_key":"held", "status":"held", "effect_authorized":False, "dispatch":False}
        calls = []
        preparer = OwnerHeldPreparer(descriptor, lambda *args, **kwargs: calls.append((args, kwargs)) or held)
        with mock.patch.object(WATCHER, "_config", return_value=self._watch_config(verifier)), \
             mock.patch.object(WATCHER, "read_deferred_receipt", side_effect=(None, held)), \
             mock.patch.object(WATCHER, "verify_deferred_receipt", side_effect=AssertionError("capsule bypass")) as direct:
            result = WATCHER.deferred_watch_proof(binding, {"ID":issue}, {"runID":stage["run_id"]}, stage,
                                                  native_root=self.registry, prepare=True, owner_held_preparer=preparer)
        self.assertEqual(result, held)
        self.assertEqual(len(calls), 1)
        direct.assert_not_called()
        self.assertEqual(calls[0][1]["expected_stage"], {key:stage[key] for key in WATCHER.STAGE_FIELDS})

    def test_owner_held_contract_refuses_missing_or_mismatched_callback_without_direct_prepare(self):
        issue, stage, _, verifier, binding, descriptor = self._fixture(45, owner_held=True)
        binding["route"]["owner_validation_root"] = str(self.receipts)
        wrong = dict(descriptor); wrong["owner_adapter_sha256"] = "e" * 64
        for preparer in (None, OwnerHeldPreparer(wrong, lambda *_args, **_kwargs: {})):
            with self.subTest(preparer=preparer is not None), \
                 mock.patch.object(WATCHER, "_config", return_value=self._watch_config(verifier)), \
                 mock.patch.object(WATCHER, "read_deferred_receipt", return_value=None), \
                 mock.patch.object(WATCHER, "verify_deferred_receipt", side_effect=AssertionError("capsule bypass")) as direct:
                with self.assertRaises(DISPATCH.DeferredReceiptDenied):
                    WATCHER.deferred_watch_proof(binding, {"ID":issue}, {"runID":stage["run_id"]}, stage,
                                                native_root=self.registry, prepare=True, owner_held_preparer=preparer)
                direct.assert_not_called()

    def test_owner_held_contract_reuses_retained_trio_without_callback(self):
        issue, stage, _, verifier, binding, _ = self._fixture(46, owner_held=True)
        binding["route"]["owner_validation_root"] = str(self.receipts)
        held = {"operation_key":"retained", "status":"held", "effect_authorized":False, "dispatch":False}
        with mock.patch.object(WATCHER, "_config", return_value=self._watch_config(verifier)), \
             mock.patch.object(WATCHER, "read_deferred_receipt", return_value=held), \
             mock.patch.object(WATCHER, "verify_deferred_receipt", side_effect=AssertionError("capsule bypass")) as direct:
            self.assertEqual(WATCHER.deferred_watch_proof(binding, {"ID":issue}, {"runID":stage["run_id"]}, stage,
                                                          native_root=self.registry, prepare=True), held)
        direct.assert_not_called()

    def test_legacy_capsule_contract_preserves_direct_preparation(self):
        issue, stage, _, verifier, binding, _ = self._fixture(47)
        binding["route"]["owner_validation_root"] = str(self.receipts)
        held = {"operation_key":"legacy", "status":"held", "effect_authorized":False, "dispatch":False}
        with mock.patch.object(WATCHER, "_config", return_value=self._watch_config(verifier)), \
             mock.patch.object(WATCHER, "read_deferred_receipt", side_effect=(None, held)), \
             mock.patch.object(WATCHER, "verify_deferred_receipt") as direct:
            self.assertEqual(WATCHER.deferred_watch_proof(binding, {"ID":issue}, {"runID":stage["run_id"]}, stage,
                                                          native_root=self.registry, prepare=True), held)
        direct.assert_called_once()

    def test_raw_native_resumed_author_requires_exact_two_record_lineage(self):
        """Dispatcher admits only native-resumed stages with both custody records."""
        uid, original, successor = "11111111-2222-4333-8444-555555555555", "run-a1", "run-a2"
        bare = self.base / "resumed.git"; bare.mkdir(mode=0o700)
        authority = {"owner_id":"owner", "issue_id":uid, "team_id":"team", "project_id":"project",
                     "repository":"https://github.com/example/project.git", "description_sha256":"a" * 64,
                     "paths":["tests/web/a.mjs"], "public":True, "ordinary_source":True}
        adapter = {"schema":"receipt/deferred-v2", "actor":"fixture/owner",
                   "contract_sha256":"b" * 64, "verifier_sha256":"c" * 64}
        launch = {"run_id":original, "session":"sesOriginal", "profile":"pool", "backend":"opencode",
                  "pool":"free", "host":"", "command_sha256":"d" * 64}
        binding = {"issue_id":uid, "identifier":"ABC-1", "branch_name":"feature/abc-1-test",
                   "source_authority":authority, "native_launch":launch,
                   "route":{"key":"fixture-route", "team_id":"team", "project_id":"project",
                            "clone_url":authority["repository"], "base_branch":"develop", "staging_url":str(bare),
                            "source_owner_id":"owner", "source_paths":["tests/web/a.mjs"], "source_roots":[],
                            "exact_source_paths":True, "deferred_receipt_adapter":adapter}}
        stage = {"issue_id":uid, "identifier":"ABC-1", "route_key":"fixture-route", "repository":authority["repository"],
                 "stage":str(bare), "branch":"feature/abc-1-test", "run_id":successor,
                 "head":"1" * 40, "base":"2" * 40, "tree":"3" * 40, "handoff_sha256":"4" * 64}
        hashes = ["5" * 64, "6" * 64, "7" * 64]
        record = dict(zip(LINEAGE._RECORD_FIELDS, (1, uid, "ABC-1", original, successor,
                      sha(launch["session"].encode()), *hashes,
                      sha("\0".join((original, *hashes)).encode()),
                      sha(LINEAGE._native_json(LINEAGE._scope(binding, launch))))))
        raw = LINEAGE._native_json(record)
        route_raw = canonical(binding)
        with self.assertRaises(DISPATCH.DeferredReceiptDenied):
            DISPATCH._route_projection(route_raw, uid, stage, registry=self.registry)
        by_run = self.registry / ("deferred-author-run-" + sha((uid + "\0" + successor).encode()) + ".json")
        by_question = self.registry / ("deferred-author-question-" + sha("\0".join((uid, original, hashes[0])).encode()) + ".json")
        self._write_private(by_run, raw)
        self._write_private(by_question, raw)
        projection, observed_bare = DISPATCH._route_projection(route_raw, uid, stage, registry=self.registry)
        self.assertEqual((projection["issue_id"], observed_bare), (uid, bare))
        self._write_private(by_question, raw + b" ")
        with self.assertRaises(DISPATCH.DeferredReceiptDenied):
            DISPATCH._route_projection(route_raw, uid, stage, registry=self.registry)


if __name__ == "__main__":
    unittest.main()
