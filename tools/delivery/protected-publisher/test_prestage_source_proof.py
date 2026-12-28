"""Exact pre-stage correction role does not create a second publication authority."""
import runpy,unittest
from pathlib import Path
from unittest.mock import patch

HERE=Path(__file__).parent
class PreStageProof(unittest.TestCase):
    def test_role_schema_requires_exact_archived_index_and_original(self):
        m=runpy.run_path(str(HERE/"finish-document"))
        stage="pre-stage-correction:run-abcd"
        claim=dict(stage=stage,role_profile="pool-b",run_id="run-dcba",profile="pool-b",backend="opencode",
                   pool="shared",host="",command_sha256="a"*64,session="new-session",
                   correction_author_run_id="run-abcd",correction_base="b"*40,correction_head="b"*40,
                   correction_tree="c"*40,correction_failure_sha256="d"*64,
                   correction_archive_ref="refs/itervox/prestage-failed/run-abcd")
        m["native_launch_shape"](claim,stage)
        for altered in (dict(correction_head="e"*40),dict(correction_archive_ref="refs/heads/other"),
                        dict(correction_failure_sha256="f"),dict(stage="other")):
            with self.assertRaises(SystemExit):
                m["native_launch_shape"](dict(claim,**altered),stage)

    def test_recovered_fresh_role_must_not_reuse_failed_session_or_skip_history(self):
        m=runpy.run_path(str(HERE/"finish-document"));verify=m["verify_native_prestage_correction"]
        old=dict(Identifier="UIF-9",runID="run-abcd",Status="failed",Kind="",agentSessionID="old",
                 branchName="feature/uif-9-test",repositoryRoute={})
        new=dict(Identifier="UIF-9",runID="run-dcba",Status="succeeded",Kind="",agentSessionID="new",
                 branchName=old["branchName"],nativeClaimStage="pre-stage-correction:run-abcd",publicationPending={})
        claim=dict(correction_author_run_id=old["runID"],role_profile="pool")
        pinned=dict(identifier="UIF-9",branch_name=old["branchName"],route={"key":"anqr-general"},
                    native_stages={new["nativeClaimStage"]:claim})
        history=[old,new]
        with patch.dict(verify.__globals__,read=lambda _:history,match_native_role=lambda *_a,**_k:True,
                        native_route_history=lambda *_a,**_k:None):
            self.assertEqual(verify(pinned,pinned,new),old)
            enrollment = {"profiles": {"new-owner": {}},
                          "routes": {"new-route": {"ordinary_watch": True, "profile": "new-owner"}}}
            with patch.dict(verify.__globals__, owner_route_config=lambda: enrollment):
                prospective = dict(pinned, route={"key": "new-route"})
                self.assertEqual(verify(prospective, prospective, new), old)
                with patch.dict(enrollment["routes"]["new-route"], ordinary_watch=False):
                    with self.assertRaisesRegex(SystemExit, "outside approved ordinary source"):
                        verify(prospective, prospective, new)
            for altered in (dict(agentSessionID="old"),dict(publicationPending={"unexpected":True})):
                row=new if "agentSessionID" in altered else old;saved=dict(row);row.update(altered)
                try:
                    with self.assertRaises(SystemExit):verify(pinned,pinned,new)
                finally:row.clear();row.update(saved)
            history.insert(1,dict(runID="unexpected",Identifier="UIF-9"))
            with self.assertRaises(SystemExit):verify(pinned,pinned,new)

    def test_held_prestage_correction_binds_exact_consecutive_host_and_failed_review_role(self):
        m=runpy.run_path(str(HERE/"finish-document"));verify=m["verify_native_prestage_correction"]
        stage="pre-stage-correction:run-abcd"
        failed=dict(Identifier="UIF-9",runID="run-abcd",Status="failed",Kind="",agentSessionID="old",
                    branchName="feature/uif-9-test",repositoryRoute={},nativeClaimStage="owner-review-correction:run-bbbb")
        source=dict(Identifier="UIF-9",runID="run-dcba",Status="input_required",Kind="",agentSessionID="new",
                    branchName=failed["branchName"],nativeClaimStage=stage)
        host=dict(Identifier="UIF-9",runID="run-aaaa",Status="succeeded",Kind="",nativeCommittedStageRecovery=True,
                  nativeCommittedStageSourceRunID=source["runID"],publicationPending={"run_id":source["runID"]})
        claim=dict(correction_author_run_id=failed["runID"],role_profile="pool")
        pinned=dict(identifier="UIF-9",branch_name=failed["branchName"],route={"key":"cix-public-general"},
                    native_stages={stage:claim})
        history=[failed,source,host];calls=[]
        def verify_prior(p,c,r,**kw):
            calls.append((r,kw));self.assertEqual(kw,dict(historical=True,failed_intermediate=True))
        with patch.dict(verify.__globals__,read=lambda _:history,match_native_role=lambda *_a,**_k:True,
                        native_route_history=lambda *_a,**_k:None,verify_native_review_correction=verify_prior):
            self.assertEqual(verify(pinned,pinned,source,held_host=host),failed)
            self.assertEqual(calls[0][0],failed)
            with self.assertRaises(SystemExit):verify(pinned,pinned,source)
            for alteration in (dict(nativeCommittedStageSourceRunID="run-ffff"),dict(nativeCommittedStageRecovery=False),
                               dict(publicationPending={"run_id":"run-ffff"})):
                with self.assertRaises(SystemExit):verify(pinned,pinned,source,held_host=dict(host,**alteration))
            history.insert(2,dict(Identifier="UIF-9",runID="run-bbbb"))
            with self.assertRaises(SystemExit):verify(pinned,pinned,source,held_host=host)
            history.pop(2)
            with patch.dict(verify.__globals__,verify_native_review_correction=lambda *_a,**_k: (_ for _ in ()).throw(SystemExit("old review proof failed"))):
                with self.assertRaisesRegex(SystemExit,"old review proof failed"):verify(pinned,pinned,source,held_host=host)

    def test_terminal_clean_phase_is_distinct_from_git_diff_check_failure(self):
        import json,hashlib
        m=runpy.run_path(str(HERE/"finish-document"));verify=m["verify_prestage_failure_archive"]
        uid="72727272-7272-4727-8727-727272727272";item=dict(ID=uid,Identifier="UIF-9")
        failed=dict(runID="run-abcd");run=dict(nativeClaimStage="pre-stage-correction:run-abcd",repositoryRoute={})
        pinned=dict(native_stages={run["nativeClaimStage"]:{}})
        receipt=dict(version=1,phase="trusted-model-terminal-failed-clean-source")
        raw=json.dumps(receipt).encode()
        expected=hashlib.sha256((uid+"\0"+failed["runID"]).encode()).hexdigest()
        reads=[]
        def read(path,*a,**kw):
            reads.append(path.name)
            self.assertEqual(path.name,"pre-stage-failure-"+expected+".json")
            return raw
        with patch.dict(verify.__globals__,verify_native_prestage_correction=lambda *_a,**_k:failed,
                        private_unsent_evidence=read,verify_terminal_clean_failure_archive=lambda *args:args[-1]==raw):
            self.assertTrue(verify("cix-public",item,run,pinned,None))
            self.assertEqual(len(reads),1)
        # The dedicated verifier cannot be bypassed for a terminal receipt.
        def reject(*_):raise SystemExit("terminal original not qualified")
        with patch.dict(verify.__globals__,verify_native_prestage_correction=lambda *_a,**_k:failed,
                        private_unsent_evidence=read,verify_terminal_clean_failure_archive=reject):
            with self.assertRaisesRegex(SystemExit,"terminal original not qualified"):
                verify("cix-public",item,run,pinned,None)

if __name__=="__main__":unittest.main()
