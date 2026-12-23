import copy,json,hashlib,os,sys,unittest,types
from unittest.mock import patch
from uuid import NAMESPACE_URL,uuid5
from pathlib import Path
import importlib.util
_spec=importlib.util.spec_from_file_location("offmenu_native_validation",Path(__file__).resolve().parents[1]/"windmill/offmenu_native_validation.py")
w=importlib.util.module_from_spec(_spec);_spec.loader.exec_module(w)
OLD=w.OLD_HASHES
NEW="11f4d4ab38fdd44e" # actual independently verified deployed helper hash
IDENTIFIER="UIF-9999"
HEAD="b"*40
TREE="c"*40
ISSUE="aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa"
def ident(name):return str(uuid5(NAMESPACE_URL,"isolated-test:"+name))
def original():
    path="tests/web/entry-privacy.test.mjs"
    o=dict(issue_id=ISSUE,run_id="run-0123456789abcdef",repository=w.REPO,branch="feature/uif-9999-test",
           public_branch="feature/uif-9999-"+HEAD[:12],base="a"*40,head=HEAD,tree=TREE,paths=[path])
    auth=dict(owner_id=w.OWNER,issue_id=ISSUE,team_id=w.TEAM,project_id=w.PROJECT,
              repository=w.URL,public=True,ordinary_source=True,description_sha256="d"*64,paths=[path])
    a=dict(o,version="offmenu-original-ordinary-source/v1",identifier=IDENTIFIER,handoff_sha256="e"*64,
           source_authority=auth,source_authority_sha256=w.fingerprint(auth))
    return o,a
def job(id,path,parent,args,result,hashes):
    return dict(id=id,script_path=path,script_hash=hashes[path],job_kind="script",parent_job=parent,
                workspace_id="foo",permissioned_as="u/admin",type="CompletedJob",success=True,
                canceled=False,is_skipped=False,args=copy.deepcopy(args),result=copy.deepcopy(result))
class Fake:
    def __init__(self,records,newid):
        self.records=records;self.newid=newid;self.launches=[];self.reads=[]
    def get_job(self,id):
        self.reads.append(id)
        return copy.deepcopy(self.records[id])
    def run_script_by_path_async(self,path,args):
        self.launches.append((path,copy.deepcopy(args)))
        return self.newid
def fixture(action="run"):
    o,a=original();key=w.fingerprint(dict(o,target="test"));oldop="uif-"+key[:26]+"-test"
    old_run=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+key))
    old_status=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:status:"+key+":0"))
    oldhost="pc1-offmenu-"+oldop
    host=dict(unit="uif-foo-"+hashlib.sha256(oldhost.encode()).hexdigest()+".service",job_id=oldhost,
              status="succeeded",exit_code=0,output_truncated=False,output=json.dumps(dict(status="unavailable_toolchain",
              identity=dict(repository=o["repository"],branch=o["public_branch"],commit=o["head"],tree=o["tree"]),
              clean_checkout=True,required_node="v24.22.3",required_npm="11.19.1")))
    records={}
    for mode,parent in (("run",old_run),("status",old_status)):
        mid=ident("old-"+mode+"-middle");inner=ident("old-"+mode+"-inner")
        middle_args=w.prepare(mode,o,oldop,a)
        mapped=dict(version="project-checks/1",project="offmenu",transport=w.INNER,operation_id=oldop,
                    host_job_id=oldhost,windmill_job_id=inner)
        middle=job(mid,w.SCRIPT,parent,middle_args,mapped,OLD)
        observed=[middle]
        if mode=="status":
            nested=job(inner,w.INNER,mid,dict(action="status",job_id=oldhost),host,OLD)
            records[inner]=nested;observed.append(nested)
        outer_args=dict(action=mode,original=o,operation_id=oldop,authority=a)
        result=dict(version="offmenu-native-validation/1",operation_id=oldop,project_checks_job_id=mid,
                    action=mode,observed=observed)
        records[mid]=middle;records[parent]=job(parent,w.WRAPPER,None,outer_args,result,OLD)
    core=dict(version=1,logical_operation_key=key,prior_host_sha256=w.fingerprint(host),
              prior_run_wrapper_job_id=old_run,prior_status_wrapper_job_id=old_status,
              helper_sha256=w.REPAIRED_HELPER_SHA,project_checks_hash=NEW)
    attempt=w.fingerprint(core);continuation=dict(core,attempt_key=attempt)
    newop="uif-"+attempt[:26]+"-test"
    parent=str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+attempt)) if action=="run" else str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:status:"+attempt+":0"))
    newmid=ident("new-"+action+"-middle");newinner=ident("new-"+action+"-inner")
    hashes={w.SCRIPT:NEW,w.INNER:OLD[w.INNER]}
    newargs=dict(action=action,project="offmenu",operation_id=newop)
    if action=="run":newargs.update(source_branch=o["public_branch"],expected_commit=o["head"],target="test",install_locked=True)
    mapped=dict(version="project-checks/1",project="offmenu",transport=w.INNER,operation_id=newop,
                    host_job_id="pc1-offmenu-"+newop,windmill_job_id=newinner)
    records[newmid]=job(newmid,w.SCRIPT,parent,newargs,mapped,hashes)
    if action=="status":
        records[newinner]=job(newinner,w.INNER,newmid,dict(action="status",job_id="pc1-offmenu-"+newop),
                             dict(job_id="pc1-offmenu-"+newop,status="running"),hashes)
    fake=Fake(records,newmid)
    return o,a,continuation,newop,parent,fake,hashes

