import copy
import unittest
import offmenu_validation_profiles as p

UID="5a11f7a6-a132-4b2e-8caa-7ae2892cb845"
ENV=next(iter(p.PYTHON_ENVIRONMENTS))
HEAD="b"*40
TREE="c"*40

def fixture(profile, paths, tests):
    identity={"issue_id":UID,"run_id":"run-0123456789abcdef","repository":p.REPO,
              "branch":"feature/uif-9999-synthetic","public_branch":"feature/uif-9999-"+HEAD[:12],
              "base":"a"*40,"head":HEAD,"tree":TREE,"paths":sorted(paths)}
    authority={"owner_id":p.OWNER,"issue_id":UID,"team_id":p.TEAM,"project_id":p.PROJECT,"repository":p.URL,
               "public":True,"ordinary_source":True,"description_sha256":"d"*64,"paths":sorted(paths)}
    blobs={x:"f"*40 for x in sorted(tests)}
    environment=ENV if profile=="python-affected" else p.EDGE_ENVIRONMENT
    selection={"version":"offmenu-owner-validation-profile/v2","source_authority_sha256":p.fingerprint(authority),
               "profile":profile,"test_paths":sorted(tests),"test_blob_sha1":dict(blobs),"environment_sha256":environment}
    trusted=dict(trusted_head=HEAD,trusted_tree=TREE,tracked_test_blobs=blobs,qualified_profile=profile,qualified_environment_sha256=environment)
    return identity,authority,selection,trusted

def plan(f):return p.plan(f[0],f[1],"UIF-9999",f[2],**f[3])

class ProfileTest(unittest.TestCase):
    def test_actual_existing_command_families(self):
        test="tests/test_reference_adapters.py"
        f=fixture("python-affected",["src/offmenu/refresh/reference_adapters.py",test],[test])
        a=plan(f);self.assertEqual(a["plan"]["commands"],[["python3","-m","unittest","discover","-s","tests","-p","test_reference_adapters.py","-v"]])
        gold="tools/source-processing/tests/test_gold_recipe_actions.py"
        f=fixture("python-affected",["tools/source-processing/gold_recipe_actions.py",gold],[gold])
        b=plan(f);self.assertEqual(b["plan"]["commands"][0][5],"tools/source-processing/tests")
        self.assertNotEqual(a["operation_key"],b["operation_key"]);self.assertLessEqual(len(a["operation_id"]),38)
        self.assertEqual(plan(f),b)
        edge="tests/edge/source-barcode-index-budget.test.mjs"
        c=plan(fixture("edge-affected",["apps/web/server/source-barcode-api/source-barcode-handler.mjs",edge],[edge]))
        self.assertEqual(c["plan"]["commands"],[p.NPM_LOCKED,["node","--test",edge]])
        built="tests/edge/locale-html.test.mjs"
        d=plan(fixture("edge-built-affected",[built],[built]))
        self.assertEqual(d["plan"]["commands"],[p.NPM_LOCKED,["npm","run","build"],["node","--test",built]])
        self.assertNotEqual(d["operation_id"],c["operation_id"])
    def test_no_arbitrary_owner_or_command(self):
        t="tests/test_common_data.py";f=fixture("python-affected",[t],[t])
        for key,value in [("owner_id","other"),("repository","other"),("ordinary_source",False),("public",False)]:
            x=copy.deepcopy(f);x[1][key]=value;x[2]["source_authority_sha256"]=p.fingerprint(x[1])
            with self.assertRaises(ValueError):plan(x)
        for key,value in [("profile","bash"),("profile","test"),("environment_sha256","0"*64),("test_blob_sha1",{t:"0"*40}),("source_authority_sha256","0"*64)]:
            x=copy.deepcopy(f);x[2][key]=value
            with self.assertRaises(ValueError):plan(x)
        x=copy.deepcopy(f);x[2]["command"]=["curl","anything"]
        with self.assertRaises(ValueError):plan(x)
    def test_no_untracked_or_escape_or_unrelated_selection(self):
        for t in ("../../tests/test_bad.py","tests/secrets/test_bad.py","tests/test_bad.py;sh","tests/test_bad.py\n","-test.py","tests/test_bad.py/","tests/.hidden/test_bad.py","tools/source-processing/tests/../test_bad.py","tests/test_bad.py\\x","tests/edge/locale-html.test.mjs","tests/test_bad.py "):
            f=fixture("python-affected",[t],[t])
            with self.assertRaises(ValueError):plan(f)
        t="tests/test_common_data.py";f=fixture("python-affected",[t],[t])
        x=copy.deepcopy(f);x[3]["tracked_test_blobs"]={}
        with self.assertRaises(ValueError):plan(x)
        x=copy.deepcopy(f);x[3]["trusted_tree"]="0"*40
        with self.assertRaises(ValueError):plan(x)
        x=copy.deepcopy(f);x[2]["test_paths"]=["tests/test_execution.py"]
        with self.assertRaises(ValueError):plan(x)
    def test_changed_test_omission_and_identity_are_distinct(self):
        t="tests/test_common_data.py";u="tests/test_execution.py"
        f=fixture("python-affected",[t,u],[t])
        with self.assertRaises(ValueError):plan(f)
        f=fixture("python-affected",[t],[t]);a=plan(f);b=copy.deepcopy(f);b[0]["run_id"]="run-1111111111111111"
        self.assertNotEqual(a["operation_id"],plan(b)["operation_id"])
        b=copy.deepcopy(f);b[0]["head"]=b[0]["base"]
        with self.assertRaises(ValueError):plan(b)
        b=copy.deepcopy(f);b[3]["qualified_profile"]="edge-affected"
        with self.assertRaises(ValueError):plan(b)
    def test_exact_variant_selection_and_missing_test_scope(self):
        t="tests/test_common_data.py"
        keys=list(p.PYTHON_ENVIRONMENTS)
        self.assertEqual(len(keys),2)
        results=[]
        for key in keys:
            f=fixture("python-affected",[t],[t])
            f[2]["environment_sha256"]=key
            f[3]["qualified_environment_sha256"]=key
            results.append(plan(f))
        self.assertNotEqual(results[0]["operation_id"],results[1]["operation_id"])
        # Source authority alone does not invent a test target (UIF1590 class).
        with self.assertRaises(ValueError):
            plan(fixture("python-affected",["src/offmenu/refresh/reference_adapters.py"],[]))
    def test_existing_v1_web_not_reinterpreted(self):
        t="tests/web/entry-privacy.test.mjs"
        with self.assertRaises(ValueError):plan(fixture("test",[t],[t]))
        with self.assertRaises(ValueError):plan(fixture("edge-affected",[t],[t]))

if __name__=="__main__":unittest.main()
