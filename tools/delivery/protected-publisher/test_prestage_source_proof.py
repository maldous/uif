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
            for altered in (dict(agentSessionID="old"),dict(publicationPending={"unexpected":True})):
                row=new if "agentSessionID" in altered else old;saved=dict(row);row.update(altered)
                try:
                    with self.assertRaises(SystemExit):verify(pinned,pinned,new)
                finally:row.clear();row.update(saved)
            history.insert(1,dict(runID="unexpected",Identifier="UIF-9"))
            with self.assertRaises(SystemExit):verify(pinned,pinned,new)

if __name__=="__main__":unittest.main()
