"""Real disposable Git objects, with GitHub and the scope callback isolated."""
from copy import deepcopy
import fcntl
import json
import subprocess
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import test_publish as fixture


class TestNativeRebase(unittest.TestCase):
    def setUp(self):
        fixture.TestPublication.setUp(self)
        self.args[-2:] = [None, self.work("rev-parse", "HEAD^{tree}")]
        self.tip, self.updated = self.base, None
        self.checked, self.verified, self.reads, self.scopes = [], [], [], []
        self.real_verify = fixture.scope["verify_tree"]
        self.enterContext(patch.dict(fixture.scope, RECEIPTS=self.stage.parent / "receipts",
                                     verify_tree=self.verify_tree))

    def work(self, *args):
        return self.git("-C", str(self.wt), *args)

    def invoke(self, identity="run-test"):
        return fixture.publish(*self.args, run_identity=identity,
                               check_scope=lambda: self.scopes.append(self.updated))

    def verify_tree(self, git, base, head):
        self.verified.append((base, head))
        self.assertEqual(git("rev-parse", head+"^").decode().strip(), base)
        self.assertEqual(git("show", head+":"+fixture.DOC), b"accepted\n")
        return git("rev-parse", head+"^{tree}").decode().strip()

    def advance(self):
        self.work("switch", "develop")
        path = fixture.DOC if self.fail == "conflict" else "docs/unrelated.md"
        (self.wt/path).write_text("concurrent change\n")
        self.work("add", path)
        self.work("commit", "-m", "concurrent issue")
        self.work("push", str(self.remote), "develop")
        self.tip = self.work("rev-parse", "HEAD")
        # GitHub kept the PR base at creation while develop moved on #399.
        if self.fail == "owner":
            self.pr["user"]["id"] += 1

    def run_fake(self, *args, **kwargs):
        if args[0] == "gh":
            with open(fixture.ROOT / "publish-document", "rb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.checked.append(self.pr["head"]["sha"])
            if len(self.checked) == 1 and self.tip == self.base:
                self.advance()
            elif self.fail == "edited":
                self.pr["body"] = "changed"
            elif self.fail == "checks":
                raise subprocess.CalledProcessError(1, "gh", stderr=b"check failed")
        if args[0] != fixture.scope["READER"]:
            return fixture.TestPublication.run_fake(self, *args, **kwargs)
        tree = self.work("rev-parse", self.updated+"^{tree}")
        self.assertEqual(args[2:], ("17", self.public, self.tip, self.updated, "-", tree))
        self.reads.append(args[1])
        if args[1] == "before" and self.fail.startswith("late"):
            if self.fail == "late" and len(self.reads) == 2:
                self.fail = ""
            else:
                raise subprocess.CalledProcessError(1, "read-document", stderr=b"private detail")
        return json.dumps(dict(merge=fixture.MERGE, paths=[fixture.DOC], tree=tree,
                               pr=17, base=self.tip, head=self.updated)).encode()

    def api_fake(self, endpoint, *args):
        self.assertNotIn("private-description", str(args))
        if endpoint == "user":
            return {"id": 42}
        if endpoint.endswith("/develop"):
            return {"object": {"sha": self.tip}}
        if endpoint == "repos/maldous/uif/pulls/17":
            return deepcopy(self.pr)
        if endpoint == "repos/maldous/uif/pulls":
            if "GET" in args:
                self.assertIn("head=maldous:"+self.public, args)
                return [deepcopy(self.pr)] if self.pr else []
            self.assertIn("POST", args)
            self.assertIn("title=UIF-9 Update related files", args)
            self.effects.append("create")
            repo = {"full_name": "maldous/uif"}
            self.pr = dict(number=17, node_id="PR_17", user={"id": 42}, state="open",
                           draft=False, title="UIF-9 Update related files", body="Refs UIF-9",
                           head=dict(sha=self.head, repo=repo, ref=self.public),
                           base=dict(sha=self.base, repo=repo, ref="develop"))
            if self.fail == "lost-create":
                raise subprocess.TimeoutExpired("gh", 60)
            if self.fail == "interrupted-create":
                raise InterruptedError
            return deepcopy(self.pr)
        if endpoint == "graphql":
            if "statusCheckRollup" in " ".join(args):
                self.assertIn("id=PR_17", args)
                oid = self.head if self.fail == "late-changed" else self.updated
                state = "FAILURE" if self.fail == "late-failed" else "PENDING"
                return dict(data=dict(node=dict(headRefOid=oid, commits=dict(nodes=[
                    dict(commit=dict(oid=oid, statusCheckRollup=dict(state=state)))]))))
            if "HEAD_REF_FORCE_PUSHED_EVENT" in " ".join(args):
                if self.fail=="moving-after-crash":
                    self.fail="moving-after-recovered"
                    raise InterruptedError("crash after acknowledgement")
                if self.fail == "delayed-event":
                    self.fail = ""
                    return dict(data=dict(node=dict(timelineItems=dict(nodes=[]))))
                event = dict(actor=dict(login="worker"), beforeCommit=dict(oid=self.head),
                             afterCommit=dict(oid=self.updated))
                return dict(data=dict(viewer=dict(login="worker"), node=dict(
                    baseRefOid=self.tip, headRefOid=self.updated, timelineItems=dict(nodes=[event]))))
            if any(a.startswith("query=query(") for a in args):
                return {"data":{"node":{"viewerCanUpdateBranch": self.fail != "no-rights",
                    "mergeable":"MERGEABLE","baseRefOid":getattr(self, "graphql_base", self.base),"headRefOid":self.head,
                    "baseRef":{"target":{"oid":self.tip}},
                    "reviewThreads":{"totalCount":0,"nodes":[]}}}}
            self.effects.append("rebase")
            self.assertIn("id=PR_17", args)
            self.assertIn("head="+self.head, args)
            for term in ("updatePullRequestBranch", "expectedHeadOid", "REBASE"):
                self.assertIn(term, " ".join(args))
            if self.fail == "unknown":
                raise subprocess.TimeoutExpired("gh", 60)
            self.work("switch", "-c", self.public, self.tip)
            self.work("cherry-pick", self.head)
            if self.fail == "tampered":
                (self.wt/fixture.DOC).write_text("different bytes\n")
                self.work("commit", "-am", fixture.TITLE, "--amend")
            self.updated = self.work("rev-parse", "HEAD")
            self.work("push", "--force-with-lease=refs/heads/"+self.public+":"+self.head,
                      str(self.remote), self.public)
            self.pr["head"]["sha"] = self.updated
            self.pr["base"]["sha"] = self.tip
            if self.fail in ("moving-after","moving-after-conflict","moving-after-crash"):
                self.requested_tip=self.tip
                self.work("switch","develop")
                path=fixture.DOC if self.fail=="moving-after-conflict" else "docs/after.md"
                (self.wt/path).write_text("later concurrent work\n")
                self.work("add",path);self.work("commit","-m","later concurrent work")
                self.work("push",str(self.remote),"develop")
                self.tip=self.work("rev-parse","HEAD")
                self.pr["base"]["sha"]=self.tip
            if self.fail == "lost":
                raise subprocess.TimeoutExpired("gh", 60)
            return {"data": {"updatePullRequestBranch": {"pullRequest": {
                "headRefOid": self.head, "baseRefOid": self.base}}}}
        if endpoint == "repos/maldous/uif/pulls/17/merge":
            self.assertIn("sha="+self.updated, args)
            self.assertIn("merge_method=merge", args)
            self.effects.append("merge")
            self.pr.update(state="closed", merged_at="timestamp")
            return {"merged": True, "sha": fixture.MERGE}
        self.assertEqual(endpoint, "repos/maldous/uif")
        return fixture.TestPublication.api_fake(self, endpoint, *args)

    def interposed_base(self, *, rest_side=False, graphql_side=False, reverted=False):
        # Capture the PR base after one advance. A later merge brings in
        # another branch whose head is an ancestor, but never was develop.
        def parallel():
            self.work("switch", "-c", "first-issue", self.base)
            path = fixture.DOC if reverted else "docs/unrelated.md"
            (self.wt/path).write_text("first change\n")
            self.work("add", path)
            self.work("commit", "-m", "first change")
            self.work("switch", "develop")
            self.work("merge", "--no-ff", "-m", "merge first PR", "first-issue")
            middle = self.work("rev-parse", "HEAD")
            self.work("switch", "-c", "other-issue")
            (self.wt/"docs/parallel.md").write_text("parallel\n")
            self.work("add", "docs/parallel.md")
            self.work("commit", "-m", "parallel work")
            side = self.work("rev-parse", "HEAD")
            self.work("switch", "develop")
            self.work("merge", "--no-ff", "-m", "merge another PR", side)
            if reverted:
                self.work("revert", "--no-edit", "-m", "1", middle)
            self.tip = self.work("rev-parse", "HEAD")
            self.work("push", str(self.remote), "develop")
            self.pr["base"]["sha"] = side if rest_side else middle
            self.graphql_base = side if graphql_side else middle
        self.advance = parallel

    def test_cix_same_number_rebase_stops_before_merge_and_retains_owner_receipt(self):
        callbacks=[]
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext(),
              perform=lambda key,send,**_: (send(),key)[1],inspect=lambda _:None)
        def call(name,*args):
            callbacks.append((name,args))
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            with self.assertRaisesRegex(SystemExit,"awaits independent review"):
                fixture.publish(*self.args,run_identity="run-test",effect_receiver=receiver,
                                check_scope=lambda:None,review_rebase=dict(snapshot=lambda:None,**{n:lambda *a,n=n:call(n,*a) for n in ("before","pending","ack","observed")}))
        self.assertEqual(self.effects,["push","create","rebase"])
        self.assertEqual([n for n,_ in callbacks],["before","pending","ack","observed"])
        saved=json.loads((fixture.scope["RECEIPTS"]/"17.json").read_text())
        self.assertEqual(saved["head"],self.updated)
        self.assertFalse((fixture.scope["RECEIPTS"]/"merge-17.json").exists())
        self.assertEqual(callbacks[-1][1][2],saved)
        self.assertEqual(saved["binding"][1],self.head)
    def test_cix_independently_reviewed_new_stage_resumes_same_pr(self):
        self.test_cix_same_number_rebase_stops_before_merge_and_retains_owner_receipt()
        saved=json.loads((fixture.scope["RECEIPTS"]/"17.json").read_text())
        self.git("--git-dir="+str(self.stage),"fetch",str(self.remote),"+refs/heads/"+self.public+":refs/heads/"+fixture.BRANCH)
        self.args=[self.stage,fixture.BRANCH,self.tip,self.updated,None,saved["tree"]]
        retained=dict(pr="17",public_branch=self.public,**saved)
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext(),
                               perform=lambda *_a,**_kw: (_ for _ in ()).throw(AssertionError("duplicate create")))
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            result=fixture.publish(*self.args,run_identity="run-test",effect_receiver=receiver,
                                   check_scope=lambda:None,retained_pr=retained)
        self.assertEqual(result["pr"],17)
        self.assertEqual(self.effects,["push","create","rebase","merge"])
        self.assertEqual(result["branch"],self.public)

    def test_cix_new_review_human_lane_cannot_auto_merge_same_pr(self):
        self.test_cix_same_number_rebase_stops_before_merge_and_retains_owner_receipt()
        saved=json.loads((fixture.scope["RECEIPTS"]/"17.json").read_text())
        self.git("--git-dir="+str(self.stage),"fetch",str(self.remote),"+refs/heads/"+self.public+":refs/heads/"+fixture.BRANCH)
        self.args=[self.stage,fixture.BRANCH,self.tip,self.updated,None,saved["tree"]]
        retained=dict(pr="17",public_branch=self.public,**saved)
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext())
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            result=fixture.publish(*self.args,run_identity="run-test",effect_receiver=receiver,
                                   check_scope=lambda:None,retained_pr=retained,prepare_only=True)
        self.assertTrue(result["awaiting_human_merge"])
        self.assertEqual(self.effects,["push","create","rebase"])
        self.assertFalse((fixture.scope["RECEIPTS"]/"merge-17.json").exists())

    def test_cix_unknown_rebase_never_reissued(self):
        self.fail="lost"
        callbacks=[]
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext(),
              perform=lambda key,send,**_: (send(),key)[1],inspect=lambda _:None)
        opts=dict(run_identity="run-test",effect_receiver=receiver,check_scope=lambda:None,
                  review_rebase=dict(snapshot=lambda:None,**{n:lambda *a,n=n:callbacks.append(n) for n in ("before","pending","ack","observed")}))
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            with self.assertRaises(subprocess.TimeoutExpired):fixture.publish(*self.args,**opts)
            with self.assertRaises(SystemExit):fixture.publish(*self.args,**opts)
        self.assertEqual(self.effects,["push","create","rebase"])
        self.assertEqual(callbacks,["before","pending"])
        self.assertFalse((fixture.scope["RECEIPTS"]/"merge-17.json").exists())

    def test_cix_observed_rebase_receipt_retry_never_reissues_branch_update(self):
        calls=[]
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext(),
              perform=lambda key,send,**_: (send(),key)[1],inspect=lambda _:None)
        def observed(*args):
            calls.append("observed")
            if len(calls)==1:raise InterruptedError("owner receipt before completion")
        opts=dict(run_identity="run-test",effect_receiver=receiver,check_scope=lambda:None,
                  review_rebase=dict(snapshot=lambda:None,before=lambda *_:None,pending=lambda *_:None,ack=lambda *_:None,observed=observed))
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            with self.assertRaises(InterruptedError):fixture.publish(*self.args,**opts)
            with self.assertRaisesRegex(SystemExit,"awaits independent review"):fixture.publish(*self.args,**opts)
        self.assertEqual(self.effects,["push","create","rebase"]);self.assertEqual(calls,["observed","observed"])
        self.assertFalse((fixture.scope["RECEIPTS"]/"merge-17.json").exists())

    def test_cix_observed_rebase_with_later_disjoint_develop_keeps_requested_parent(self):
        self.fail="moving-after"
        calls=[]
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext(),
               perform=lambda key,send,**_: (send(),key)[1],inspect=lambda _:None)
        opts=dict(run_identity="run-test",effect_receiver=receiver,check_scope=lambda:None,
                  review_rebase=dict(snapshot=lambda:None,before=lambda *_:None,pending=lambda *_:None,
                     ack=lambda *_:None,observed=lambda *a:calls.append(a)))
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            with self.assertRaisesRegex(SystemExit,"awaits independent review"):fixture.publish(*self.args,**opts)
        self.assertEqual(calls[0][2]["base"],self.requested_tip)
        self.assertNotEqual(self.tip,self.requested_tip)
        self.assertEqual(self.effects,["push","create","rebase"])

    def test_cix_acknowledged_rebase_with_later_disjoint_develop_recovers_without_replay(self):
        self.fail="moving-after-crash"
        calls=[]
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext(),
               perform=lambda key,send,**_: (send(),key)[1],inspect=lambda _:None)
        opts=dict(run_identity="run-test",effect_receiver=receiver,check_scope=lambda:None,
                  review_rebase=dict(snapshot=lambda:None,before=lambda *_:None,pending=lambda *_:None,
                     ack=lambda *_:None,observed=lambda *a:calls.append(a)))
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            with self.assertRaises(InterruptedError):fixture.publish(*self.args,**opts)
            with self.assertRaisesRegex(SystemExit,"awaits independent review"):fixture.publish(*self.args,**opts)
        self.assertEqual(calls[0][2]["base"],self.requested_tip)
        self.assertEqual(self.effects,["push","create","rebase"])

    def test_cix_observed_rebase_with_later_conflicting_develop_holds(self):
        self.fail="moving-after-conflict"
        calls=[]
        receiver=SimpleNamespace(egress=lambda **_:__import__("contextlib").nullcontext(),
               perform=lambda key,send,**_: (send(),key)[1],inspect=lambda _:None)
        opts=dict(run_identity="run-test",effect_receiver=receiver,check_scope=lambda:None,
                  review_rebase=dict(snapshot=lambda:None,before=lambda *_:None,pending=lambda *_:None,
                       ack=lambda *_:None,observed=lambda *a:calls.append(a)))
        with patch.dict(fixture.scope,ALLOW_REBASE=False,OWNER_PROFILE={"prepared_linear_history":True,"prepare_only_publication":True}):
            with self.assertRaisesRegex(SystemExit,"later develop touched candidate path"):fixture.publish(*self.args,**opts)
        self.assertEqual(calls,[])
        self.assertEqual(self.effects,["push","create","rebase"])

    def test_interposed_develop_base_revalidates_and_merges(self):
        self.interposed_base()
        self.test_rebase_same_pr_revalidates_new_head()

    def test_rest_side_parent_cannot_authorize_refresh(self):
        self.interposed_base(rest_side=True)
        with self.assertRaisesRegex(SystemExit, "publication scope changed"):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create"])

    def test_graphql_side_parent_cannot_authorize_refresh(self):
        self.interposed_base(graphql_side=True)
        with self.assertRaisesRegex(SystemExit, "rebase not confirmed safe"):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create"])

    def test_interposed_path_change_then_revert_is_held(self):
        self.interposed_base(reverted=True)
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create"])

    def test_full_tree_lost_create_response(self):
        self.fail = "lost-create"
        self.test_rebase_same_pr_revalidates_new_head()

    def test_restart_after_create_before_numbered_receipt(self):
        self.fail = "interrupted-create"
        with self.assertRaises(InterruptedError):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create"])
        with self.assertRaises(SystemExit):
            self.invoke("different")
        original = self.pr
        self.pr = None
        with self.assertRaises(SystemExit):
            self.invoke()
        self.pr = deepcopy(original)
        self.pr["user"]["id"] = 123
        with self.assertRaises(SystemExit):
            self.invoke()
        self.pr = original
        self.fail = ""
        self.advance()
        self.pr["base"]["sha"] = self.tip
        self.test_rebase_same_pr_revalidates_new_head()

    def test_creation_intent_cannot_replace_another_run(self):
        intent = self.stage.parent / "intent"
        record = fixture.scope["record"]
        record(intent, {"run": 1}, exclusive=True)
        with self.assertRaises(FileExistsError):
            record(intent, {"run": 2}, exclusive=True)
        self.assertEqual(json.loads(intent.read_text()), {"run": 1})

    def test_advance_before_first_push_preserves_original(self):
        self.advance()
        self.test_rebase_same_pr_revalidates_new_head()

    def test_overlap_before_first_push_leaves_no_public_effect(self):
        self.fail = "conflict"
        self.advance()
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, [])

    def test_rebase_same_pr_revalidates_new_head(self):
        self.assertEqual(self.invoke()["merge"], fixture.MERGE)
        self.assertEqual(self.checked, [self.head, self.updated])
        self.assertIn((self.tip, self.updated), self.verified)
        self.assertIn(self.updated, self.scopes)
        self.assertEqual(self.reads, ["before", "after"])
        self.assertEqual(self.git("--git-dir="+str(self.stage), "rev-parse", fixture.BRANCH), self.head)
        self.assertEqual(self.effects, ["push", "create", "rebase", "merge"])

    def test_interrupted_acknowledged_rebase_resumes_without_repeating(self):
        with patch.dict(fixture.scope, rebase_event=unittest.mock.Mock(side_effect=InterruptedError)):
            with self.assertRaises(InterruptedError):
                self.invoke()
        self.assertEqual(self.effects, ["push", "create", "rebase"])
        with self.assertRaises(SystemExit):
            self.invoke("different")
        self.assertEqual(self.invoke()["merge"], fixture.MERGE)
        self.assertEqual(self.checked, [self.head, self.updated])
        self.assertIn((self.tip, self.updated), self.verified)
        self.assertEqual(self.effects, ["push", "create", "rebase", "merge"])

    def test_delayed_event_retries_only_the_read(self):
        self.fail = "delayed-event"
        delay=unittest.mock.Mock()
        with patch.dict(fixture.scope,time=SimpleNamespace(sleep=delay)):
            self.test_rebase_same_pr_revalidates_new_head()
        delay.assert_called_once_with(1)

    def timeline(self, before, after, current, actor="worker"):
        event = dict(actor=dict(login=actor), beforeCommit=dict(oid=before),
                     afterCommit=dict(oid=after))
        return dict(data=dict(viewer=dict(login="worker"), node=dict(
            baseRefOid=self.tip, headRefOid=current, timelineItems=dict(nodes=[event]))))

    def test_prior_event_retries_read_only_before_same_pr_merge(self):
        self.advance()
        api = self.api_fake
        reads = []
        def delayed(endpoint, *args):
            if endpoint == "graphql" and "HEAD_REF_FORCE_PUSHED_EVENT" in " ".join(args):
                reads.append(self.updated)
                if len(reads) == 1:
                    return self.timeline(self.base, self.head, self.updated)
            return api(endpoint, *args)
        delay=unittest.mock.Mock()
        with patch.dict(fixture.scope, api=delayed,time=SimpleNamespace(sleep=delay)):
            self.test_rebase_same_pr_revalidates_new_head()
        delay.assert_called_once_with(1)
        self.assertEqual(reads, [self.updated, self.updated])

    def test_prior_event_never_proves_refresh(self):
        self.advance()
        saved = dict(node="PR_17", base=self.base, head=self.head, ack_head=self.head)
        prior = self.timeline(self.base, self.head, self.head)
        api = unittest.mock.Mock(return_value=prior)
        delay=unittest.mock.Mock()
        with patch.dict(fixture.scope,api=api,time=SimpleNamespace(sleep=delay)):
            with self.assertRaisesRegex(SystemExit, "original rebase event"):
                fixture.scope["rebase_event"](saved, self.tip)
        self.assertEqual(api.call_count, 5)
        self.assertEqual([c.args[0] for c in delay.call_args_list], [1, 2, 4, 8])
        self.assertTrue(all("query=query(" in " ".join(c.args) for c in api.call_args_list))

    def test_prior_event_refuses_wrong_actor_or_conflicting_head(self):
        self.advance()
        saved = dict(node="PR_17", base=self.base, head=self.head, ack_head=self.head)
        prior = self.timeline(self.base, self.head, "a"*40)
        for original, replies in (
            (saved, [self.timeline(self.base, self.head, self.head, actor="someone-else")]),
            (saved, [self.timeline(self.base, "b"*40, "a"*40)]),
            (dict(saved, ack_head="b"*40), [prior]),
            (saved, [prior, self.timeline(self.head, "b"*40, "b"*40)]),
        ):
            api = unittest.mock.Mock(side_effect=replies)
            delay=unittest.mock.Mock()
            with patch.dict(fixture.scope,api=api,time=SimpleNamespace(sleep=delay)):
                with self.assertRaises(SystemExit):
                    fixture.scope["rebase_event"](original, self.tip)
            self.assertEqual(api.call_count, len(replies))
            self.assertEqual(delay.call_count, len(replies)-1)

    def test_merged_recovery_reuses_only_original_binding(self):
        fixture.scope["verify_tree"] = self.real_verify
        self.invoke()
        self.assertEqual(self.invoke()["merge"], fixture.MERGE)
        with self.assertRaises(SystemExit):
            self.invoke("different")
        self.assertEqual(self.effects, ["push", "create", "rebase", "merge"])

    def test_edit_during_new_checks_stops_merge(self):
        self.fail = "edited"
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create", "rebase"])

    def test_overlapping_change_held_before_rebase(self):
        self.fail = "conflict"
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create"])

    def test_foreign_pr_held_before_rebase(self):
        self.fail = "owner"
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create"])

    def test_no_update_permission_held(self):
        self.fail = "no-rights"
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push","create"])

    def test_changed_rebased_content_held(self):
        self.fail = "tampered"
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create", "rebase"])

    def test_late_check_after_rebase_rewatches_and_revalidates(self):
        self.fail = "late"
        with patch("builtins.print") as log:
            self.assertEqual(self.invoke()["merge"], fixture.MERGE)
        self.assertIn("before", str(log.call_args_list))
        self.assertNotIn("private detail", str(log.call_args_list))
        self.assertEqual(self.checked, [self.head, self.updated, self.updated])
        self.assertEqual(self.reads, ["before", "before", "after"])
        # Two checks on the refreshed head plus the final pre-mutation scope recheck.
        self.assertEqual(self.scopes.count(self.updated), 3)
        self.assertEqual(self.effects, ["push", "create", "rebase", "merge"])

    def test_late_check_retry_bounded(self):
        self.fail = "late-persistent"
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke()
        self.assertEqual(self.reads, ["before", "before"])
        self.assertEqual(self.effects, ["push", "create", "rebase"])

    def test_failed_or_changed_rollup_does_not_rewatch(self):
        for self.fail in ("late-failed", "late-changed"):
            with self.assertRaises(subprocess.CalledProcessError):
                self.invoke()
        self.assertEqual(self.reads, ["before", "before"])
        self.assertEqual(self.checked, [self.head, self.updated, self.updated])
        self.assertEqual(self.effects, ["push", "create", "rebase"])

    def test_new_checks_fail(self):
        self.fail = "checks"
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create", "rebase"])

    def test_unknown_outcome_original_still_visible_never_retries_mutation(self):
        self.fail = "unknown"
        with self.assertRaises(subprocess.TimeoutExpired):
            self.invoke()
        self.fail = ""
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create", "rebase"])

    def test_lost_response_changed_remote_never_replays_mutation(self):
        self.fail = "lost"
        with self.assertRaises(subprocess.TimeoutExpired):
            self.invoke()
        self.fail = ""
        with self.assertRaises(SystemExit):
            self.invoke()
        self.assertEqual(self.effects, ["push", "create", "rebase"])
