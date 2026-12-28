"""Offline publisher exercises. All Git remotes are disposable local repositories."""
import base64
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
publish = runpy.run_path(str(ROOT / "publish-document"))["publish"]
scope = publish.__globals__
native = scope["run"]
URL = scope["URL"]
BRANCH = "feature/uif-9-private-description"
DOC = "docs/example.md"
TITLE = "UIF-9 Update " + DOC
MERGE = "a"*40


class TestPublication(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.stage, self.remote, self.wt = root/"stage.git", root/"remote.git", root/"work"
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_ALLOW_PROTOCOL": "file"}
        def git(*args):
            return native("git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                          "-C", str(root), *args, env=self.env).decode().strip()
        self.git = git
        git("init", "--bare", str(self.remote))
        git("init", "-b", "develop", str(self.wt))
        (self.wt/"docs").mkdir()
        (self.wt/DOC).write_text("original\n")
        git("-C", str(self.wt), "add", DOC)
        git("-C", str(self.wt), "commit", "-m", "base")
        self.base = git("-C", str(self.wt), "rev-parse", "HEAD")
        git("-C", str(self.wt), "push", str(self.remote), "develop")
        git("-C", str(self.wt), "switch", "-c", BRANCH)
        (self.wt/DOC).write_text("accepted\n")
        git("-C", str(self.wt), "commit", "-am", TITLE)
        self.head = git("-C", str(self.wt), "rev-parse", "HEAD")
        git("clone", "--bare", str(self.wt), str(self.stage))
        self.digest = hashlib.sha256(b"accepted\n").hexdigest()
        self.public = "feature/uif-9-" + self.head[:12]
        self.args = [self.stage, BRANCH, self.base, self.head, DOC, self.digest]
        self.effects, self.pr, self.fail = [], None, ""
        self.enterContext(patch.dict(scope, run=self.run_fake, api=self.api_fake))

    def run_fake(self, *args, **kwargs):
        if args[0] == "git":
            if "push" in args:
                self.effects.append("push")
                self.assertIn("--force-with-lease=refs/heads/"+self.public+":", args)
                self.assertIn(URL, args)
            env = dict(self.env)
            if "GIT_ALTERNATE_OBJECT_DIRECTORIES" in kwargs.get("env", {}):
                env["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = kwargs["env"]["GIT_ALTERNATE_OBJECT_DIRECTORIES"]
            return native(*(str(self.remote) if a == URL else a for a in args), env=env)
        if args[0] == "gh":
            self.assertEqual(args[1:3], ("pr", "checks"))
            self.assertNotIn("--required", args)
            self.assertIn("--watch", args)
            self.assertIn("--fail-fast", args)
            self.assertIsNone(kwargs["timeout"])
            self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
            if self.fail == "registering":
                self.fail = ""
                raise subprocess.CalledProcessError(1, "gh", stderr=b"no checks reported on the branch")
            if self.fail == "failed check":
                raise subprocess.CalledProcessError(1, "gh", stderr=b"check failed")
            return b""
        self.assertEqual(args[0], scope["READER"])
        self.assertEqual(args[2:], ("17", self.public, self.base, self.head, DOC, self.digest))
        if self.fail == args[1] or (args[1] == "after" and not self.pr.get("merged_at")):
            raise subprocess.CalledProcessError(1, "read-document")
        return json.dumps({"merge":MERGE})

    def api_fake(self, endpoint, *args):
        self.assertNotIn("private-description", str(args))
        if not args:
            if endpoint.endswith("/develop"):
                return {"object":{"sha":self.base}}
            return {"full_name":"maldous/uif", "permissions":{"push":True},"delete_branch_on_merge":False}
        if args[1] == "GET":
            return [] if not self.pr else [self.pr]
        if args[1] == "POST":
            self.effects.append("create")
            self.assertIn("title="+TITLE, args)
            self.assertIn("body=Refs UIF-9", args)
            self.pr = {"head":{"repo":{"full_name":"maldous/uif"},"ref":self.public,"sha":self.head},
                       "base":{"ref":"develop","sha":self.base}, "state":"open","draft":False,
                       "number":17,"title":TITLE,"body":"Refs UIF-9"}
            if self.fail == "create":
                raise subprocess.TimeoutExpired("gh", 60)
            return self.pr
        self.assertEqual(args[1], "PUT")
        self.assertIn("sha="+self.head, args)
        self.assertIn("merge_method=merge", args)
        self.effects.append("merge")
        if self.fail == "unconfirmed":
            raise subprocess.CalledProcessError(1, "gh", stderr=b"HTTP 502")
        self.pr.update(state="closed", merged_at="timestamp")
        if self.fail == "502":
            raise subprocess.CalledProcessError(1, "gh", stderr=b"HTTP 502")
        if self.fail == "merge":
            raise subprocess.TimeoutExpired("gh", 60)
        return {"merged":True,"sha":MERGE}

    def check_scope(self):
        if self.fail == "ownership" and self.pr:
            raise SystemExit("ownership changed")

    def test_registration_retries_only_the_read(self):
        self.fail = "registering"
        pause=Mock()
        with patch.dict(scope,time=SimpleNamespace(sleep=pause)):
            self.assertEqual(publish(*self.args, check_scope=self.check_scope)["merge"], MERGE)
        pause.assert_called_once()
        self.assertEqual(self.effects, ["push","create","merge"])

    def test_failed_check_never_retries_or_merges(self):
        self.fail = "failed check"
        pause=Mock()
        with patch.dict(scope,time=SimpleNamespace(sleep=pause)), self.assertRaises(subprocess.CalledProcessError):
            publish(*self.args, check_scope=self.check_scope)
        pause.assert_not_called()
        self.assertEqual(self.effects, ["push","create"])

    def test_changed_ownership_during_checks(self):
        self.fail = "ownership"
        with self.assertRaisesRegex(SystemExit, "ownership changed"):
            publish(*self.args, check_scope=self.check_scope)
        self.assertEqual(self.effects, ["push","create"])

    def test_lost_responses(self):
        self.fail = "create"
        with self.assertRaises(subprocess.TimeoutExpired):
            publish(*self.args, check_scope=self.check_scope)
        self.fail = "merge"
        self.assertEqual(publish(*self.args, check_scope=self.check_scope)["merge"], MERGE)
        self.assertEqual(self.effects, ["push","create","merge"])
        self.assertEqual(self.git("--git-dir="+str(self.remote),"rev-parse",self.public), self.head)

    def test_merged_despite_502(self):
        self.fail = "502"
        self.assertEqual(publish(*self.args, check_scope=self.check_scope)["merge"], MERGE)
        self.assertEqual(self.effects, ["push","create","merge"])

    def test_502_without_destination(self):
        self.fail = "unconfirmed"
        with self.assertRaises(subprocess.CalledProcessError) as error:
            publish(*self.args, check_scope=self.check_scope)
        self.assertEqual(error.exception.cmd, "read-document")
        self.assertEqual(self.effects, ["push","create","merge"])

    def test_before_and_after_refusal(self):
        for self.fail in ("before","after"):
            with self.assertRaises(subprocess.CalledProcessError):
                publish(*self.args, check_scope=self.check_scope)
            self.assertEqual(self.effects.count("merge"), int(self.fail=="after"))
        self.pr["merged_at"] = None
        with self.assertRaises(SystemExit):
            publish(*self.args, check_scope=self.check_scope)

    def test_local_mismatch(self):
        for i, wrong in [(1, "feature/uif-8"), (2, MERGE), (3, self.base), (4, "docs/b.md"), (5, "0"*64)]:
            args = self.args.copy()
            args[i] = wrong
            with self.assertRaises((SystemExit, subprocess.CalledProcessError)):
                publish(*args, check_scope=self.check_scope)
        self.assertEqual(self.effects, [])

    def test_branch_collision(self):
        self.git("--git-dir="+str(self.remote), "update-ref", "refs/heads/"+self.public, self.base)
        with self.assertRaises(SystemExit):
            publish(*self.args, check_scope=self.check_scope)
        self.assertEqual(self.effects, [])

    def test_reject_extra_message_before_contacting_github(self):
        self.git("-C", str(self.wt), "commit", "--amend", "-m", TITLE, "-m", "private details")
        self.args[0] = self.stage.parent / "second.git"
        self.git("clone", "--bare", str(self.wt), str(self.args[0]))
        self.args[3] = self.git("-C", str(self.wt), "rev-parse", "HEAD")
        with patch.dict(scope, api=lambda *args: self.fail_now()):
            with self.assertRaisesRegex(SystemExit, "unexpected commit message"):
                publish(*self.args, check_scope=self.check_scope)

    def fail_now(self):
        raise AssertionError("unexpected API call")


class PublicationStatus(unittest.TestCase):
    def test_held_issue_fails_its_unit_without_replaying_the_effect(self):
        automatic = runpy.run_path(str(ROOT / "finish-document"))["automatic"]
        route=automatic.__globals__["native_default_route"]()
        item = {"Identifier": "UIF-9", "State": "In Review", "ProjectSlug": route["project_slug"],
                "ProjectID": route["project_id"], "TeamKey": route["team_key"], "TeamID": route["team_id"]}
        run = {"runID": "original", "Status": "succeeded"}
        reconcile = Mock(side_effect=subprocess.TimeoutExpired("gh", 60))
        with patch.dict(automatic.__globals__, latest=lambda: {"UIF-9": run},
                        read=lambda _: {"Issues": {"id": item}}, pending=lambda _: False,
                        reconcile=reconcile), patch("builtins.print") as output:
            with self.assertRaises(SystemExit) as stopped:
                automatic("UIF-9")
            self.assertEqual(stopped.exception.code, 1)
            reconcile.assert_called_once_with(item, run)
            self.assertEqual(json.loads(output.call_args.args[0]),
                             {"issue": "UIF-9", "run": "original", "held": "TimeoutExpired"})


class SourceWatchAdmission(unittest.TestCase):
    def setUp(self):
        self.watch = runpy.run_path(str(ROOT / "finish-document"))["source_watch"]
        self.admit = self.watch.__globals__["source_watch_admission"]
        self.item = {"Identifier": "UIF-9", "ID": "a" * 8 + "-aaaa-4aaa-8aaa-" + "a" * 12,
                     "TeamKey": "UIF", "TeamID": self.watch.__globals__["UIF_TEAM"],
                     "ProjectID": self.watch.__globals__["UIF_PROJECT"],
                     "ProjectSlug": self.watch.__globals__["UIF_PROJECT_SLUG"], "State": "In Review"}
        self.run = {"runID": "source", "Status": "succeeded", "publicationPending": {"original": True}}

    def test_report_and_cix_are_held_before_any_route_or_receiver(self):
        route = Mock(side_effect=AssertionError("route lookup must not run"))
        with patch.dict(self.admit.__globals__, pending=lambda _: False, public_selector=route):
            with self.assertRaisesRegex(SystemExit, "report, evidence"):
                self.admit(self.item, dict(self.run, evidencePending={"report": True}))
        route.assert_not_called()

        cix_item = dict(self.item, ProjectID="9015ca89-b012-4b29-98f9-dbc17c9b8eb6",
                        ProjectSlug="36ab0f59f007")
        cix_run = dict(self.run)
        with patch.dict(self.watch.__globals__, latest=lambda: {"UIF-9": cix_run},
                        read=lambda _: {"Issues": {"cix": cix_item}}, pending=lambda _: False,
                        public_selector=lambda _: "original-cix",
                        _PUBLIC_TRANSPORTS={"original-cix": "cix-public"},
                        _GENERIC_ORIGINALS={"original-cix": {"identifier": cix_item["Identifier"],"route": {"team_id": cix_item["TeamID"], "key": "cix-public-general"}}}), \
             patch.object(subprocess, "run") as wake:
            self.watch()
        wake.assert_not_called()

    def test_qualified_public_source_is_validated_before_receiver_and_transport(self):
        for route_key, owner, project, slug in (
                ("anqr-general", "anqr", "e780fce4-7412-4060-90bc-68b1fc000502", "d89f5658aa84"),
                ("anqr-included", "anqr", "e780fce4-7412-4060-90bc-68b1fc000502", "d89f5658aa84"),
                ("cloud-general", "cloud", "b434235f-cc3f-4077-b031-1ff52d7b63cf", "8f2fed722b90"),
                ("cloud-included", "cloud", "b434235f-cc3f-4077-b031-1ff52d7b63cf", "8f2fed722b90")):
            ordinary = dict(self.item, ProjectID=project, ProjectSlug=slug)
            validate = Mock()
            with self.subTest(route_key=route_key), patch.dict(
                    self.watch.__globals__, latest=lambda: {"UIF-9": self.run},
                    read=lambda _: {"Issues": {"ordinary": ordinary}}, pending=lambda _: False,
                    public_selector=lambda _: "original-anqr",
                    _PUBLIC_TRANSPORTS={"original-anqr": owner},
                    _GENERIC_ORIGINALS={"original-anqr": {"identifier": ordinary["Identifier"],"route": {"team_id": ordinary["TeamID"], "key": route_key}}},
                    verify_public_stage=validate), patch.object(subprocess, "run") as wake:
                self.watch()
            validate.assert_called_once_with("original-anqr", ordinary, self.run)
            wake.assert_called_once_with(["systemctl", "--user", "start", "--no-block",
                                          "uif-publish@UIF-9.service"], check=True)

    def test_only_bound_public_pre_stage_correction_reaches_stage_verifier(self):
        binding = {"route": {"key": "unfamiliar-ordinary", "team_id": self.item["TeamID"]}}
        run = dict(self.run, nativeClaimStage="pre-stage-correction:run-abcd")
        validate = Mock()
        watch = Mock()
        spec = {"team_id": self.item["TeamID"], "team_key": self.item["TeamKey"],
                "ordinary_watch": True, "profile": "unfamiliar"}
        enrollment = {"profiles": {"unfamiliar": {}}, "routes": {"unfamiliar-ordinary": spec}}
        values = dict(pending=lambda _: False, public_selector=lambda _: "original",
                      _GENERIC_ORIGINALS={"original": binding}, owner_route_config=lambda: enrollment,
                      verify_watch_binding=watch, verify_public_stage=validate)
        with patch.dict(self.admit.__globals__, values):
            self.assertEqual(self.admit(self.item, run), ("public", "original"))
            watch.assert_called_once_with(binding, self.item, run)
            validate.assert_called_once_with("original", self.item, run)
            validate.reset_mock()
            for stage in ("owner-correction:run-abcd", "pre-stage-correction:run-nothex"):
                with self.subTest(stage=stage), self.assertRaisesRegex(SystemExit, "successor runs"):
                    self.admit(self.item, dict(run, nativeClaimStage=stage))
            validate.assert_not_called()
            with patch.dict(spec, ordinary_watch=False):
                with self.assertRaisesRegex(SystemExit, "ordinary owner enrollment"):
                    self.admit(self.item, run)
            validate.assert_not_called()
            with patch.dict(self.admit.__globals__, public_selector=lambda _: None):
                with self.assertRaisesRegex(SystemExit, "ordinary owner enrollment"):
                    self.admit(self.item, run)
            validate.assert_not_called()
            validate.side_effect = SystemExit("invalid private failure archive")
            with self.assertRaisesRegex(SystemExit, "invalid private failure archive"):
                self.admit(self.item, run)

    def test_empty_native_kind_and_claim_stage_are_not_report_markers(self):
        stage = Mock()
        with patch.dict(self.admit.__globals__, pending=lambda _: False, public_selector=lambda _: None,
                        native_uif_stage=stage):
            for route_key in ("uif", "uif-included"):
                with self.subTest(route_key=route_key), patch.dict(
                        self.admit.__globals__, native_uif_binding=lambda *_: {"route": {"key": route_key}}):
                    self.assertEqual(self.admit(self.item, dict(self.run, Kind="", nativeClaimStage="")),
                                     (route_key, None))
        self.assertEqual(stage.call_count, 2)

    def test_periodic_wake_catches_late_second_original_without_replaying_first(self):
        first = dict(self.item, Identifier="UIF-10", ID="b" * 8 + "-aaaa-4aaa-8aaa-" + "b" * 12)
        second = dict(self.item, Identifier="UIF-11", ID="c" * 8 + "-aaaa-4aaa-8aaa-" + "c" * 12)
        first_run = dict(self.run, runID="first")
        second_run = dict(self.run, runID="second")
        snapshots = [
            ({"UIF-10": first_run}, {"first": first}),
            ({"UIF-10": first_run, "UIF-11": second_run}, {"first": dict(first, State="Done"), "second": second}),
        ]
        def latest():
            return snapshots[0][0]
        def read(_):
            rows = snapshots.pop(0)
            return {"Issues": rows[1]}
        with patch.dict(self.watch.__globals__, latest=latest, read=read, pending=lambda _: False,
                        source_watch_admission=Mock(return_value=("uif", None))), \
             patch.object(subprocess, "run") as started:
            self.watch()
            self.watch()
        self.assertEqual([call.args[0][-1] for call in started.call_args_list],
                         ["uif-publish@UIF-10.service", "uif-publish@UIF-11.service"])

    def test_owner_held_wake_requires_opt_in_and_reads_module_without_importing(self):
        globals_ = self.watch.__globals__
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launcher, module = root / "launcher", root / "fixture_owner.py"
            launcher.write_bytes(b"reviewed launcher")
            module.write_bytes(b"owner adapter bytes")
            descriptor = {"schema": "receipt/deferred-owner-held-v1", "actor": "fixture.owner",
                          "owner_adapter_sha256": hashlib.sha256(module.read_bytes()).hexdigest()}
            route = {"key": "fixture", "trusted_launcher": str(launcher), "reviewer_profile": "reviewer",
                     "public_source": True, "exact_source_paths": True, "source_paths": ["docs/a.md"],
                     "source_roots": [], "deferred_receipt_adapter": {"schema": "receipt/deferred-v2",
                     "actor": "fixture.owner", "contract_sha256": "a" * 64, "verifier_sha256": "b" * 64}}
            binding = {"route": route}
            spec = {"profile": "fixture", "reviewed_watch": "independent-source-v1",
                    "bind_launcher_config": True, "deferred_launcher_sha256": hashlib.sha256(launcher.read_bytes()).hexdigest(),
                    "reviewer_profile": "reviewer", "deferred_owner_wake": True}
            config = {"routes": {"fixture": spec}, "profiles": {"fixture": {
                "module": module.name, "module_sha256": descriptor["owner_adapter_sha256"]}}}
            with patch.dict(globals_, here=root, owner_route_config=lambda: config,
                            deferred_owner_descriptor=lambda _: descriptor):
                self.assertTrue(globals_["deferred_owner_wake_allowed"](binding))
                for name, mutate in (
                    ("missing", lambda: config["routes"]["fixture"].pop("deferred_owner_wake")),
                    ("false", lambda: config["routes"]["fixture"].update(deferred_owner_wake=False)),
                    ("module mismatch", lambda: config["profiles"]["fixture"].update(module_sha256="0" * 64)),
                ):
                    saved = json.loads(json.dumps(config))
                    with self.subTest(name=name):
                        mutate()
                        if name == "module mismatch":
                            with self.assertRaises(SystemExit):
                                globals_["deferred_owner_wake_allowed"](binding)
                        else:
                            self.assertFalse(globals_["deferred_owner_wake_allowed"](binding))
                    config.clear(); config.update(saved)

    def test_owner_held_opt_in_wakes_only_existing_unit_after_admission(self):
        binding = {"route": {"key": "fixture"}}
        admitted, gate, owner = Mock(return_value=("public", "original")), Mock(return_value=True), Mock()
        with patch.dict(self.watch.__globals__, latest=lambda: {"UIF-9": self.run},
                        read=lambda _: {"Issues": {"fixture": self.item}}, pending=lambda _: False,
                        source_watch_admission=admitted, public_selector=lambda _: "original",
                        _GENERIC_ORIGINALS={"original": binding},
                        deferred_owner_descriptor=lambda _: {"schema": "owner"},
                        deferred_owner_wake_allowed=gate, deferred_owner_module=owner), \
             patch.object(subprocess, "run") as wake:
            self.watch()
        admitted.assert_called_once_with(self.item, self.run)
        gate.assert_called_once_with(binding)
        owner.assert_not_called()
        wake.assert_called_once_with(["systemctl", "--user", "start", "--no-block",
                                      "uif-publish@UIF-9.service"], check=True)

    def test_owner_held_wake_gate_failure_never_wakes(self):
        binding = {"route": {"key": "fixture"}}
        with patch.dict(self.watch.__globals__, latest=lambda: {"UIF-9": self.run},
                        read=lambda _: {"Issues": {"fixture": self.item}}, pending=lambda _: False,
                        source_watch_admission=Mock(return_value=("public", "original")),
                        public_selector=lambda _: "original", _GENERIC_ORIGINALS={"original": binding},
                        deferred_owner_descriptor=lambda _: {"schema": "owner"},
                        deferred_owner_wake_allowed=Mock(side_effect=SystemExit("wake denied"))), \
             patch.object(subprocess, "run") as wake:
            self.watch()
        wake.assert_not_called()

    def test_owner_held_wake_config_refuses_unreviewed_route(self):
        config = self.watch.__globals__["owner_route_config"]()
        config["routes"]["anqr-general"]["deferred_owner_wake"] = True
        with patch.dict(self.watch.__globals__, read_enrollment=lambda _: config):
            with self.assertRaises(SystemExit):
                self.watch.__globals__["owner_route_config"]()

    def test_periodic_timer_reuses_only_the_existing_source_watch_service(self):
        timer = (ROOT / "units/uif-source-watch.timer").read_text()
        self.assertIn("Unit=uif-source-watch.service", timer)
        self.assertIn("OnActiveSec=15s", timer)
        self.assertIn("OnUnitInactiveSec=60s", timer)
        self.assertNotIn("--auto", timer)


class ReceiptIdentity(unittest.TestCase):
    def test_changed_receipt_cannot_replace_an_existing_pr(self):
        observe = runpy.run_path(str(ROOT / "finish-document"))["observe_publication"]
        source = observe.__globals__["index_source"]
        if not source.is_file():
            source = ROOT.parents[2] / "src/uif/evidence_index.py"
        library = runpy.run_path(str(source))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            here = root / "publish-next"
            receipts = here / "pr-receipts"
            receipts.mkdir(parents=True)
            (here / "finish-document").touch()
            storage = root / "gitflow/general-host/receipts/index-1362"
            storage.mkdir(mode=0o700, parents=True)
            scope = library["Scope"]("uif-publications", "maldous/uif", ("publish-next/pr-receipts",))
            index = library["EvidenceIndex"](storage, [scope])
            index.apply(library["Manifest"](scope.name, "b"*40, "2026-12-20T01:00:00Z",
                                             "initial", complete=True))
            issue = dict(Identifier="UIF-9", ID="11111111-1111-4111-8111-111111111111")
            receipt = dict(pr=9, issue="UIF-9", phase="after", branch=BRANCH, checks=[dict(id="CR_original", name="offline-qualification", app=15368, conclusion="SUCCESS")], base="b"*40, head="c"*40, tree="d"*40, merge=MERGE)
            saved = dict(receipt, binding=["identity", receipt["head"], BRANCH])
            scope_record = observe.__globals__["pub"]["record"]
            file = receipts / "9.json"
            file.write_text(json.dumps(saved))
            with patch.dict(observe.__globals__, here=here, pub={"RECEIPTS": receipts, "record": scope_record}), patch.object(
                    runpy, "run_path", return_value=library):
                first = observe(receipt, issue, "original", capture_checks=True)
                checks = receipts / "9.checks.json"
                self.assertEqual(json.loads(checks.read_bytes())["checks"], receipt["checks"])
                _, (check,) = index.lookup_with_status(scope.name, receipt_key="publish-next/pr-receipts/9.checks.json")
                self.assertEqual(check.sha256, hashlib.sha256(checks.read_bytes()).hexdigest())
                self.assertEqual(check.snapshot, first)
                with self.assertRaisesRegex(ValueError, "identity changed"):
                    observe(dict(receipt, checks=[dict(receipt["checks"][0], id="CR_other")]), issue, "original")
                self.assertEqual(json.loads(checks.read_bytes())["checks"], receipt["checks"])
                self.assertEqual(observe(receipt, issue, "original"), first)
                with self.assertRaisesRegex(ValueError, "identity changed"):
                    observe(receipt, issue, "unrelated")
                file.write_text(json.dumps(saved, indent=2))
                with self.assertRaisesRegex(ValueError, "identity changed"):
                    observe(receipt, issue, "original")
                self.assertEqual(index.lookup(scope.name, issue="UIF-9")[0].snapshot, first)


class SandboxIdentity(unittest.TestCase):
    def test_gateway_only_mounts_the_verified_dependency_subset(self):
        module = runpy.run_path(str(ROOT / "verify-test"))
        check = module["check"]
        with patch.dict(check.__globals__, gateway_dependencies=Mock(return_value="/qualified")), \
             patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, b"", b"")) as run:
            check(ROOT, *module["GATEWAY_SUITE"], tests=True)
            args = run.call_args.args[0]
            index = args.index("/qualified")
            self.assertEqual(args[index-1:index+2], ["--ro-bind", "/qualified", "/gateway-deps"])
            self.assertIn("--unshare-all", args)
            self.assertEqual(run.call_args.kwargs["env"]["PYTHONPATH"], "/work/src:/gateway-deps")
            for command, tests in [(module["GATEWAY_SUITE"], False),
                                   (module["GATEWAY_SUITE"] + ("other",), True)]:
                check(ROOT, *command, tests=tests)
                self.assertNotIn("/qualified", run.call_args.args[0])
                self.assertNotIn("/gateway-deps", str(run.call_args.kwargs["env"]))

    def test_gateway_dependency_custody_and_content(self):
        verify = runpy.run_path(str(ROOT / "verify-test"))["gateway_dependencies"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            lib = root / "lib.py"
            digest = hashlib.sha256((hashlib.sha256(b"test").hexdigest()+"  lib.py\n").encode()).hexdigest()
            with patch.dict(verify.__globals__, GATEWAY_LIB=root, GATEWAY_SHA256=digest):
                lib.write_bytes(b"test")
                lib.chmod(0o600)
                self.assertEqual(verify(), str(root))
                lib.chmod(0o644)
                with self.assertRaises(SystemExit):
                    verify()
                lib.chmod(0o600)
                lib.write_bytes(b"other")
                with self.assertRaises(SystemExit):
                    verify()
                lib.unlink()
                lib.symlink_to(root)
                with self.assertRaises(SystemExit):
                    verify()

    def test_account_is_synthetic_read_only_and_only_for_tests(self):
        check = runpy.run_path(str(ROOT / "verify-test"))["check"]

        def observe(args, **options):
            self.assertIn("--unshare-all", args)
            self.assertEqual(options["env"]["HOME"], "/tmp")
            if args[-1] == "python3":
                fd, = options["pass_fds"]
                self.assertEqual(args[-4:-1], ["--ro-bind-data", str(fd), "/etc/passwd"])
                self.assertEqual(os.read(fd, 4096),
                                 f"fixture:x:{os.getuid()}:{os.getgid()}::/tmp:/bin/false\n".encode("ascii"))
            else:
                self.assertEqual(options["pass_fds"], ())
                self.assertNotIn("/etc/passwd", args)
            return subprocess.CompletedProcess(args, 0, b"", b"")

        with patch.object(subprocess, "run", side_effect=observe):
            check(ROOT, "python3", tests=True)
            check(ROOT, "bandit")


class HostFeedback(unittest.TestCase):
    def test_feedback_goes_to_the_original_run_without_test_output(self):
        host = runpy.run_path(str(ROOT / "finish-document"))
        verifier = runpy.run_path(str(ROOT / "verify-test"))
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "workspaces/worktrees/UIF-9"
            session = dict(identifier="UIF-9", owner="itervox", backend="opencode",
                           status="running", steering="resume", runId="run-abcdef", id="ses_original")
            seen = dict(session, messages=[{"id": "msg-1", "status": "queued"}])
            op = Mock(side_effect=[{"sessions": [dict(session, id="")]}, {"sessions": [session]},
                                   {"message": {"id": "msg-1", "status": "queued"}},
                                   {"sessions": [session]}, {"sessions": [seen]}])
            launcher = dict(ROOT=Path(tmp), patch_scope=lambda *a, **k: ("base", "", "", "head"),
                            git=Mock(side_effect=["", "tests/test_example.py", "tree", "head"]),
                            git_bytes=Mock())
            def fail(*args):
                verifier["check"](Path(tmp), "python3", tests=True)
            verifier["verify"] = fail
            failure = subprocess.CompletedProcess([], 1, b"",
                b"FAIL: test_name (test_example.C.test_name) [field]\nPRIVATE OUTPUT")
            with patch.dict(host["feedback"].__globals__, operator=op), patch.object(
                    Path, "cwd", return_value=work), patch.object(runpy, "run_path",
                    side_effect=[launcher, verifier]), patch.object(subprocess, "run",
                    return_value=failure), patch("builtins.print"):
                host["feedback"]()
            self.assertEqual(op.call_count, 5)
            op.assert_any_call("sessions/run-abcdef/message", method="POST",
                data={"message": "Automated host check failed in run-abcdef on tree tree: test_example.C.test_name"})

    def test_feedback_includes_only_matching_test_line_and_known_category(self):
        verify = runpy.run_path(str(ROOT / "verify-test"))
        for name, suffix in ((b"test_name", " line 302 TypeError"), (b"other", "")):
            failure = subprocess.CompletedProcess([], 1, b"",
                b"ERROR: test_name (test_example.C.test_name)\nTraceback (most recent call last):\n"
                b'  File "/work/tests/private/test_example.py", line 302, in ' + name +
                b"\n    private_expression()\nTypeError: PRIVATE OUTPUT\n")
            with patch.object(subprocess, "run", return_value=failure), self.assertRaises(verify["TestFailure"]) as caught:
                verify["check"](ROOT, "python3", tests=True)
            self.assertEqual(caught.exception.code, "test_example.C.test_name" + suffix)

    def test_feedback_reports_only_the_innermost_changed_source_location(self):
        verify = runpy.run_path(str(ROOT / "verify-test"))
        failure = subprocess.CompletedProcess([], 1, b"",
            b"ERROR: test_name (test_example.C.test_name)\nTraceback (most recent call last):\n"
            b'  File "/work/tests/delivery/test_example.py", line 166, in test_name\n'
            b'  File "/work/src/uif/index.py", line 251, in _connect\n'
            b'  File "/work/src/uif/index.py", line 265, in _connect\n'
            b'  File "/work/src/uif/other.py", line 44, in hidden\n'
            b"AttributeError: PRIVATE OUTPUT\n")
        for changed, suffix in (([], ""), (["src/uif/index.py"], " at src/uif/index.py:265")):
            with patch.object(subprocess, "run", return_value=failure), self.assertRaises(verify["TestFailure"]) as caught:
                verify["check"](ROOT, "python3", tests=True, changed_python=changed)
            self.assertEqual(caught.exception.code, "test_example.C.test_name line 166 AttributeError" + suffix)


class NativeProjectRoute(unittest.TestCase):
    """Synthetic two-repository completion; never contact either destination."""

    def setUp(self):
        import copy
        self.copy = copy.deepcopy
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT)))
        self.module = runpy.run_path(str(ROOT / "finish-document"))
        self.binding = self.module["native_uif_binding"]
        self.automatic = self.module["automatic"]
        self.stage_check = self.module["native_uif_stage"]
        self.svc = root / "service"
        self.state = self.svc / "state/.itervox"
        self.registry = self.state / "repository-routes"
        self.registry.mkdir(parents=True, mode=0o700)
        self.enterContext(patch.dict(self.binding.__globals__, svc=self.svc, state=self.state))
        self.uif = dict(ID="00000000-0000-0000-0000-000000000001",
                        Identifier="UIF-9", State="In Review", ProjectSlug="21558318e036",
                        TeamKey="UIF", TeamID=self.module["UIF_TEAM"],
                        ProjectID=self.module["UIF_PROJECT"], RouteIdentityKnown=True)
        self.sibling = dict(self.uif, ID="00000000-0000-0000-0000-000000000002",
                            Identifier="UIF-10", ProjectSlug="d89f5658aa84",
                            ProjectID="e780fce4-7412-4060-90bc-68b1fc000502")
        self.uif_run = self.make_run(self.uif, "uif", "maldous/uif",
                                     self.svc / "home/.local/share/uif/local-inference/workspaces")
        self.sibling_run = self.make_run(self.sibling, "anqr", "maldous/anqr-v3", root / "anqr")
        self.write_original(self.uif, self.uif_run["repositoryRoute"])
        self.write_original(self.sibling, self.sibling_run["repositoryRoute"])
        self.stage = Path(self.uif_run["repositoryRoute"]["route"]["staging_url"])
        self.stage.mkdir(parents=True,mode=0o700)
        self.stage.chmod(0o700)
        self.work = root/"source"
        def git(*args):
            return native("git","-c","user.name=Test","-c","user.email=test@example.invalid", *args,
                          env={"PATH":"/usr/bin:/bin","GIT_CONFIG_GLOBAL":"/dev/null",
                               "GIT_CONFIG_NOSYSTEM":"1","GIT_ALLOW_PROTOCOL":"file"}).decode().strip()
        self.git = git
        git("init","--bare",str(self.stage))
        git("init","-b","develop",str(self.work))
        (self.work/"file").write_text("one")
        git("-C",str(self.work),"add","file")
        git("-C",str(self.work),"commit","-m","base")
        base=git("-C",str(self.work),"rev-parse","HEAD")
        branch=self.uif_run["branchName"]
        git("-C",str(self.work),"switch","-c",branch)
        (self.work/"file").write_text("two")
        git("-C",str(self.work),"commit","-am","candidate")
        head=git("-C",str(self.work),"rev-parse","HEAD")
        tree=git("-C",str(self.work),"rev-parse","HEAD^{tree}")
        git("-C",str(self.work),"push",str(self.stage),branch)
        self.intent=dict(issue_id=self.uif["ID"],identifier=self.uif["Identifier"],route_key="uif",
                    repository="https://github.com/maldous/uif.git",stage=str(self.stage),branch=branch,
                    run_id=self.uif_run["runID"],head=head,base=base,tree=tree,
                    handoff_sha256=hashlib.sha256(b"synthetic handoff").hexdigest())
        self.uif_run["publicationPending"]=self.copy(self.intent)
        receipt_key=hashlib.sha256((self.uif["ID"]+"\0"+self.uif_run["runID"]).encode()).hexdigest()
        self.handoff_path=self.registry/("handoff-"+receipt_key+".json")
        self.handoff=dict(issue_id=self.uif["ID"],run_id=self.uif_run["runID"],sha256=self.intent["handoff_sha256"],contents=base64.b64encode(b"synthetic handoff").decode())
        self.handoff_path.write_text(json.dumps(self.handoff))
        self.handoff_path.chmod(0o600)
        self.intent_path = self.registry/("stage-"+hashlib.sha256(self.uif["ID"].encode()).hexdigest()+".json")
        self.write_intent(self.intent)

    def path(self,item):
        return self.registry / ("route-" + hashlib.sha256(item["ID"].encode()).hexdigest() + ".json")

    def make_run(self,item,key,repo,root):
        branch="feature/"+item["Identifier"].lower()+"-test"
        stage=self.svc/"home/.local/share/uif/local-inference/outgoing.git" if key=="uif" else root/"outgoing.git"
        return dict(Identifier=item["Identifier"], runID="run-abc", Status="succeeded",branchName=branch,
                    repositoryRoute={"issue_id":item["ID"],"identifier":item["Identifier"],"branch_name":branch,
                        "route":{"key":key,"team_id":item["TeamID"],"project_id":item["ProjectID"],
                                 "clone_url":"https://github.com/"+repo+".git",
                                 "base_branch":"develop","root":str(root.resolve()),"staging_url":str(stage)}})

    def write_original(self,item,binding):
        p=self.path(item)
        p.write_text(json.dumps(binding))
        p.chmod(0o600)

    def write_intent(self, value):
        self.intent_path.write_text(json.dumps(value))
        self.intent_path.chmod(0o600)

    def test_included_source_uses_its_own_stage_and_original(self):
        storage = self.stage.parent / "project-routes/uif-included"
        storage.mkdir(mode=0o700, parents=True)
        stage = storage / "outgoing.git"
        self.stage.rename(stage)
        binding = self.uif_run["repositoryRoute"]
        route = binding["route"]
        old = self.copy(route)
        route.update(key="uif-included", root=str(storage/"workspaces"), staging_url=str(stage))
        self.write_original(self.uif, binding)
        intent = dict(self.intent, route_key=route["key"], stage=str(stage))
        self.write_intent(intent)
        self.uif_run["publicationPending"] = intent
        verified = self.binding(self.uif, self.uif_run)
        staged = self.stage_check(self.uif, self.uif_run, verified)
        self.assertEqual(self.module["native_stage_path"](staged), stage)
        with patch.dict(self.binding.__globals__, pending=lambda _: False):
            self.assertEqual(self.module["source_watch_admission"](self.uif, dict(self.uif_run, Kind="")), ("uif-included", None))
        with self.assertRaises(SystemExit):
            self.module["native_stage_path"](None)
        for field in ("key", "root", "staging_url"):
            with self.subTest(field=field), patch.dict(route, {field:old[field]}):
                self.write_original(self.uif, binding)
                with self.assertRaises(SystemExit):
                    self.binding(self.uif, self.uif_run)
        self.write_original(self.uif, binding)
        moved = storage.with_name("alias")
        storage.rename(moved)
        storage.symlink_to(moved)
        with self.assertRaisesRegex(SystemExit, "native route storage differs"):
            self.binding(self.uif, self.uif_run)

    def test_unrecognized_route_cannot_inherit_legacy_storage(self):
        binding = self.uif_run["repositoryRoute"]
        for key in ("unknown", "anqr-general", "", None):
            with self.subTest(key=key):
                binding["route"]["key"] = key
                self.write_original(self.uif, binding)
                with self.assertRaises(SystemExit):
                    self.binding(self.uif, self.uif_run)
                with self.assertRaises(SystemExit):
                    self.module["native_stage_path"]({"route_key":key})

    def test_native_stage_exact_original_or_no_effect(self):
        binding=self.binding(self.uif,self.uif_run)
        self.assertEqual(self.stage_check(self.uif,self.uif_run,binding),self.intent)
        for key,value in self.intent.items():
            changed=dict(self.intent,**{key:value+"-other"})
            self.write_intent(changed)
            with self.subTest(key=key),self.assertRaisesRegex(SystemExit,"completion differs from original staging intent"):
                self.stage_check(self.uif,self.uif_run,binding)
        self.intent_path.unlink()
        with self.assertRaisesRegex(SystemExit,"original record unavailable"):
            self.stage_check(self.uif,self.uif_run,binding)

    def test_routed_feedback_uses_exact_reviewed_launcher_not_untrusted_source(self):
        work=self.svc/"home/.local/share/uif/local-inference/workspaces/worktrees"/self.uif["Identifier"]
        # Source-only report transport must not broaden the ordinary feedback
        # allowlist. Use the exact retained protected ordinary launcher.
        launcher=self.work.parent/"reviewed-ordinary-opencode"
        old=subprocess.check_output(["git","--no-replace-objects","-C",str(ROOT.parents[2]),"show",
              "fdd5477fa1e14c48b2d8c34421e3abd73b844efd:tools/delivery/local/opencode"],
              env={"PATH":"/usr/bin:/bin","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null"},timeout=5)
        self.assertEqual(hashlib.sha256(old).hexdigest(),"f09fa8db9f35255b6be315311eb2245ba1122aebd66dee83bc313a096d67a6a8")
        launcher.write_bytes(old);launcher.chmod(0o700)
        self.uif_run["repositoryRoute"]["route"]["trusted_launcher"]=str(launcher.resolve())
        self.write_original(self.uif,self.uif_run["repositoryRoute"])
        host=self.module["feedback_launcher"]
        env=dict(ITERVOX_ROUTE_KEY="uif",ITERVOX_ROUTE_ISSUE_ID=self.uif["ID"],
                 ITERVOX_ROUTE_BRANCH=self.uif_run["branchName"],
                 ITERVOX_ROUTE_ROOT=self.uif_run["repositoryRoute"]["route"]["root"],
                 ITERVOX_ROUTE_TEAM_ID=self.uif["TeamID"],ITERVOX_ROUTE_PROJECT_ID=self.uif["ProjectID"],
                 ITERVOX_ROUTE_REPOSITORY=self.uif_run["repositoryRoute"]["route"]["clone_url"])
        with patch.dict(os.environ,env,clear=True),patch.dict(host.__globals__,read=lambda _:{"Issues":{self.uif["ID"]:self.uif}}):
            self.assertIn("patch_scope",host(work))
            report_launcher=self.work.parent/"historical-report-opencode"
            report_raw=subprocess.check_output(["git","--no-replace-objects","-C",str(ROOT.parents[2]),"show",
                "f4070b88b06852d83f0b6e27f423d62029600842:tools/delivery/local/opencode"],timeout=5)
            self.assertEqual(hashlib.sha256(report_raw).hexdigest(),"364978f9c8247e6851abfc42d636080b0031e1fa953f7b78cff0eb03e607d803")
            report_launcher.write_bytes(report_raw);report_launcher.chmod(0o700)
            prior_report=self.work.parent/"prior-report-opencode"
            prior_raw=subprocess.check_output(["git","--no-replace-objects","-C",str(ROOT.parents[2]),"show",
                "4d3dc286fc87a1d92e19b889ce919fcbaf89b6d9:tools/delivery/local/opencode"],timeout=5)
            self.assertEqual(hashlib.sha256(prior_raw).hexdigest(),"fb0a4fe815aa1b57ab9991a6e87184bd411c906eeb29c3abfd834ed4f6aa9d53")
            prior_report.write_bytes(prior_raw);prior_report.chmod(0o700)
            cloud_v2_launcher=(ROOT.parent/"local/cloud-report-author-terminal-opencode").resolve()
            self.assertEqual(hashlib.sha256(cloud_v2_launcher.read_bytes()).hexdigest(),"1c47dadefb035835a4bde81cd07ac8f4c1cbcf7cae47e65e0cdf57a1e9a45bd3")
            for candidate in (prior_report,report_launcher,(ROOT.parent/"local/opencode").resolve(),cloud_v2_launcher):
                self.uif_run["repositoryRoute"]["route"]["trusted_launcher"]=str(candidate)
                self.write_original(self.uif,self.uif_run["repositoryRoute"])
                with self.assertRaisesRegex(SystemExit,"not reviewed source"):
                    host(work)
            self.uif_run["repositoryRoute"]["route"]["trusted_launcher"]=str(self.work/"file")
            self.write_original(self.uif,self.uif_run["repositoryRoute"])
            with self.assertRaisesRegex(SystemExit,"not reviewed source"):
                host(work)

    def native_completed_launch(self):
        run=self.uif_run
        launch=dict(profile="pool-a",backend="opencode",pool="pool-free",host="",
                    command_sha256="a"*64,session="ses_original",run_id=run["runID"])
        run["repositoryRoute"]["native_launch"]=launch
        run.update(nativeOriginalRunID=run["runID"],nativeProviderProfile="pool-a",
                   profileName="pool-a",Backend="opencode",pool="pool-free",WorkerHost="",
                   agentSessionID="ses_original",nativeExitSessionID="ses_original")
        self.write_original(self.uif,run["repositoryRoute"])
        return launch

    def test_native_provider_original_matches_actual_completion_and_later_stage_append(self):
        launch=self.native_completed_launch()
        pinned=self.copy(self.uif_run["repositoryRoute"])
        pinned["native_stages"]={"review-1":dict(launch,stage="review-1",run_id="run-def",
                                                    profile="pool-b",session="ses_review")}
        self.write_original(self.uif,pinned)
        self.assertEqual(self.binding(self.uif,self.uif_run),pinned)

    def test_native_stage_session_may_fill_once_but_not_replace_original(self):
        launch=self.native_completed_launch()
        prior=dict(launch,stage="review-1",run_id="run-def",profile="pool-b")
        del prior["session"]
        self.uif_run["repositoryRoute"]["native_stages"]={"review-1":prior}
        pinned=self.copy(self.uif_run["repositoryRoute"])
        pinned["native_stages"]["review-1"]["session"]="ses_review"
        self.write_original(self.uif,pinned)
        self.assertEqual(self.binding(self.uif,self.uif_run),pinned)
        self.uif_run["repositoryRoute"]["native_stages"]["review-1"]["session"]="ses_previous"
        with self.assertRaisesRegex(SystemExit,"original stage history"):
            self.binding(self.uif,self.uif_run)

    def test_native_provider_stale_session_or_unknown_original_refused(self):
        launch=self.native_completed_launch()
        for field,value in (("agentSessionID","ses_wrong"),("nativeExitSessionID","ses_wrong"),("nativeSessionMismatch",True),("nativeOriginalRunID","run-def"),
                            ("nativeProviderProfile","other"),("Backend","codex"),("pool","other"),
                            ("runID","run-def"),("nativeClaimStage","review-1")):
            with self.subTest(field=field),self.assertRaisesRegex(SystemExit,"native"):
                self.binding(self.uif,dict(self.uif_run,**{field:value}))
        changed=self.copy(self.uif_run)
        del changed["repositoryRoute"]["native_launch"]
        with self.assertRaisesRegex(SystemExit,"original route"):
            self.binding(self.uif,changed)

    def test_native_explicit_resume_keeps_original_actual_session(self):
        self.native_completed_launch()
        resumed=dict(self.uif_run,runID="run-def",nativeResumed=True)
        self.assertEqual(self.binding(self.uif,resumed),self.uif_run["repositoryRoute"])
        with self.assertRaisesRegex(SystemExit,"provider/session"):
            self.binding(self.uif,dict(resumed,agentSessionID="ses_wrong"))

    def verified_unsent_fixture(self):
        launch=self.native_completed_launch()
        old=self.copy(self.uif_run)
        old["repositoryRoute"]["native_launch"].pop("session")
        for k in ("agentSessionID","nativeExitSessionID","publicationPending"):
            old.pop(k,None)
        old.update(Status="failed",TurnCount=0,TotalTokens=0,InputTokens=0,OutputTokens=0)
        self.uif_run.update(runID="run-def",nativeVerifiedUnsent=True)
        key=hashlib.sha256(self.uif["ID"].encode()).hexdigest()
        proof=self.registry/("pre-model-unsent-evidence-"+key+".txt")
        receipt=self.registry/("pre-model-unsent-"+key+".json")
        consumed=self.registry/("pre-model-unsent-consumed-"+key+".json")
        data=b"exact original trusted native pre-model evidence"
        record=dict(issue_id=self.uif["ID"],run_id=launch["run_id"],command_sha256=launch["command_sha256"],
                    launcher_sha256="b"*64,model_config_sha256="c"*64,head="d"*40,
                    reason="trusted-launcher-pre-model-asset-check-refused",
                    evidence_sha256=hashlib.sha256(data).hexdigest())
        history=self.svc/"logs/history.json"
        history.parent.mkdir()
        def write(path,value):
            path.write_text(json.dumps(value))
            path.chmod(0o600)
        proof.write_bytes(data);proof.chmod(0o600)
        write(receipt,record)
        write(consumed,dict(record,continuation_run_id=self.uif_run["runID"]))
        write(history,[old,self.uif_run])
        return old,record,proof,receipt,consumed,history,write

    def test_native_verified_unsent_matches_exact_original_and_one_continuation(self):
        self.verified_unsent_fixture()
        self.assertEqual(self.binding(self.uif,self.uif_run),self.uif_run["repositoryRoute"])

    def test_native_verified_unsent_refuses_wrong_lineage_or_spoofed_resume(self):
        old,record,proof,receipt,consumed,history,write=self.verified_unsent_fixture()
        for changes in (dict(nativeVerifiedUnsent=False),dict(nativeVerifiedUnsent="true"),
                        dict(nativeResumed=True),dict(runID="run-bad"),
                        dict(nativeOriginalRunID="run-other"),dict(agentSessionID="ses_wrong")):
            with self.subTest(changes=changes),self.assertRaisesRegex(SystemExit,"native"):
                self.binding(self.uif,dict(self.uif_run,**changes))
        for changes in (dict(TurnCount=1),dict(Status="succeeded"),dict(agentSessionID="ses_old"),
                        dict(publicationPending={"head":"unknown"}),dict(NativeExitSessionID="ses_bad")):
            # nativeExitSessionID is the retained JSON field name.
            if "NativeExitSessionID" in changes:
                changes={"nativeExitSessionID":changes["NativeExitSessionID"]}
            write(history,[dict(old,**changes),self.uif_run])
            with self.subTest(changes=changes),self.assertRaisesRegex(SystemExit,"native"):
                self.binding(self.uif,self.uif_run)
        write(history,[old,old,self.uif_run])
        with self.assertRaisesRegex(SystemExit,"historical original"):
            self.binding(self.uif,self.uif_run)
        write(history,[old,self.uif_run])
        write(consumed,dict(record,continuation_run_id="run-abc"))
        with self.assertRaisesRegex(SystemExit,"receipt"):
            self.binding(self.uif,self.uif_run)
        write(consumed,dict(record,continuation_run_id=self.uif_run["runID"]))
        proof.write_bytes(b"changed")
        with self.assertRaisesRegex(SystemExit,"source evidence"):
            self.binding(self.uif,self.uif_run)
        consumed.unlink()
        with self.assertRaisesRegex(SystemExit,"record unavailable"):
            self.binding(self.uif,self.uif_run)

    def test_native_handoff_bytes_and_history_must_match(self):
        binding=self.binding(self.uif,self.uif_run)
        for change in (dict(contents=base64.b64encode(b"changed").decode()),dict(run_id="run-bad"),dict(sha256="f"*64)):
            self.handoff_path.write_text(json.dumps(dict(self.handoff,**change)))
            with self.subTest(change=change),self.assertRaisesRegex(SystemExit,"handoff"):
                self.stage_check(self.uif,self.uif_run,binding)
        self.handoff_path.unlink()
        with self.assertRaisesRegex(SystemExit,"original record unavailable"):
            self.stage_check(self.uif,self.uif_run,binding)

    def test_native_stage_legacy_matching_ref_never_adopted(self):
        binding=self.binding(self.uif,self.uif_run)
        self.intent_path.unlink()
        with self.assertRaisesRegex(SystemExit,"original record unavailable"):
            self.stage_check(self.uif,self.uif_run,binding)

    def test_native_stage_ref_changed_cannot_publish(self):
        binding=self.binding(self.uif,self.uif_run)
        self.git("-C",str(self.work),"commit","--allow-empty","-m","third")
        self.git("-C",str(self.work),"push",str(self.stage),self.uif_run["branchName"])
        with self.assertRaisesRegex(SystemExit,"stage differs from original intent"):
            self.stage_check(self.uif,self.uif_run,binding)

    def test_read_native_original_matches_fixed_uif_scope(self):
        self.assertEqual(self.binding(self.uif,self.uif_run),self.uif_run["repositoryRoute"])

    def test_native_v3_exact_issue_selector_is_pinned_to_original_uuid(self):
        self.uif_run["repositoryRoute"]["route"]["issue_ids"] = [self.uif["ID"]]
        self.write_original(self.uif,self.uif_run["repositoryRoute"])
        self.assertEqual(self.binding(self.uif,self.uif_run),self.uif_run["repositoryRoute"])
        for selectors in ([self.sibling["ID"]], [self.uif["ID"], self.sibling["ID"]], self.uif["ID"], None):
            self.uif_run["repositoryRoute"]["route"]["issue_ids"] = selectors
            self.write_original(self.uif,self.uif_run["repositoryRoute"])
            with self.assertRaisesRegex(SystemExit,"not the enrolled UIF destination"):
                self.binding(self.uif,self.uif_run)

    def test_wake_only_the_enrolled_uif_project_from_shared_scheduler_history(self):
        runs={r["Identifier"]:r for r in (self.uif_run,self.sibling_run)}
        items={i["ID"]:i for i in (self.uif,self.sibling)}
        self.assertEqual(self.stage_check(self.uif,self.uif_run,self.binding(self.uif,self.uif_run)),self.intent)
        with patch.dict(self.automatic.__globals__,latest=lambda:runs,
                        read=lambda _ : {"Issues":items},pending=lambda _:False,
                        native_uif_stage=lambda item,run,binding:self.intent), \
             patch.object(subprocess,"run") as wake:
            self.automatic()
        wake.assert_called_once_with(["systemctl","--user","start","--no-block",
                                       "uif-publish@UIF-9.service"],check=True)

    def test_sibling_cannot_be_substituted_even_if_persisted_and_native(self):
        with self.assertRaisesRegex(SystemExit,"native item route is not enrolled"):
            self.binding(self.sibling,self.sibling_run)
        impostor=self.copy(self.sibling_run)
        impostor["Identifier"]=self.uif["Identifier"]
        impostor["repositoryRoute"]["issue_id"]=self.uif["ID"]
        impostor["repositoryRoute"]["identifier"]=self.uif["Identifier"]
        impostor["branchName"]=self.uif_run["branchName"]
        impostor["repositoryRoute"]["branch_name"]=self.uif_run["branchName"]
        self.write_original(self.uif,impostor["repositoryRoute"])
        with self.assertRaisesRegex(SystemExit,"native route is not enrolled"):
            self.binding(self.uif,impostor)

    def test_original_route_drift_is_not_a_new_publication(self):
        for field,mutant in (("clone_url","https://github.com/maldous/anqr-v3.git"),
                             ("project_id",self.sibling["ProjectID"]),
                             ("base_branch","main"),("root",str(self.svc / "another")),
                             ("key","another"),("team_id","a" * 36)):
            with self.subTest(field=field):
                changed=self.copy(self.uif_run)
                changed["repositoryRoute"]["route"][field]=mutant
                with self.assertRaisesRegex(SystemExit,"differs from original route"):
                    self.binding(self.uif,changed)
                # Even a self-consistent record cannot repurpose the existing
                # UIF publisher to a different destination or workspace.
                if field!="key":
                    self.write_original(self.uif,changed["repositoryRoute"])
                    with self.assertRaisesRegex(SystemExit,"not the enrolled UIF destination"):
                        self.binding(self.uif,changed)
                    self.write_original(self.uif,self.uif_run["repositoryRoute"])

    def test_existing_unrouted_history_and_original_loss_are_distinct(self):
        legacy={k:v for k,v in self.uif_run.items() if k not in {"repositoryRoute","publicationPending"}}
        with self.assertRaisesRegex(SystemExit,"differs from original route"):
            self.binding(self.uif,legacy)
        self.path(self.uif).unlink()
        self.intent_path.unlink()
        self.assertIsNone(self.binding(self.uif,legacy))
        with self.assertRaisesRegex(SystemExit,"original route record unavailable"):
            self.binding(self.uif,self.uif_run)

    def test_worker_writable_or_aliased_route_record_refused(self):
        path=self.path(self.uif)
        path.chmod(0o644)
        with self.assertRaisesRegex(SystemExit,"record not private"):
            self.binding(self.uif,self.uif_run)
        path.chmod(0o600)
        backed=path.with_suffix(".backup")
        path.rename(backed)
        path.symlink_to(backed)
        with self.assertRaises(OSError):
            self.binding(self.uif,self.uif_run)

    def exact_uif_generation_fixture(self):
        """Create a disposable exact-owner, three-file source generation."""
        storage=self.svc/"home/.local/share/uif/local-inference/project-routes/uif-exact-owner"
        storage.mkdir(parents=True,mode=0o700);storage.chmod(0o700)
        stage=storage/"outgoing.git";self.stage.rename(stage)
        root=storage/"workspaces";root.mkdir(mode=0o700)
        paths=["docs/exact.md","src/uif/exact.py","tests/test_exact.py"]
        # The exact delta guard permits added files only below parents that
        # already existed in the pinned base tree.
        for parent in ("docs","src/uif","tests"):
            marker=self.work/parent/".keep";marker.parent.mkdir(parents=True,exist_ok=True);marker.write_text("base\n")
        self.git("-C",str(self.work),"add","docs/.keep","src/uif/.keep","tests/.keep")
        self.git("-C",str(self.work),"commit","-m","exact owner tracked parents")
        for relative,contents in zip(paths,("documentation\n","VALUE = 1\n","def test_exact(): pass\n")):
            target=self.work/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_text(contents)
        self.git("-C",str(self.work),"add",*paths)
        self.git("-C",str(self.work),"commit","-m","exact owner multi-file candidate")
        head=self.git("-C",str(self.work),"rev-parse","HEAD")
        base=self.git("-C",str(self.work),"rev-parse","HEAD^")
        tree=self.git("-C",str(self.work),"rev-parse","HEAD^{tree}")
        self.git("-C",str(self.work),"push","--force",str(stage),self.uif_run["branchName"])

        # Real reviewed launcher bytes; all companions are private fixture data.
        transport=storage/"transport";(transport/"create-only").mkdir(parents=True)
        source = ROOT.parent / "local"
        original_launcher = subprocess.check_output([
            "git", "--no-replace-objects", "-C", str(ROOT.parents[2]), "show",
            "0e2f842a21e95774117c3f1cafeb2590d14b3af8:tools/delivery/local/opencode",
        ], timeout=5)
        for relative in ("opencode", "local-provider.json", "entry", "create-only/server.js"):
            target = transport / relative
            data = original_launcher if relative == "opencode" else (source / relative).read_bytes()
            target.write_bytes(data)
            target.chmod(0o700 if relative in ("opencode", "entry") else 0o600)
        policy_route=dict(ordinary_public=True,team=self.module["UIF_TEAM"],project=self.module["UIF_PROJECT"],
            repository="https://github.com/maldous/uif.git",base="develop",root=str(root),staging=str(stage),
            source_owner_id=self.module["exact_enrollment"]("uif-exact-owner")["source_owner_id"],source_registry_root=str(self.registry),
            source_explicit_repository=False,reviewer_profile="",source_paths=[],source_roots=self.module["exact_enrollment"]("uif-exact-owner")["exact_roots"],editable_roots=[],issue_scopes={})
        policy=transport/"native-launcher-routes.json"
        policy.write_text(json.dumps({"asset_root":str(storage),"routes":{"uif-exact-owner":policy_route}},sort_keys=True));policy.chmod(0o600)
        config,_=self.module["evidence_transport_config"](transport/"opencode")
        self.assertEqual(hashlib.sha256((transport/"opencode").read_bytes()).hexdigest(),self.module["ORDINARY_HANDOFF_LAUNCHER_SHA256"])

        binding=self.uif_run["repositoryRoute"]
        binding["route"].update(key="uif-exact-owner",root=str(root),staging_url=str(stage),
            trusted_launcher=str((transport/"opencode").resolve()),source_owner_id=self.module["exact_enrollment"]("uif-exact-owner")["source_owner_id"],
            source_roots=self.module["exact_enrollment"]("uif-exact-owner")["exact_roots"])
        binding["route"].pop("source_paths",None)  # omitted is intentional; policy must pin [].
        self.uif["Description"]=("Delivery mode: implementation\nRequested tracked files: "
                                 "docs/exact.md, src/uif/exact.py, tests/test_exact.py")
        binding["source_authority"]=dict(owner_id=self.module["exact_enrollment"]("uif-exact-owner")["source_owner_id"],issue_id=self.uif["ID"],
            team_id=self.uif["TeamID"],project_id=self.uif["ProjectID"],repository="https://github.com/maldous/uif.git",
            public=True,ordinary_source=True,description_sha256=hashlib.sha256(self.uif["Description"].encode()).hexdigest(),paths=paths)
        # Reuse the native completion fixture so the pinned launch and run
        # identity have already passed the normal original-session checks.
        # In particular this ordinary source completion has no claim stage.
        launch=self.native_completed_launch()
        self.assertNotIn("nativeClaimStage",self.uif_run)
        self.intent.update(route_key="uif-exact-owner",stage=str(stage),head=head,base=base,tree=tree)
        self.uif_run["publicationPending"]=self.copy(self.intent)
        self.write_original(self.uif,binding);self.write_intent(self.intent)
        receipt=dict(issue_id=self.uif["ID"],run_id=self.uif_run["runID"],role_original_run=self.uif_run["runID"],
            role="edit",stage="",role_profile=launch["profile"],phase="finished",exit=0,turn=1,
            stream_sha256="d"*64,launcher_sha256=self.module["ORDINARY_HANDOFF_LAUNCHER_SHA256"],config_sha256=config)
        model=self.registry/("model-turn-"+hashlib.sha256(self.uif["ID"].encode()).hexdigest()+"-exact.json")
        model.write_text(json.dumps(receipt,sort_keys=True));model.chmod(0o600)
        return binding,model,receipt,policy

    def test_exact_uif_generation_requires_matching_multifile_model_receipt(self):
        binding,model,receipt,_=self.exact_uif_generation_fixture()
        verified=self.binding(self.uif,self.uif_run)
        self.assertEqual(verified,binding)
        self.assertIsNone(self.module["exact_uif_generation"](verified,self.uif_run))
        for field,value in (("run_id","run-other"),("role","review"),("launcher_sha256","e"*64),("config_sha256","f"*64)):
            model.write_text(json.dumps(dict(receipt,**{field:value}),sort_keys=True));model.chmod(0o600)
            with self.subTest(receipt_field=field),self.assertRaisesRegex(SystemExit,"model receipt"):
                self.module["exact_uif_generation"](verified,self.uif_run)
        model.write_text(json.dumps(receipt,sort_keys=True));model.chmod(0o600)
        self.assertEqual(self.stage_check(self.uif,self.uif_run,verified),self.intent)
        # An otherwise self-consistent later intent cannot add an unowned file.
        (self.work/"README.md").write_text("outside exact authority\n")
        self.git("-C",str(self.work),"add","README.md")
        self.git("-C",str(self.work),"commit","-m","outside exact authority")
        self.git("-C",str(self.work),"push","--force",self.intent["stage"],self.uif_run["branchName"])
        rejected=dict(self.intent,base=self.git("-C",str(self.work),"rev-parse","HEAD^"),head=self.git("-C",str(self.work),"rev-parse","HEAD"),
                      tree=self.git("-C",str(self.work),"rev-parse","HEAD^{tree}"))
        self.uif_run["publicationPending"]=rejected;self.write_intent(rejected)
        with self.assertRaisesRegex(SystemExit,"exact UIF staged path outside authority"):
            self.stage_check(self.uif,self.uif_run,verified)

    def test_exact_uif_forbids_directory_grants_and_nonregular_changes(self):
        binding,model,receipt,_=self.exact_uif_generation_fixture()
        generation=self.module["exact_uif_generation"]
        delta=self.module["exact_uif_delta"]
        auth=binding["source_authority"]
        for invalid in ({"roots":[]},{"paths":[]},{"paths":["docs/.hidden"]},
                        {"paths":["docs/credentials.json"]},{"paths":["tests/example.py"]*2}):
            with self.subTest(invalid=invalid),self.assertRaises(SystemExit):
                generation(dict(binding,source_authority=dict(auth,**invalid)),self.uif_run)
        with self.assertRaisesRegex(SystemExit,"requested scope"):
            delta(dict(self.uif,Description=self.uif["Description"]+" changed"),binding,None,"base","head")
        for old,new,status,parent in (("100644","000000","D","tree"),("100644","100755","M","tree"),
                                      ("000000","120000","A","tree"),("000000","100755","A","tree"),
                                      ("000000","100644","A","blob")):
            def git(*args):
                if args[0]=="cat-file":
                    return parent
                self.assertIn("--no-renames",args)
                return f":{old} {new} old new {status}\0docs/exact.md\0"
            with self.subTest(old=old,new=new,parent=parent),self.assertRaisesRegex(SystemExit,"staged operation"):
                delta(self.uif,binding,git,"base","head")
        other=model.with_name(model.stem+"-second.json")
        other.write_text(json.dumps(dict(receipt,turn=2,config_sha256="0"*64)))
        other.chmod(0o600)
        with self.assertRaisesRegex(SystemExit,"model receipt"):
            generation(binding,self.uif_run)

    def test_exact_uif_generation_refuses_unexpected_scope_roots_digest_and_policy(self):
        binding,_,_,policy=self.exact_uif_generation_fixture()
        for authority in (dict(binding["source_authority"],paths=["docs/exact.md","README.md"]),
                          dict(binding["source_authority"],roots=["docs"]),
                          dict(binding["source_authority"],owner_id="other")):
            changed=self.copy(binding);changed["source_authority"]=authority
            with self.subTest(authority=authority),self.assertRaisesRegex(SystemExit,"exact UIF source authority"):
                self.module["exact_uif_generation"](changed,self.uif_run)
        launcher=Path(binding["route"]["trusted_launcher"]);raw=launcher.read_bytes()
        launcher.write_bytes(raw+b"# drift\n");launcher.chmod(0o700)
        with self.assertRaisesRegex(SystemExit,"exact UIF launcher generation"):
            self.module["exact_uif_generation"](binding,self.uif_run)
        launcher.write_bytes(raw);launcher.chmod(0o700)
        saved=policy.read_text();changed=json.loads(saved)
        changed["routes"]["uif-exact-owner"]["source_paths"]=["docs/exact.md"]
        policy.write_text(json.dumps(changed,sort_keys=True));policy.chmod(0o600)
        with self.assertRaisesRegex(SystemExit,"exact UIF launcher policy"):
            self.module["exact_uif_generation"](binding,self.uif_run)

    def test_exact_uif_generation_leaves_legacy_497_route_unchanged(self):
        binding=self.binding(self.uif,self.uif_run)
        self.assertEqual(binding["route"]["key"],"uif")
        self.assertIsNone(self.module["exact_uif_generation"](binding,self.uif_run))
        self.assertEqual(self.stage_check(self.uif,self.uif_run,binding),self.intent)

    def test_blank_cache_uif_exact_slug_retains_existing_original(self):
        original=self.binding(self.uif,self.uif_run)
        self.assertEqual(self.binding(dict(self.uif,ProjectID=""),self.uif_run),original)
        for change in (dict(ProjectID=None),dict(ProjectID="wrong"),dict(ProjectID="",ProjectSlug="wrong")):
            with self.assertRaises(SystemExit):self.binding(dict(self.uif,**change),self.uif_run)

    def test_tracker_scope_change_prevents_actuation(self):
        for change in (dict(ProjectID=self.sibling["ProjectID"]),dict(RouteIdentityKnown=False),
                       dict(TeamID="other")):
            with self.subTest(change=change), self.assertRaisesRegex(SystemExit,"native item route is not enrolled|native route is not the enrolled UIF destination"):
                self.binding(dict(self.uif,**change),self.uif_run)