def execute(f,action="run"):
    o,a,c,op,parent,fake,hashes=f
    with patch.object(w,"CHILD_HASHES",hashes),patch.dict(os.environ,{"WM_WORKSPACE":"foo","WM_USERNAME":"admin","WM_JOB_ID":parent}),patch.dict(sys.modules,{"wmill":fake}):
        return w.main(action,o,op,a,c)

class WrapperTest(unittest.TestCase):
    def test_actual_wire_new_run_and_status(self):
        for action in ("run","status"):
            f=fixture(action);x=execute(f,action);op=f[3];fake=f[5]
            self.assertEqual(x["operation_id"],op);self.assertEqual(x["action"],action)
            self.assertEqual(len(fake.launches),1);self.assertEqual(fake.launches[0][0],w.SCRIPT)
            self.assertEqual(fake.launches[0][1]["operation_id"],op)
            self.assertEqual(len(x["observed"]),1 if action=="run" else 2)
            self.assertIn(f[2]["prior_run_wrapper_job_id"],fake.reads)
            self.assertIn(f[2]["prior_status_wrapper_job_id"],fake.reads)
    def test_dormant_legacy_hash_fails_before_effect(self):
        f=fixture();f[6][w.SCRIPT]=OLD[w.SCRIPT]
        with self.assertRaises(ValueError):execute(f)
        self.assertEqual(f[5].launches,[])
    def test_no_unknown_or_queued_status_replay(self):
        for mode in ("missing","pending","wrong-parent","wrong-hash","wrong-identity"):
            f=fixture();c=f[2];fake=f[5];row=fake.records[c["prior_status_wrapper_job_id"]]
            if mode=="missing":del fake.records[c["prior_status_wrapper_job_id"]]
            elif mode=="pending":row["type"]="QueuedJob"
            elif mode=="wrong-parent":row["parent_job"]=ident("foreign")
            elif mode=="wrong-hash":row["script_hash"]="wrong"
            else:row["args"]["original"]["head"]="0"*40
            with self.assertRaises((ValueError,RuntimeError)):execute(f)
            self.assertEqual(fake.launches,[])
    def test_refuse_non_exact_toolchain_body_even_exit0(self):
        for key,val in (("status","setup_failed"),("required_node","v24.24.0"),("required_npm","11.21.3"),("clean_checkout",False),("identity",{"repository":"foreign"})):
            f=fixture();c=f[2];fake=f[5];outer=fake.records[c["prior_status_wrapper_job_id"]]
            inner=outer["result"]["observed"][1];h=inner["result"];body=json.loads(h["output"]);body[key]=val
            h["output"]=json.dumps(body);fake.records[inner["id"]]["result"]["output"]=h["output"]
            c["prior_host_sha256"]=w.fingerprint(h);core={k:v for k,v in c.items() if k!="attempt_key"};c["attempt_key"]=w.fingerprint(core)
            ff=(f[0],f[1],c,"uif-"+c["attempt_key"][:26]+"-test",str(uuid5(NAMESPACE_URL,"uif:offmenu-validation:run:"+c["attempt_key"])),fake,f[6])
            with self.assertRaises(ValueError):execute(ff)
            self.assertEqual(fake.launches,[])
    def test_hash_parent_and_old_child_tamper(self):
        for kind in ("host-digest","old-run-id","old-child-hash","embedded-observation","current-hash"):
            f=fixture();c=f[2];fake=f[5];outer=fake.records[c["prior_status_wrapper_job_id"]]
            if kind=="host-digest":c["prior_host_sha256"]="0"*64
            elif kind=="old-run-id":c["prior_run_wrapper_job_id"]=ident("other")
            elif kind=="old-child-hash":fake.records[outer["result"]["observed"][0]["id"]]["script_hash"]=NEW
            elif kind=="embedded-observation":outer["result"]["observed"][0]["args"]["operation_id"]="wrong"
            else:c["project_checks_hash"]="0000000000000000"
            with self.assertRaises(ValueError):execute(f)
            self.assertEqual(fake.launches,[])
    def test_legacy_prepare_original_unchanged(self):
        o,a=original();key=w.fingerprint(dict(o,target="test"));op="uif-"+key[:26]+"-test"
        self.assertEqual(w.prepare("run",o,op,a),dict(action="run",project="offmenu",operation_id=op,source_branch=o["public_branch"],expected_commit=HEAD,target="test",install_locked=True))
        self.assertEqual(w.prepare("status",o,op,a),dict(action="status",project="offmenu",operation_id=op))

if __name__=="__main__":unittest.main()
