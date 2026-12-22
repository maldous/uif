"""Disposable Git/GitHub fixture with actual production-source receiver."""
import subprocess
from contextlib import nullcontext
from unittest.mock import patch

from custody_receiver import Authority, CustodyError, Receiver
import test_publish as fixture
import test_successor_receipts as original


class TestGitHubReceiver(original.TestSuccessorReceipts):
    locals().update({name: None for name in vars(original.TestSuccessorReceipts)
                     if name.startswith("test_")})

    def setUp(self):
        super().setUp()
        root = fixture.scope["RECEIPTS"]
        root.mkdir(mode=0o700)
        self.now = 0
        self.auth = Authority(root, clock=lambda:self.now,boot_id="test-boot")
        self.owner = self.auth.acquire("publisher-A",eligible=True,ttl_seconds=10)
        self.crash_at_push = False

    def run_fake(self,*args,**options):
        result = super().run_fake(*args,**options)
        if self.crash_at_push and args[0] == "git" and "push" in args:
            self.crash_at_push = False
            raise subprocess.TimeoutExpired("git",60)
        return result

    def publish_as(self,token):
        return fixture.publish(*self.args,run_identity=self.identity,
                               check_scope=lambda:None,effect_receiver=Receiver(self.auth,token))

    def take_over(self):
        self.now = 10
        return self.auth.acquire("publisher-B",eligible=True,ttl_seconds=10)

    def test_landed_branch_lost_response_readback_then_single_successor_pr_and_merge(self):
        self.crash_at_push = True
        with self.assertRaises(subprocess.TimeoutExpired):
            self.publish_as(self.owner)
        self.assertEqual(self.effects,["push"])
        new = self.take_over()
        with self.assertRaisesRegex(CustodyError,"stale owner"):
            self.publish_as(self.owner)
        self.assert_original_receipt(self.publish_as(new))
        self.assert_original_receipt(self.publish_as(new))
        self.assertEqual(self.effects,["push","create","merge"])

    def test_stale_during_checks_cannot_merge_even_with_unchanged_head(self):
        old = self.run_fake
        def failover(*args,**kwargs):
            if args[0] == "gh":
                self.take_over()
            return old(*args,**kwargs)
        with patch.dict(fixture.scope,run=failover),self.assertRaisesRegex(CustodyError,"stale owner"):
            self.publish_as(self.owner)
        self.assertEqual(self.effects,["push","create"])

    def test_unknown_original_merge_never_sent_twice_across_receiver_epoch(self):
        self.merge_outcome = "unknown-open"
        with self.assertRaises(subprocess.CalledProcessError):
            self.publish_as(self.owner)
        new = self.take_over()
        self.merge_outcome = ""
        with self.assertRaisesRegex(SystemExit,"unconfirmed original merge"):
            self.publish_as(new)
        self.assertEqual(self.effects,["push","create","merge"])

    def test_native_recovery_only_reads_original_destination(self):
        original_run = self.run_fake
        original_api = self.api_fake
        self.merge_outcome = "landed-lost"

        def fail_read_once(*args, **kwargs):
            if args[0] == fixture.scope["READER"] and args[1] == "after":
                raise subprocess.CalledProcessError(1, "read-document")
            return original_run(*args, **kwargs)

        with patch.dict(fixture.scope, run=fail_read_once):
            with self.assertRaises(subprocess.CalledProcessError):
                self.publish_as(self.owner)
        self.assertEqual(self.effects, ["push", "create", "merge"])

        def read_only(endpoint, *args):
            self.assertEqual(args, ())
            response = original_api(endpoint, *args)
            if endpoint.endswith("/pulls/17"):
                response["merge_commit_sha"] = fixture.MERGE
            return response

        with patch.dict(fixture.scope, api=read_only):
            recovered = fixture.scope["recover_original_merges"](readback=nullcontext)
            self.assertEqual(recovered,[dict(issue="UIF-9",pr="17",state="verified",merge=fixture.MERGE)])
            self.assertEqual(fixture.scope["recover_original_merges"](readback=nullcontext), [])
        self.assertEqual(self.effects, ["push", "create", "merge"])

    def test_merge_snapshot_later_pending_not_skipped_when_earlier_rows_settle(self):
        import json
        root=fixture.scope["RECEIPTS"]
        for n in range(100,166):
            (root/f"merge-{n}.json").write_text(json.dumps({"phase":"sending"}))
        take=fixture.scope["pending_merge_snapshot"]()
        self.assertEqual(len(take),66)
        (root/"merge-100.json").write_text(json.dumps({"phase":"verified"}))
        # First page omits settled row, but second page still begins at 164.
        recover=fixture.scope["recover_original_merges"]
        first=recover(snapshot=take,readback=nullcontext)
        later=recover(snapshot=take,after=64,readback=nullcontext)
        self.assertEqual(len(first),63)
        self.assertEqual([r["receipt"] for r in later],["merge-164.json","merge-165.json"])

    def reserve_exact_wake(self):
        import json
        import original_reentry
        record=fixture.scope["record"]
        def interrupt(file,data,**opts):
            record(file,data,**opts)
            if file.name=="merge-17.json" and data["phase"]=="reserved":
                raise InterruptedError("after reservation")
        with patch.dict(fixture.scope,record=interrupt),self.assertRaises(InterruptedError):
            self.publish_as(self.owner)
        directory=fixture.scope["RECEIPTS"]
        journal=json.loads((directory/"merge-17.json").read_text())
        marker=dict(issue="UIF-9", issue_id="original-issue",run_id="run-original",
                    run_identity=self.identity,branch=fixture.BRANCH,staged_head=self.head,
                    pr="17",node="PR_17",owner=42,public_branch=self.public,
                    remote_head=self.head,remote_base=self.base,tree=journal["tree"])
        original_reentry.record_wake(directory,marker,record=record)
        return marker

    def test_exact_reserved_wake_never_creates_missing_original_pr(self):
        marker=self.reserve_exact_wake()
        self.pr=None
        with self.assertRaisesRegex(SystemExit,"queued original PR not found"):
            fixture.publish(*self.args,run_identity=self.identity,check_scope=lambda:None,
                            effect_receiver=Receiver(self.auth,self.owner),wake_marker=marker)
        self.assertEqual(self.effects,["push","create"])

    def test_exact_reserved_wake_rechecks_pr_under_receiver_after_last_readback(self):
        marker=self.reserve_exact_wake()
        current=self.run_fake
        def changed(*args,**kwargs):
            result=current(*args,**kwargs)
            if args[0]==fixture.scope["READER"] and args[1]=="before":
                self.pr["node_id"]="PR-replacement"
            return result
        with patch.dict(fixture.scope,run=changed),self.assertRaisesRegex(RuntimeError,"not the exact open original"):
            fixture.publish(*self.args,run_identity=self.identity,check_scope=lambda:None,
                            effect_receiver=Receiver(self.auth,self.owner),wake_marker=marker)
        self.assertEqual(self.effects,["push","create"])

    def test_exact_reserved_wake_performs_only_same_original_merge(self):
        marker=self.reserve_exact_wake()
        result=fixture.publish(*self.args,run_identity=self.identity,check_scope=lambda:None,
                               effect_receiver=Receiver(self.auth,self.take_over()),wake_marker=marker)
        self.assert_original_receipt(result)
        self.assertEqual(self.effects,["push","create","merge"])