class ExactOwnerPublication(unittest.TestCase):
    def test_assignee_requires_same_verified_native_scope(self):
        mod = runpy.run_path(str(ROOT / "finish-document"))
        check = mod["public_assignee_ok"]
        owner = mod["exact_enrollment"]("uif-exact-owner")["source_owner_id"]
        repo = "https://github.com/maldous/uif.git"
        ids = dict(team_id=mod["UIF_TEAM"], project_id=mod["UIF_PROJECT"])
        native = dict(key="uif-exact-owner", source_owner_id=owner,
                      clone_url=repo, base_branch="develop", **ids)
        auth = dict(owner_id=owner, issue_id="original", repository=repo,
                    ordinary_source=True, public=True, paths=[DOC],
                    description_sha256=hashlib.sha256(DOC.encode()).hexdigest(), **ids)
        binding = dict(route=native, issue_id="original", source_authority=auth)
        issue = dict(id="original", assignee=dict(id=owner), creator=dict(id=owner),
                     description=DOC)
        self.assertTrue(check(None, issue, owner, binding=binding))
        self.assertFalse(check(None, issue, owner))
        self.assertTrue(check(None, dict(issue, assignee=None), owner))
        for changed in (dict(id="other"), dict(description="changed"), dict(assignee=None),
                        dict(assignee=dict(id="other")), dict(creator=dict(id="other"))):
            self.assertFalse(check(None, dict(issue, **changed), owner, binding=binding))
        self.assertFalse(check(None, issue, "other", binding=binding))
        self.assertFalse(check("cloud", issue, owner, binding=binding))
        for changed in (dict(owner_id="other"), dict(issue_id="other"), dict(team_id="other"),
                        dict(project_id="other"), dict(evidence_only=True), dict(paths=[])):
            self.assertFalse(check(None, issue, owner,
                                   binding=dict(binding, source_authority=dict(auth, **changed))))
        for key in ("uif", "uif-included", "cloud-included"):
            self.assertFalse(check(None, issue, owner, binding=dict(binding, route=dict(native, key=key))))
