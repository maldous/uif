"""Synthetic owner scope and policy only; no production owner selection."""
import copy,hashlib,unittest
from unittest.mock import patch
from offmenu_profile_selection_producer import APPLICABILITY_POLICY,choose_profile,prepare_reviewed_profile_reservation
from offmenu_validation_profiles import OWNER,TEAM,PROJECT,URL
from test_offmenu_profile_selection import ProfileSelection
from pathlib import Path
from offmenu_profile_selection import raw_json,raw_sha,selection_name
from offmenu_validation import _record

PYENV="044f534896114956718be0948d5cdff133a050a1cd7c016019f78384b86f9c55"
EDGEENV="f465d94eab6008dbcad912fe447cd910fec2aa2ebc4df89822f4ea934cfc3739"
UNIT={"profile_applicability_policy":APPLICABILITY_POLICY}
PROFILES={"profiles":{p:dict(environment_sha256=e,qualification_receipt_sha256="a"*64) for p,e in (
    ("python-affected",PYENV),("edge-affected",EDGEENV),("edge-built-affected",EDGEENV))}}

def auth(description,paths):
    return dict(owner_id=OWNER,team_id=TEAM,project_id=PROJECT,repository=URL,public=True,ordinary_source=True,
                issue_id="11111111-1111-4111-8111-111111111111",description_sha256=hashlib.sha256(description.encode()).hexdigest(),
                paths=sorted(paths))

class ProfileProducer(unittest.TestCase):
    def test_no_adopted_policy_or_wrong_owner_no_choice(self):
        d="In current owner synthetic test plan require exact regression."
        a=auth(d,["tests/test_afcd_import.py","tools/data-processing/import_afcd.py"])
        self.assertIsNone(choose_profile(d,a,PROFILES,{}))
        self.assertIsNone(choose_profile(d+" changed",a,PROFILES,UNIT))
        self.assertIsNone(choose_profile(d,dict(a,owner_id="other"),PROFILES,UNIT))
        self.assertIsNone(choose_profile(d,a,PROFILES,{"profile_applicability_policy":dict(APPLICABILITY_POLICY,python="default")}))
        self.assertEqual(choose_profile(d,a,PROFILES,UNIT),"python-affected")
        for paths in (["src/offmenu/refresh/portfolio37.py"],["tests/test_afcd_import.py","src/offmenu/secrets/key.py"],["tests/test_afcd_import.py","tests/edge/locale-html.test.mjs"]):
            self.assertIsNone(choose_profile(d,auth(d,paths),PROFILES,UNIT))

    def test_edge_requires_positive_nonambiguous_task_intent(self):
        paths=["apps/web/server/source-barcode-api/source-barcode-handler.mjs","tests/edge/source-barcode-index-budget.test.mjs"]
        for text,want in (("Exercise the isolated handler with synthetic fetch.","edge-affected"),
                          ("Extend the local built Worker response test using fixtures.","edge-built-affected"),
                          ("Exercise the existing edge test.",None),
                          ("Exercise the isolated handler and local built Worker test.",None),
                          ("Do not build the Worker; observe an existing local built Worker response.",None),
                          ("Exercise existing test.\nRemaining work from an old built Worker test.",None)):
            self.assertEqual(choose_profile(text,auth(text,paths),PROFILES,UNIT),want)
        cfg=copy.deepcopy(PROFILES);cfg["profiles"].pop("edge-built-affected")
        d="Extend the local built Worker response test using fixtures."
        self.assertIsNone(choose_profile(d,auth(d,paths),cfg,UNIT))

    def test_producer_no_write_and_current_unit_policy_missing(self):
        f=ProfileSelection();self.addCleanup(f.doCleanups)
        root,s,p,en,a,req,_,_=f.make()
        before=set(root.iterdir())
        with patch("offmenu_profile_selection_producer.profile_git_readback") as readback:
            self.assertIsNone(prepare_reviewed_profile_reservation(s,p,a,en,"unapproved synthetic fixture"))
            readback.assert_not_called()
        self.assertEqual(set(root.iterdir()),before)

    def test_actual_synthetic_bound_unit_policy_prepares_but_does_not_reserve(self):
        f=ProfileSelection();self.addCleanup(f.doCleanups)
        root,s,p,en,a,req,kw,cfg=f.make()
        description="Existing owner requests invented test regression."
        authsha=hashlib.sha256(description.encode()).hexdigest()
        a=dict(a,description_sha256=authsha);p["source_authority"]=a;s["source_authority"]=a
        unit_raw=raw_json(UNIT);u=Path(en["unit_source_review"]["path"]);u.write_bytes(unit_raw)
        units=raw_sha(unit_raw);cfg["unit_source_review_sha256"]=units
        en["unit_source_review"]["sha256"]=units
        pin=raw_sha(raw_json(cfg));_record(root/("offmenu-profile-config-"+pin+".json"),cfg)
        en["owner_profile_config_sha256"]=pin;p["route"]["owner_profile_config_sha256"]=pin
        before=set(root.iterdir())
        with patch("offmenu_profile_selection_producer.profile_git_readback",return_value=kw) as readback:
            got=prepare_reviewed_profile_reservation(s,p,a,en,description)
            self.assertIsNotNone(got)
            self.assertEqual(got[1]["selection"]["profile"],"python-affected")
            self.assertEqual(got[1]["owner_config_sha256"],pin)
            self.assertEqual(got[2]["selection"]["source_authority_sha256"],got[1]["source_authority_sha256"])
            readback.assert_called_once()
        self.assertEqual(set(root.iterdir()),before)
        self.assertFalse((root/selection_name(s["issue_id"],s["run_id"],s["head"])).exists())

if __name__=="__main__":unittest.main()
