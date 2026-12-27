"""Exact fresh reviewed ordinary launcher routes, never report or mixed CIX."""
import copy
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
class FreshOrdinaryLauncher(unittest.TestCase):
    def test_exact_ordinary_routes_and_no_evidence_widening(self):
        m=runpy.run_path(str(Path(__file__).parent/"finish-document"))
        verify=m["reviewed_ordinary_handoff_launcher"];digest=m["ORDINARY_HANDOFF_LAUNCHER_SHA256"]
        # The current launcher may advance independently of this retained generation.
        launcher_bytes = subprocess.check_output([
            "git", "--no-replace-objects", "-C", str(Path(__file__).resolve().parents[3]), "show",
            "0e2f842a21e95774117c3f1cafeb2590d14b3af8:tools/delivery/local/opencode",
        ], timeout=5)
        launcher = Path(self.enterContext(tempfile.TemporaryDirectory())) / "opencode"
        launcher.write_bytes(launcher_bytes)
        launcher.chmod(0o700)
        team="53f584e7-70a1-4b1e-b982-b815210e47d4";owner="ba297b04-d7be-4b25-b9ae-27cecdf3d411";uid="00000000-0000-4000-8000-000000999999"
        choices=(("anqr-general","e780fce4-7412-4060-90bc-68b1fc000502","https://github.com/maldous/anqr-v3.git"),
                 ("anqr-included","e780fce4-7412-4060-90bc-68b1fc000502","https://github.com/maldous/anqr-v3.git"),
                 ("cloud-general","b434235f-cc3f-4077-b031-1ff52d7b63cf","https://github.com/maldous/aldous-info-platform.git"),
                 ("cloud-included","b434235f-cc3f-4077-b031-1ff52d7b63cf","https://github.com/maldous/aldous-info-platform.git"),
                 ("offmenu","ce60c1ab-a732-4a71-8471-14c9dc393886","https://github.com/maldous/offmenu.git"))
        for key,project,repo in choices:
            route=dict(key=key,team_id=team,project_id=project,clone_url=repo,base_branch="develop",source_owner_id=owner)
            if key=="offmenu":route["reviewer_profile"]="offmenu-reviewer"
            auth=dict(owner_id=owner,issue_id=uid,team_id=team,project_id=project,repository=repo,public=True,ordinary_source=True,paths=["docs/fixture.md"])
            original=dict(issue_id=uid,route=route,source_authority=auth)
            with self.subTest(key=key):
                self.assertTrue(verify(digest,original))
                if key.endswith("-included"):
                    self.assertFalse(verify(next(iter(m["TRUSTED_LAUNCHER_SHA256"])), original))
                    check=m["included_source_generation"]
                    route["trusted_launcher"]=str(launcher.resolve())
                    with patch.dict(check.__globals__, evidence_transport_config=lambda _:("bound", {"routes":{key:{"ordinary_public":True}}})):
                        self.assertTrue(check(original,digest,["bound"]))
                        self.assertFalse(check(original,digest,["stale"]))
                        self.assertFalse(check(original,digest,[]))
                        self.assertFalse(check(original,"0"*64,["bound"]))
                for field,value in (("evidence_only",True),("ordinary_source",False),("owner_id","foreign"),("issue_id","foreign"),("project_id","foreign"),("paths",[])):
                    bad=copy.deepcopy(original);bad["source_authority"][field]=value;self.assertFalse(verify(digest,bad))
                for field,value in (("key","cix-public-general"),("key","anqr-report"),("base_branch","main"),("clone_url","foreign"),("source_owner_id","foreign")):
                    bad=copy.deepcopy(original);bad["route"][field]=value;self.assertFalse(verify(digest,bad))
                self.assertFalse(verify("0"*64,original))
        self.assertTrue(verify(next(iter(m["TRUSTED_LAUNCHER_SHA256"])),{}))
