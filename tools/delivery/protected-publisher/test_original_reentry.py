import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import original_reentry as custody


class TestOriginalReentry(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.head,self.base,self.tree="a"*40,"b"*40,"c"*40
        self.key,self.branch="UIF-9","feature/uif-9-native-original"
        self.item=dict(Identifier=self.key,ID="original-issue-uuid",State="In Review",
                       ProjectSlug=custody.PROJECT,ProjectID=custody._NATIVE_DESTINATION["project_id"],
                       TeamKey=custody.TEAM_KEY,TeamID=custody._NATIVE_DESTINATION["team_id"],Title="Original",
                       Description="exact original description")
        self.run=dict(Identifier=self.key,runID="original-run",Status="succeeded",
                      Kind=None,Title="Original",branchName=self.branch)
        e=(self.key,self.run["runID"],self.item["ID"],self.item["Description"])
        identity=hashlib.sha256(json.dumps([e,"Original"]).encode()).hexdigest()
        self.numbered=dict(binding=[identity,self.head,self.branch],node="PR-17",owner=42,
                           base=self.base,head=self.head,tree=self.tree)
        public="feature/uif-9-"+self.head[:12]
        self.original=dict(self.numbered,phase="reserved",repo=custody.REPO,pr="17",
                           issue=self.key,branch=public)
        self.pr=dict(node_id="PR-17",number=17,user={"id":42},state="open",draft=False,
            head=dict(repo={"full_name":custody.REPO},ref=public,sha=self.head),
            base=dict(repo={"full_name":custody.REPO},ref="develop",sha=self.base))
        self.record(self.root/"17.json", self.numbered)
        self.record(self.root/"merge-17.json",self.original)

    @staticmethod
    def record(path,data):
        path.write_text(json.dumps(data))

    def resolve(self, *, item=None, run=None, stage=None, pending=()):
        return custody.resolve_reserved(self.root, item or self.item,run or self.run,
                                        stage or self.head,pending,original_name="merge-17.json")

    def test_same_number_native_reviewed_successor_wake_retains_initial_binding(self):
        item=dict(self.item,ProjectID="cix-project",ProjectSlug="cix")
        initial=self.numbered.copy()
        next_numbered=dict(initial,base="d"*40,head="e"*40,tree="f"*40)
        repo="cix-project/cix"
        original_run=self.run["runID"]
        run=dict(self.run,runID="new-host-run",nativePreparedRebase=True)
        stage=dict(issue_id=item["ID"],identifier=self.key,run_id=run["runID"],branch=self.branch,
                   repository="https://github.com/"+repo+".git",base=next_numbered["base"],head=next_numbered["head"],tree=next_numbered["tree"])
        create=self.root/("create-"+self.head+".json")
        self.record(create,dict(binding=initial["binding"],owner=42,base=self.base,tree=self.tree,
                    repository=repo,title=self.key+" Update related files",body="Refs "+self.key))
        create.chmod(0o600)
        self.record(self.root/"17.json",next_numbered);(self.root/"17.json").chmod(0o600)
        (self.root/"merge-17.json").unlink()
        retained=dict(next_numbered,pr="17",public_branch=self.original["branch"],original_run_id=original_run,
                      creation_receipt_sha256=hashlib.sha256(create.read_bytes()).hexdigest())
        marker=custody.resolve_prepared(self.root,item,run,stage,(),original_name="merge-17.json",
                  repository=repo,project_id="cix-project",project_slug="cix",team_key="UIF",retained=retained)
        self.assertEqual(marker["run_id"],original_run)
        self.assertEqual(marker["staged_head"],self.head)
        self.assertEqual(marker["remote_head"],next_numbered["head"])
        self.assertEqual(marker["public_branch"],self.original["branch"])
        self.record(self.root/"merge-17.json",dict(next_numbered,phase="verified",repo=repo,pr="17",issue=self.key,branch=self.original["branch"]))
        observed=custody.resolve_reserved(self.root,item,run,next_numbered["head"],(),original_name="merge-17.json",
                 repository=repo,project_id="cix-project",project_slug="cix",team_key="UIF",phase="verified",retained=retained)
        self.assertEqual(marker,observed)
        with self.assertRaises(custody.ReentryError):
            custody.resolve_reserved(self.root,item,run,next_numbered["head"],(),original_name="merge-17.json",
                 repository=repo,project_id="cix-project",project_slug="cix",team_key="UIF",phase="verified",retained=dict(retained,pr="18"))

    def test_wake_crash_before_and_after_native_invocation_retains_same_original(self):
        marker=custody.verify_original_pr(self.resolve(),self.pr,42)
        # A crash before systemd launch leaves the exact original queued.
        custody.record_wake(self.root,marker,record=self.record)
        self.assertEqual(custody.read_wake(self.root,self.key)["binding"],marker)
        # An ambiguous launch result permits only the same exact wake again.
        self.assertEqual(custody.record_wake(self.root,self.resolve(),record=self.record),marker)
        self.assertTrue(custody.retire_wake(self.root,marker,record=self.record))
        self.assertIsNone(custody.read_wake(self.root,self.key))
        self.assertEqual(custody.read_json(self.root/"merge-17.json"),self.original)

    def test_issue_run_stage_and_remote_drift_do_not_bind(self):
        marker=self.resolve()
        for alter in (dict(item={**self.item,"Description":"new scope"}),
                      dict(run={**self.run,"runID":"other-run"}),
                      dict(item={**self.item,"ID":"other-issue"}),
                      dict(item={**self.item,"State":"Ready"}),
                      dict(stage="d"*40)):
            with self.subTest(alter=alter),self.assertRaises(custody.ReentryError):
                self.resolve(**alter)
        for pr in ({**self.pr,"node_id":"different"},
                   {**self.pr,"head":{**self.pr["head"],"sha":"d"*40}},
                   {**self.pr,"state":"closed","merged_at":"known"}):
            with self.assertRaises(custody.ReentryError):
                custody.verify_original_pr(marker,pr,42)

    def test_unknown_merge_or_other_original_effect_never_enters_wake_scan(self):
        key=("linear-publication", self.item["ID"],self.run["runID"],self.branch,self.head,
             "a"*40, "17", "https://github.com/maldous/uif/pull/17","attachment")
        with self.assertRaisesRegex(custody.ReentryError,"effect remains uncertain"):
            self.resolve(pending=(key,))
        related_other=("linear-publication","other-uuid","other-run")+key[3:]
        self.assertEqual(self.resolve(pending=(related_other,))["issue"],self.key)
        self.assertEqual(custody.reserved_snapshot(self.root),("merge-17.json",))
        self.record(self.root/"merge-17.json",dict(self.original,phase="sending"))
        self.assertEqual(custody.reserved_snapshot(self.root),())
        with self.assertRaisesRegex(custody.ReentryError,"not a demonstrably unsent"):
            self.resolve()

    def test_queued_different_original_cannot_replace_prior_wake(self):
        marker=self.resolve()
        custody.record_wake(self.root,marker,record=self.record)
        with self.assertRaisesRegex(custody.ReentryError,"another original"):
            custody.record_wake(self.root,dict(marker,run_id="other-run"),record=self.record)
        self.assertEqual(custody.read_wake(self.root,self.key)["binding"],marker)
        self.assertIsNone(custody.read_wake(self.root,"UIF-10"))

    def test_native_wake_records_original_before_systemd_and_retries_only_same_wake(self):
        from contextlib import nullcontext
        import runpy
        from unittest.mock import patch
        commands=[]
        finish=runpy.run_path(str(Path(__file__).with_name("finish-document")))["recover_reserved_wakes"]
        original=self
        class Receiver:
            @staticmethod
            def next_recovery_batch(snapshot, *, lane, size):
                assert (lane,size)==("reserved-wakes",1)
                return snapshot[:1]
            @staticmethod
            def pending_originals_snapshot():
                return ()
            readback=staticmethod(nullcontext)
        def wake(issue):
            queued=custody.read_wake(self.root,issue)
            self.assertEqual(queued["binding"],self.resolve())
            commands.append(issue)
            if len(commands)==1:
                raise TimeoutError("native wake acknowledgement lost")
        publisher=dict(RECEIPTS=self.root,record=self.record,
            run=lambda *a,**k: self.head.encode(),
            api=lambda endpoint,**kw: {"id":42} if endpoint=="user" else self.pr)
        stage=dict(route_key="uif",issue_id=self.item["ID"],identifier=self.key,run_id=self.run["runID"],
                   branch=self.branch,repository="https://github.com/"+custody.REPO+".git",
                   head=self.head,base=self.base,tree=self.tree)
        with patch.dict(finish.__globals__,pub=publisher,
                        native_uif_binding=lambda *_:{"route":{"key":stage["route_key"]}},
                        native_uif_stage=lambda *_:stage,
                        latest=lambda:{self.key:self.run},pending=lambda _:False,
                        read=lambda _:{"Issues":{self.item["ID"]:self.item}}):
            self.assertEqual(finish(Receiver(),wake=wake)["held"],1)
            self.assertEqual(finish(Receiver(),wake=wake)["woken"],1)
            self.record(self.root/"merge-17.json",dict(self.original,phase="sending"))
            self.assertEqual(finish(Receiver(),wake=wake)["woken"],0)
        self.assertEqual(commands,[self.key,self.key])
        self.assertIsNotNone(custody.read_wake(original.root,self.key))

    def test_uif_prepared_original_wakes_only_same_numbered_pr(self):
        from contextlib import nullcontext
        import runpy
        from unittest.mock import patch
        m=runpy.run_path(str(Path(__file__).with_name("finish-document")))
        hook=m["recover_reserved_wakes"]
        self.item["ProjectID"]=""
        stage=dict(route_key="uif",issue_id=self.item["ID"],identifier=self.key,run_id=self.run["runID"],
                   branch=self.branch,repository="https://github.com/maldous/uif.git",
                   head=self.head,base=self.base,tree=self.tree)
        (self.root/"merge-17.json").unlink()
        self.record(self.root/("create-"+self.head+".json"),dict(binding=self.numbered["binding"],owner=42,
                    base=self.base,tree=self.tree,repository="maldous/uif",title=self.key+" Update related files",body="Refs "+self.key))
        (self.root/"17.json").chmod(0o600)
        (self.root/("create-"+self.head+".json")).chmod(0o600)
        original=self
        class Receiver:
            pending=()
            @staticmethod
            def next_recovery_batch(snapshot,*,lane,size):return snapshot[:1]
            def pending_originals_snapshot(self):return self.pending
            readback=staticmethod(nullcontext)
        rx=Receiver()
        commands=[]
        publisher=dict(RECEIPTS=self.root,record=self.record,
            run=lambda *a,**k:self.head.encode(),api=lambda endpoint,**kw: {"id":42} if endpoint=="user" else self.pr)
        def wake(key):
            marker=custody.read_wake(self.root,key)["binding"]
            self.assertEqual(marker["pr"],"17")
            self.assertEqual(marker["remote_head"],self.head)
            commands.append(key)
        with patch.dict(hook.__globals__,pub=publisher,latest=lambda:{self.key:self.run},pending=lambda _:False,
               read=lambda _:{"Issues":{self.item["ID"]:self.item}},
               native_uif_binding=lambda *_:{"route":{}},native_uif_stage=lambda *_:stage):
            rx.pending=(("github","maldous/uif",self.numbered["binding"][0],self.head,self.branch,"create-ref","ref",self.head),)
            self.assertEqual(hook(rx,wake=wake)["held"],1)
            rx.pending=()
            self.assertEqual(hook(rx,wake=wake)["woken"],1)
            self.assertEqual(hook(rx,wake=wake)["woken"],1)
            self.pr["head"]["sha"]="d"*40
            self.assertEqual(hook(rx,wake=wake)["held"],1)
            self.assertEqual(commands,[self.key,self.key])
        self.assertFalse((self.root/"merge-17.json").exists())
        self.assertEqual(custody.read_json(self.root/"17.json"),self.numbered)

    def test_existing_issue_entry_rejects_wrong_run_after_recovery_wake(self):
        from contextlib import nullcontext
        import runpy
        from unittest.mock import Mock, patch
        queued=self.resolve()
        custody.record_wake(self.root,queued,record=self.record)
        finish=runpy.run_path(str(Path(__file__).with_name("finish-document")))["reconcile"]
        write=Mock(side_effect=AssertionError("new run must not publish on old wake"))
        class Receiver:
            @staticmethod
            def pending_originals_snapshot():
                return ()
            egress=staticmethod(nullcontext)
        publisher=dict(RECEIPTS=self.root,record=self.record,
                       run=lambda *a,**k: (self.base if a[-1]==self.head+"^" else self.head).encode())
        stage=dict(route_key="uif",issue_id=self.item["ID"],identifier=self.key,run_id=self.run["runID"],
                   branch=self.branch,repository="https://github.com/"+custody.REPO+".git",
                   head=self.head,base=self.base,tree=self.tree)
        with patch.dict(finish.__globals__,pub=publisher,
                        native_uif_binding=lambda *_:{"route":{"key":stage["route_key"]}},
                        native_uif_stage=lambda *_:stage,finish=write):
            with self.assertRaisesRegex(SystemExit,"queued original no longer matches native stage"):
                finish(self.item,dict(self.run,runID="new-run"),effect_receiver=Receiver())
        write.assert_not_called()
        self.assertIsNone(custody.read_wake(self.root,self.key))
        self.assertEqual(custody.read_json(self.root/"merge-17.json"),self.original)

    def test_deployed_main_uses_reserved_handler_in_enrolled_recovery_cli(self):
        import ast
        import contextlib
        import io
        import runpy
        from unittest.mock import Mock, patch
        hook=Path(__file__).with_name("finish-document")
        top=ast.parse(hook.read_text()).body[-1]
        self.assertIsInstance(top,ast.If)
        call=top.body[0].value
        self.assertEqual(call.func.id,"cli")
        self.assertEqual({kw.arg:kw.value.id for kw in call.keywords},{"reenter_reserved":"recover_reserved_wakes"})
        module=runpy.run_path(str(hook))
        receiver=object()
        reentry=Mock(return_value={"woken":1})
        with patch.dict(module["cli"].__globals__,recover_originals=lambda *a,**k:{"reconciled":0}), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            module["cli"](["--recover-originals"],enroll_recovery=lambda _path:receiver,
                          reenter_reserved=reentry)
        reentry.assert_called_once_with(receiver)
        self.assertEqual(json.loads(output.getvalue())["reserved_wake"],{"woken":1})
