"""Cloud report-only wrapper identity; no actual model/provider or site effects."""
import hashlib,json,os,runpy,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

M=runpy.run_path(str(Path(__file__).with_name("cloud-report-author-terminal-opencode")))
OWNER="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
UID="bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
TEAM="53f584e7-70a1-4b1e-b982-b815210e47d4"
PROJECT="b434235f-cc3f-4077-b031-1ff52d7b63cf"
REPO="https://github.com/maldous/aldous-info-platform.git"

class CloudReportScope(unittest.TestCase):
    def test_exact_terminal_v2_cloud_only(self):
        check=M["evidence_terminal_packet_failure"]
        fields="version phase issue_id identifier route_key repository branch original_run_id description_sha256 base tree journal_sha256 launcher_sha256 config_sha256 session_sha256 session_store_key session_busy_ms session_idle_ms idle_outcome error_type http_status assistant_error_sha256 idle_error_sha256 user_message_count assistant_message_count idle_message_count session_part_count job_count tools clean_source report_absent source_stage_absent local_staged_ref_absent protected_report_acceptance_absent receiver_intent_count failure_class limit_tpm requested_tpm"
        packet=dict.fromkeys(fields.split())
        packet.update(version=2,route_key="cloud-report",http_status=429,error_type="provider.invalid-request",
                      failure_class="groq-tpm-request-too-large",limit_tpm=8000,requested_tpm=8076)
        self.assertTrue(check(packet))
        for change in (dict(route_key="anqr-report"),dict(route_key="cix-public-general"),dict(version=3),
                       dict(error_type="provider.rate-limit"),dict(failure_class="generic-429"),dict(http_status=400),
                       dict(limit_tpm=True),dict(limit_tpm=0),dict(requested_tpm=8000),dict(requested_tpm=1000000000),
                       dict(unexpected="effect")):
            with self.subTest(change=change):self.assertFalse(check(dict(packet,**change)))
        for typ,status,expected in (("provider.rate-limit",429,True),("provider.invalid-request",429,False),("provider.rate-limit",400,False)):
            self.assertEqual(check(dict(version=1,error_type=typ,http_status=status)),expected)

    def test_exact_zero_write_original_and_negative_bindings(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp); reg=base/"registry"; reg.mkdir(mode=0o700)
            route=dict(team=TEAM,project=PROJECT,repository=REPO,base="develop",
                       root=str(base/"workspaces"),staging=str(base/"outgoing.git"),
                       source_owner_id=OWNER,source_paths=[],source_roots=[],source_registry_root=str(reg),
                       source_evidence_only=True,editable_roots=[],issue_scopes={},
                       reviewer_profile="cloud-reviewer",source_explicit_repository=True,route_key="cloud-report")
            auth=dict(owner_id=OWNER,issue_id=UID,team_id=TEAM,project_id=PROJECT,repository=REPO,
                      public=True,ordinary_source=False,evidence_only=True,description_sha256="a"*64)
            binding=dict(key="cloud-report",team_id=TEAM,project_id=PROJECT,clone_url=REPO,
                         base_branch="develop",root=route["root"],staging_url=route["staging"],
                         source_owner_id=OWNER,source_evidence_only=True,source_explicit_repository=True,
                         reviewer_profile="cloud-reviewer",source_paths=[],source_roots=[])
            record=dict(issue_id=UID,identifier="UIF-9999",branch_name="feature/uif-9999-fixture",route=binding,source_authority=auth)
            path=reg/("route-"+hashlib.sha256(UID.encode()).hexdigest()+".json")
            def write(value):
                path.write_text(json.dumps(value));path.chmod(0o600)
            write(record)
            env=dict(ITERVOX_ROUTE_KEY="cloud-report",ITERVOX_ROUTE_BRANCH=record["branch_name"],
                     ITERVOX_ROUTE_SOURCE_AUTHORITY=json.dumps(auth))
            with patch.dict(os.environ,env,clear=True),patch.object(Path,"cwd",return_value=base/"UIF-9999"):
                self.assertEqual(M["owner_bound_paths"](route,UID),auth)
                self.assertEqual(M["verify_owner_original"](route,auth),record)
                for bad in (dict(route,source_paths=["README.md"]),dict(route,project="wrong"),dict(route,repository="https://github.com/maldous/anqr-v3.git")):
                    with self.assertRaises(SystemExit):M["owner_bound_paths"](bad,UID)
                for bad in (dict(binding,reviewer_profile="anqr-reviewer"),dict(binding,key="cloud-general"),dict(binding,source_explicit_repository=False),dict(binding,source_roots=["dist"])):
                    write(dict(record,route=bad))
                    with self.assertRaises(SystemExit):M["verify_owner_original"](route,auth)
                write(record)
                with patch.dict(os.environ,{"ITERVOX_ROUTE_KEY":"anqr-report"}):
                    with self.assertRaises(SystemExit):M["owner_bound_paths"](route,UID)
                with patch.dict(os.environ,{"ITERVOX_ROUTE_SOURCE_AUTHORITY":json.dumps(dict(auth,ordinary_source=True,evidence_only=False,paths=["README.md"]))}):
                    with self.assertRaises(SystemExit):M["owner_bound_paths"](route,UID)

if __name__=="__main__":unittest.main()
