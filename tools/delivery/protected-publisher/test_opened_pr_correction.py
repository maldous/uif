import base64
import copy
import hashlib
import json
import pathlib
import runpy
import sys
import tempfile
import threading
import unittest


HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import custody_receiver as CUSTODY
import opened_pr_correction as MODULE

FINISH = runpy.run_path(str(HERE / "finish-document"), run_name="finish_document_test")

Authority = CUSTODY.Authority
Receiver = CUSTODY.Receiver
CustodyError = CUSTODY.CustodyError
OriginalPublication = MODULE.OriginalPublication
CorrectionCandidate = MODULE.CorrectionCandidate
OpenedPRCorrection = MODULE.OpenedPRCorrection
append_once = MODULE.append_once
qualify_blocked_review = MODULE.qualify_blocked_review
qualify_approved_correction = MODULE.qualify_approved_correction
observe_original_publication = MODULE.observe_original_publication


class FakeForge:
    def __init__(self, proof, root, *, lose_reply=False):
        self.proof = proof
        old = proof.original
        self.pr = {"repository": old.repository, "node": old.pr_node,
                   "number": old.pr_number, "owner": old.owner,
                   "branch": old.branch, "base": old.base, "base_branch": old.base_branch,
                   "base_tip": old.base,
                   "head": old.original_head, "tree": old.original_tree,
                   "draft": False, "merged": False, "state": "open"}
        self.lose_reply = lose_reply
        self.root = root
        self.calls = 0
        self.stale_at_append = False
        self.advance_base_after_send = False
        self.requests = []

    def inspect_stage(self, candidate):
        return {"head": candidate.stage_head, "tree": candidate.corrected_tree,
                "receipt_sha256": candidate.receipt_sha256,
                "approval_sha256": candidate.approval_sha256,
                "signer": candidate.signer}

    def read_publication(self, original):
        return dict(self.pr)

    def append_expected_head(self, original, candidate, *, expected_head, marker):
        self.calls += 1
        def api(*argv):
            message = self.assert_graphql_call(argv, expected_head, marker)
            if self.stale_at_append:
                self.pr["head"] = "f" * 40
                self.stale_at_append = False
            if expected_head != self.pr["head"]:
                raise RuntimeError("expected-head CAS rejected")
            self.pr.update({"head": "c" * 40, "parent": expected_head,
                            "tree": candidate.corrected_tree, "marker": message["body"],
                            "signer": candidate.signer, "signature_verified": True})
            if self.advance_base_after_send:
                self.pr["base_tip"] = "f" * 40
                self.advance_base_after_send = False
            if self.lose_reply:
                self.lose_reply = False
                raise TimeoutError("destination accepted append but response was lost")
            return {"data": {"createCommitOnBranch": {"commit": {"oid": "c" * 40}}}}

        head = FINISH["create_commit_on_branch"](
            {"api": api}, root=self.root, repository=original.repository,
            branch=original.branch, expected_head=expected_head,
            message={"headline": "typed correction append", "body": marker},
            additions=[{"path": "docs/correction.md", "contents": "YQ=="}],
            deletions=[],
        )
        if head != "c" * 40:
            raise RuntimeError("unexpected expected-head acknowledgement")

    def assert_graphql_call(self, argv, expected_head, marker):
        if argv[:2] != ("graphql", "--input") or len(argv) != 3:
            raise AssertionError("unexpected GitHub transport invocation")
        payload = json.loads(pathlib.Path(argv[2]).read_text())
        self.requests.append(payload)
        self_input = payload["variables"]["input"]
        if payload["query"] != "mutation($input:CreateCommitOnBranchInput!){createCommitOnBranch(input:$input){commit{oid}}}":
            raise AssertionError("unexpected GitHub mutation")
        if self_input != {
            "branch": {"repositoryNameWithOwner": self.pr["repository"], "branchName": self.pr["branch"]},
            "expectedHeadOid": expected_head,
            "message": {"headline": "typed correction append", "body": marker},
            "fileChanges": {"additions": [{"path": "docs/correction.md", "contents": "YQ=="}], "deletions": []},
        }:
            raise AssertionError("unexpected GitHub expected-head payload")
        return self_input["message"]


class OpenedPRCorrectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = pathlib.Path(self.tmp.name) / "custody"
        root.mkdir(mode=0o700)
        self.root = root
        self.authority = Authority(root, boot_id="opened-pr-test")
        token = self.authority.acquire("fixture-owner", eligible=True, ttl_seconds=120)
        self.receiver = Receiver(self.authority, token)
        old = OriginalPublication(
            repository="example/project", issue_id="0ca55e94-0a55-4dca-8b45-0b0a0b0a0b0a",
            publication_identity="1" * 64, pr_node="PR_node_1", pr_number="17",
            owner="example", branch="feature/correction", base="a" * 40,
            base_branch="develop", original_head="b" * 40, original_tree="9" * 40,
            authority_sha256="2" * 64,
        )
        new = CorrectionCandidate(stage_head="d" * 40, corrected_tree="e" * 40,
                                  receipt_sha256="3" * 64, approval_sha256="4" * 64,
                                  signer="reviewer-profile")
        self.proof = OpenedPRCorrection(old, new)
        self.forge = FakeForge(self.proof, root)

    def tearDown(self):
        self.tmp.cleanup()

    def authority_ok(self):
        return self.proof.original.authority_sha256

    def blocked_review_inputs(self, feedback=b'{"verdict":"block","reasons":["fixture mismatch"]}'):
        original = OriginalPublication("example/project", self.proof.original.issue_id,
            self.proof.original.publication_identity, self.proof.original.pr_node,
            self.proof.original.pr_number, "9", self.proof.original.branch,
            self.proof.original.base, self.proof.original.base_branch,
            self.proof.original.original_head, self.proof.original.original_tree,
            self.proof.original.authority_sha256)
        block = {"version": 1, "phase": "opened-pr-review-blocked", "issue_id": original.issue_id,
            "identifier": "UIF-1763", "route_key": "fixture-opened-pr",
            "repository": "https://github.com/" + original.repository + ".git",
            "branch": "feature/uif-1763-local-source",
            "source_authority_sha256": original.authority_sha256, "description_sha256": "a" * 64,
            "original_run_id": "run-author", "stage_intent_sha256": "b" * 64,
            "base": original.base, "head": original.original_head, "tree": original.original_tree,
            "pr_number": int(original.pr_number), "pr_node": original.pr_node, "pr_owner": 9,
            "pr_base": original.base, "base_ref": original.base_branch,
            "public_branch": original.branch,
            "expected_head": original.original_head, "expected_tree": original.original_tree,
            "review_stage": "opened-pr-review:run-author", "review_run_id": "run-review",
            "review_session": "ses_fixtureReview", "review_verdict_sha256": hashlib.sha256(feedback).hexdigest()}
        return original, block, feedback, FakeForge(OpenedPRCorrection(original, self.proof.candidate), self.root)

    def test_qualify_blocked_review_is_locked_read_only_and_returns_native_payload(self):
        original, block, feedback, forge = self.blocked_review_inputs()
        feedback = b'{"verdict":"block","reasons":["fixture mismatch"],"profile":"native-review","comments":[]}'
        block["review_verdict_sha256"] = hashlib.sha256(feedback).hexdigest()
        retained = []
        receipt = qualify_blocked_review(
            original, receiver=self.receiver, forge=forge,
            fresh_authority=lambda: original.authority_sha256,
            read_native_review=lambda: (block, feedback),
            retain=lambda value, require_current: (require_current(), retained.append(value))[-1])
        self.assertIs(receipt, retained[0])
        self.assertEqual(block, {key: receipt[key] for key in block})
        self.assertEqual(feedback, base64.b64decode(receipt["review_feedback_b64"], validate=True))
        with self.authority.transaction() as db:
            self.assertEqual(0, db.execute("SELECT count(*) FROM intent").fetchone()[0])

    def test_readonly_github_observation_normalizes_original_without_mutation(self):
        original = self.proof.original
        calls = []

        def api(path, *, timeout):
            calls.append((path, timeout))
            values = {
                "repos/example/project/pulls/17": {
                    "node_id": original.pr_node, "number": 17, "user": {"id": "example"},
                    "draft": False, "merged_at": None, "state": "open",
                    "head": {"repo": {"full_name": original.repository, "id": 71}, "ref": original.branch,
                             "sha": original.original_head},
                    "base": {"repo": {"full_name": original.repository, "id": 71}, "ref": original.base_branch,
                             "sha": original.base},
                },
                "repos/example/project/git/commits/" + original.original_head: {
                    "sha": original.original_head, "tree": {"sha": original.original_tree},
                },
                "repos/example/project/git/ref/heads/develop": {
                    "ref": "refs/heads/develop", "object": {"type": "commit", "sha": original.base},
                },
                "repos/example/project/git/ref/heads/feature/correction": {
                    "ref": "refs/heads/feature/correction",
                    "object": {"type": "commit", "sha": original.original_head},
                },
            }
            return values[path]

        observed = observe_original_publication(
            original, api=api, repository=original.repository, repository_id=71)
        self.assertEqual(self.forge.pr, observed)
        self.assertEqual([
            ("repos/example/project/pulls/17", 4),
            ("repos/example/project/git/commits/" + original.original_head, 4),
            ("repos/example/project/git/ref/heads/develop", 4),
            ("repos/example/project/git/ref/heads/feature/correction", 4),
        ], calls)
        with self.authority.transaction() as db:
            self.assertEqual(0, db.execute("SELECT count(*) FROM intent").fetchone()[0])

    def test_readonly_github_observation_refuses_cross_repository_and_drift(self):
        original = self.proof.original

        def api(path, *, timeout):
            if path.endswith("/pulls/17"):
                return {
                    "node_id": original.pr_node, "number": 17, "user": {"id": "example"},
                    "draft": False, "merged_at": None, "state": "open",
                    "head": {"repo": {"full_name": original.repository, "id": 71}, "ref": original.branch,
                             "sha": original.original_head},
                    "base": {"repo": {"full_name": original.repository, "id": 71}, "ref": original.base_branch,
                             "sha": original.base},
                }
            if "/commits/" in path:
                return {"sha": original.original_head, "tree": {"sha": original.original_tree}}
            if path.endswith("/heads/develop"):
                return {"ref": "refs/heads/develop", "object": {"type": "commit", "sha": "f" * 40}}
            return {"ref": "refs/heads/feature/correction", "object": {"type": "commit", "sha": original.original_head}}

        with self.assertRaises(CustodyError):
            observe_original_publication(original, api=api, repository=original.repository, repository_id=71)
        with self.assertRaises(ValueError):
            observe_original_publication(original, api=api, repository="other/project", repository_id=71)

    def test_readonly_github_observation_requires_repo_ids_explicit_status_and_live_head_ref(self):
        original = self.proof.original

        def payloads():
            return {
                "repos/example/project/pulls/17": {
                    "node_id": original.pr_node, "number": 17, "user": {"id": "example"},
                    "draft": False, "merged_at": None, "state": "open",
                    "head": {"repo": {"full_name": original.repository, "id": 71}, "ref": original.branch,
                             "sha": original.original_head},
                    "base": {"repo": {"full_name": original.repository, "id": 71}, "ref": original.base_branch,
                             "sha": original.base},
                },
                "repos/example/project/git/commits/" + original.original_head: {
                    "sha": original.original_head, "tree": {"sha": original.original_tree},
                },
                "repos/example/project/git/ref/heads/develop": {
                    "ref": "refs/heads/develop", "object": {"type": "commit", "sha": original.base},
                },
                "repos/example/project/git/ref/heads/feature/correction": {
                    "ref": "refs/heads/feature/correction",
                    "object": {"type": "commit", "sha": original.original_head},
                },
            }

        for mutate in (
            lambda data: data["repos/example/project/pulls/17"]["head"]["repo"].__setitem__("id", 72),
            lambda data: data["repos/example/project/pulls/17"].pop("merged_at"),
            lambda data: data["repos/example/project/git/ref/heads/feature/correction"]["object"].__setitem__("sha", "f" * 40),
        ):
            data = payloads()
            mutate(data)
            with self.assertRaises(CustodyError):
                observe_original_publication(original, api=lambda path, *, timeout: data[path],
                                             repository=original.repository, repository_id=71)

    def test_blocked_review_retainer_runs_before_the_custody_lock_exits(self):
        original, block, feedback, forge = self.blocked_review_inputs()
        started, acquired = threading.Event(), threading.Event()
        threads = []

        def retain(_receipt, _require_current):
            def contender():
                started.set()
                with self.authority.transaction():
                    acquired.set()
            thread = threading.Thread(target=contender)
            threads.append(thread)
            thread.start()
            self.assertTrue(started.wait(1))
            self.assertFalse(acquired.wait(0.05))

        qualify_blocked_review(
            original, receiver=self.receiver, forge=forge,
            fresh_authority=lambda: original.authority_sha256,
            read_native_review=lambda: (block, feedback), retain=retain)
        self.assertTrue(acquired.wait(1))
        threads[0].join(1)
        self.assertFalse(threads[0].is_alive())

    def test_blocked_review_retainer_must_recheck_a_current_lease(self):
        original, block, feedback, forge = self.blocked_review_inputs()
        prior_clock = self.authority.clock
        called = []

        def retain(_receipt, require_current):
            called.append(True)
            self.authority.clock = lambda: float("inf")
            try:
                require_current()
            finally:
                self.authority.clock = prior_clock

        with self.assertRaises(CustodyError):
            qualify_blocked_review(
                original, receiver=self.receiver, forge=forge,
                fresh_authority=lambda: original.authority_sha256,
                read_native_review=lambda: (block, feedback), retain=retain)
        self.assertEqual([True], called)
        with self.authority.transaction() as db:
            self.assertEqual(0, db.execute("SELECT count(*) FROM intent").fetchone()[0])

    def test_qualify_blocked_review_refuses_tamper_drift_and_conflicts(self):
        original, block, feedback, forge = self.blocked_review_inputs()
        bad = copy.deepcopy(block); bad["expected_head"] = "f" * 40
        with self.assertRaises(CustodyError):
            qualify_blocked_review(original, receiver=self.receiver, forge=forge,
                fresh_authority=lambda: original.authority_sha256,
                read_native_review=lambda: (bad, feedback))
        duplicate = b'{"verdict":"block","verdict":"block","reasons":["x"]}'
        bad = copy.deepcopy(block); bad["review_verdict_sha256"] = hashlib.sha256(duplicate).hexdigest()
        with self.assertRaises(CustodyError):
            qualify_blocked_review(original, receiver=self.receiver, forge=forge,
                fresh_authority=lambda: original.authority_sha256,
                read_native_review=lambda: (bad, duplicate))
        for bad_constant in (b'{"verdict":"block","reasons":["x"],"stamp":NaN}',
                             b'{"verdict":"block","reasons":["x"],"stamp":Infinity}',
                             b'{"verdict":"block","reasons":["x"],"stamp":-Infinity}'):
            bad = copy.deepcopy(block)
            bad["review_verdict_sha256"] = hashlib.sha256(bad_constant).hexdigest()
            with self.assertRaises(CustodyError):
                qualify_blocked_review(original, receiver=self.receiver, forge=forge,
                    fresh_authority=lambda: original.authority_sha256,
                    read_native_review=lambda: (bad, bad_constant))
        drift = FakeForge(OpenedPRCorrection(original, self.proof.candidate), self.root)
        drift.pr["head"] = "f" * 40
        with self.assertRaises(CustodyError):
            qualify_blocked_review(original, receiver=self.receiver, forge=drift,
                fresh_authority=lambda: original.authority_sha256,
                read_native_review=lambda: (block, feedback))
        with self.assertRaises(TimeoutError):
            self.receiver.perform(("unknown-original", "5" * 40),
                lambda: (_ for _ in ()).throw(TimeoutError("lost")))
        called = []
        with self.assertRaises(CustodyError):
            qualify_blocked_review(original, receiver=self.receiver, forge=forge,
                fresh_authority=lambda: original.authority_sha256,
                read_native_review=lambda: (called.append(True), (block, feedback))[1])
        self.assertEqual([], called)

    def test_qualify_approved_correction_binds_current_native_record_and_raw_archives(self):
        feedback = b'{"verdict":"block","reasons":["' + b'x' * (17 * 1024) + b'"]}'
        original, block, blocked_feedback, forge = self.blocked_review_inputs(feedback)
        block = dict(block, original_run_id="run-aaaa", review_stage="opened-pr-review:run-aaaa",
                     review_run_id="run-bbbb", review_session="ses_blockedReview")
        block_raw = json.dumps({**block, "review_feedback_b64": base64.b64encode(blocked_feedback).decode("ascii")},
                               separators=(",", ":")).encode()
        approval = b'{"verdict":"approve","reasons":["corrected"]}'
        record = {
            "version": 1, "phase": "opened-pr-correction-approved", "issue_id": original.issue_id,
            "identifier": block["identifier"], "route_key": block["route_key"], "repository": block["repository"],
            "branch": block["branch"], "base": original.base, "head": "d" * 40, "tree": "e" * 40,
            "ref": "refs/itervox/opened-pr-corrections/" + hashlib.sha256(original.issue_id.encode()).hexdigest() + "/run-cccc",
            "original_run_id": block["original_run_id"],
            "original_head": original.original_head, "original_tree": original.original_tree,
            "source_authority_sha256": original.authority_sha256, "correction_run_id": "run-cccc",
            "stage_intent_sha256": "c" * 64, "review_block_sha256": hashlib.sha256(block_raw).hexdigest(),
            "reviewer_run_id": "run-dddd", "reviewer_stage": "opened-pr-correction-review:run-cccc",
            "reviewer_profile": "fixture-reviewer", "reviewer_session": "ses_correctionReview",
            "approval_sha256": hashlib.sha256(approval).hexdigest(),
        }
        raw = json.dumps(record, separators=(",", ":")).encode()
        proof = qualify_approved_correction(
            original, receiver=self.receiver, forge=forge,
            fresh_authority=lambda: original.authority_sha256,
            expected_signer=lambda: "publisher-signer",
            read_native_snapshot=lambda: (dict(record), raw, approval, block_raw))
        self.assertEqual("d" * 40, proof.candidate.stage_head)
        self.assertEqual("e" * 40, proof.candidate.corrected_tree)
        self.assertEqual(hashlib.sha256(raw).hexdigest(), proof.candidate.receipt_sha256)
        self.assertEqual("publisher-signer", proof.candidate.signer)
        with self.authority.transaction() as db:
            self.assertEqual(0, db.execute("SELECT count(*) FROM intent").fetchone()[0])

        bad = dict(record); bad["reviewer_session"] = "ses_other"
        with self.assertRaises(CustodyError):
            qualify_approved_correction(
                original, receiver=self.receiver, forge=forge,
                fresh_authority=lambda: original.authority_sha256,
                expected_signer=lambda: "publisher-signer",
                read_native_snapshot=lambda: (dict(record), json.dumps(bad, separators=(",", ":")).encode(), approval, block_raw))
        with self.assertRaises(CustodyError):
            qualify_approved_correction(
                original, receiver=self.receiver, forge=forge,
                fresh_authority=lambda: original.authority_sha256,
                expected_signer=lambda: "publisher-signer",
                read_native_snapshot=lambda: (dict(record), raw, b'{"verdict":"block"}', block_raw))
        drift = FakeForge(OpenedPRCorrection(original, self.proof.candidate), self.root)
        drift.inspect_stage = lambda candidate: {
            "head": candidate.stage_head, "tree": "f" * 40,
            "receipt_sha256": candidate.receipt_sha256,
            "approval_sha256": candidate.approval_sha256, "signer": candidate.signer,
        }
        with self.assertRaises(CustodyError):
            qualify_approved_correction(
                original, receiver=self.receiver, forge=drift,
                fresh_authority=lambda: original.authority_sha256,
                expected_signer=lambda: "publisher-signer",
                read_native_snapshot=lambda: (dict(record), raw, approval, block_raw))

    def test_lost_reply_recovers_by_exact_marker_without_resend(self):
        self.forge.lose_reply = True
        with self.assertRaises(TimeoutError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual("sending", self.receiver.inspect(MODULE.correction_operation(self.proof)))
        result = append_once(self.proof, receiver=self.receiver, forge=self.forge,
                             fresh_authority=self.authority_ok)
        self.assertEqual(1, self.forge.calls)
        self.assertEqual("settled", result["phase"])
        self.assertEqual(1, len(self.forge.requests))

    def test_readback_accepts_base_tip_advance_after_exact_append(self):
        self.forge.lose_reply = True
        self.forge.advance_base_after_send = True
        with self.assertRaises(TimeoutError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual("f" * 40, self.forge.pr["base_tip"])
        result = append_once(self.proof, receiver=self.receiver, forge=self.forge,
                             fresh_authority=self.authority_ok)
        self.assertEqual("settled", result["phase"])
        self.assertEqual(1, self.forge.calls)

    def test_live_base_tip_advance_before_send_refuses_without_append(self):
        self.forge.pr["base_tip"] = "f" * 40
        with self.assertRaisesRegex(CustodyError, "live base tip changed"):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual(0, self.forge.calls)

    def test_invalid_live_base_tip_refuses_without_append(self):
        self.forge.pr["base_tip"] = "not-an-object"
        with self.assertRaisesRegex(ValueError, "base tip"):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual(0, self.forge.calls)

    def test_typed_transport_stale_head_refuses_without_append(self):
        self.forge.stale_at_append = True
        with self.assertRaisesRegex(RuntimeError, "expected-head CAS rejected"):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual(1, self.forge.calls)
        self.assertEqual("f" * 40, self.forge.pr["head"])
        self.assertNotIn("parent", self.forge.pr)
        self.assertEqual(1, len(self.forge.requests))
        with self.assertRaises(CustodyError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual(1, len(self.forge.requests))

    def test_stale_head_and_identity_drift_do_not_send(self):
        for field, value in (("head", "f" * 40), ("tree", "f" * 40),
                             ("owner", "other"),
                             ("node", "other-node"), ("base", "f" * 40),
                             ("repository", "other/project"), ("base_branch", "release"),
                             ("draft", True), ("merged", True), ("state", "closed"),
                             ("draft", 0), ("merged", 0)):
            with self.subTest(field=field):
                forge = FakeForge(self.proof, self.root)
                forge.pr[field] = value
                with self.assertRaises(CustodyError):
                    append_once(self.proof, receiver=self.receiver, forge=forge,
                                fresh_authority=self.authority_ok)
                self.assertEqual(0, forge.calls)

    def test_conflicting_pending_original_blocks_before_append(self):
        other = ("unrelated-original", "5" * 40)
        with self.assertRaises(TimeoutError):
            self.receiver.perform(other, lambda: (_ for _ in ()).throw(TimeoutError("lost")))
        with self.assertRaises(CustodyError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual(0, self.forge.calls)

    def test_disjoint_pending_issue_and_known_github_effect_are_allowed(self):
        disjoint = list(MODULE.correction_operation(self.proof))
        disjoint[2] = "1ca55e94-0a55-4dca-8b45-0b0a0b0a0b0a"
        disjoint[3] = "6" * 64
        disjoint[4] = "PR_node_2"
        disjoint[5] = "18"
        disjoint[7] = "feature/other"
        with self.assertRaises(TimeoutError):
            self.receiver.perform(tuple(disjoint), lambda: (_ for _ in ()).throw(TimeoutError("lost")))
        append_once(self.proof, receiver=self.receiver, forge=self.forge,
                    fresh_authority=self.authority_ok)
        self.assertEqual(1, self.forge.calls)

        # The existing owner is retained by the active lease, so use fresh custody roots.
        root = pathlib.Path(self.tmp.name) / "second-custody"; root.mkdir(mode=0o700)
        auth = Authority(root, boot_id="second")
        receiver = Receiver(auth, auth.acquire("second", eligible=True, ttl_seconds=120))
        with self.assertRaises(TimeoutError):
            receiver.perform(("github", self.proof.original.repository, "other-publication", "a" * 40,
                              "feature/other", "create-ref", "refs/heads/feature/other", "b" * 40),
                             lambda: (_ for _ in ()).throw(TimeoutError("lost")))
        append_once(self.proof, receiver=receiver, forge=FakeForge(self.proof, root),
                    fresh_authority=self.authority_ok)

    def test_same_pr_coordinate_or_unknown_same_repo_github_blocks(self):
        same_number = list(MODULE.correction_operation(self.proof))
        same_number[2] = "1ca55e94-0a55-4dca-8b45-0b0a0b0a0b0a"
        same_number[3] = "6" * 64
        same_number[7] = "feature/other"
        with self.assertRaises(TimeoutError):
            self.receiver.perform(tuple(same_number), lambda: (_ for _ in ()).throw(TimeoutError("lost")))
        with self.assertRaises(CustodyError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)

        root = pathlib.Path(self.tmp.name) / "third-custody"; root.mkdir(mode=0o700)
        auth = Authority(root, boot_id="third")
        receiver = Receiver(auth, auth.acquire("third", eligible=True, ttl_seconds=120))
        with self.assertRaises(TimeoutError):
            receiver.perform(("github", self.proof.original.repository, "opaque", "shape"),
                             lambda: (_ for _ in ()).throw(TimeoutError("lost")))
        with self.assertRaises(CustodyError):
            append_once(self.proof, receiver=receiver, forge=FakeForge(self.proof, root),
                        fresh_authority=self.authority_ok)

    def test_refuses_other_same_repository_effects_without_proven_disjointness(self):
        for index, (branch, verb, destination) in enumerate((
            ("feature/other", "merge", "refs/heads/develop"),
            ("develop", "create-ref", "refs/heads/develop"),
            ("feature/other", "create-ref", "refs/heads/feature/correction"),
        )):
            with self.subTest(verb=verb, branch=branch, destination=destination):
                root = pathlib.Path(self.tmp.name) / f"pending-{index}"
                root.mkdir(mode=0o700)
                authority = Authority(root, boot_id="competing-operation")
                receiver = Receiver(authority, authority.acquire("fixture-owner", eligible=True, ttl_seconds=120))
                other = ("github", self.proof.original.repository, "other-publication", "a" * 40,
                         branch, verb, destination, "b" * 40)
                with self.assertRaises(TimeoutError):
                    receiver.perform(other, lambda: (_ for _ in ()).throw(TimeoutError("lost")))
                with self.assertRaises(CustodyError):
                    append_once(self.proof, receiver=receiver, forge=self.forge,
                                fresh_authority=self.authority_ok)
                self.assertEqual(0, self.forge.calls)

    def test_authority_is_required_before_send_and_before_settle(self):
        calls = []
        def expires_before_send():
            calls.append(1)
            return self.authority_ok() if len(calls) == 1 else "f" * 64
        with self.assertRaises(CustodyError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=expires_before_send)
        self.assertEqual(0, self.forge.calls)

        # An authority loss after a destination effect leaves custody sending;
        # re-entry reads proof and settles, never sends it again.
        calls.clear()
        def expires_before_settle():
            calls.append(1)
            return self.authority_ok() if len(calls) < 4 else "f" * 64
        with self.assertRaises(CustodyError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=expires_before_settle)
        self.assertEqual(1, self.forge.calls)
        self.assertEqual("sending", self.receiver.inspect(MODULE.correction_operation(self.proof)))
        append_once(self.proof, receiver=self.receiver, forge=self.forge,
                    fresh_authority=self.authority_ok)
        self.assertEqual(1, self.forge.calls)

    def test_missing_or_unrelated_readback_never_resends(self):
        self.forge.lose_reply = True
        with self.assertRaises(TimeoutError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.forge.pr["marker"] = "unrelated"
        with self.assertRaises(CustodyError):
            append_once(self.proof, receiver=self.receiver, forge=self.forge,
                        fresh_authority=self.authority_ok)
        self.assertEqual(1, self.forge.calls)


if __name__ == "__main__":
    unittest.main()
