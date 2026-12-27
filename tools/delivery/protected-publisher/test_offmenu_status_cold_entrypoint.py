"""Real isolated owner entrypoint imports after the temporary path is removed.

The parent stages only disposable fixture sources/receipts. The -I child
preloads neither status module, and executes the real begin_offmenu_original
and historical prelude with exact synthetic owner observations and fake
transport/owner APIs. No production token, command, network or effect.
"""
import copy,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
import test_offmenu_status_owner as status_fixture

CHILD=r'''
import contextlib,importlib.util,json,pathlib,runpy,sys
root=pathlib.Path(sys.argv[1]);fixture=json.loads((root/"fixture.json").read_bytes())
runtime=root/"publish-next";state=root/"service/state/.itervox"
f=runpy.run_path(str(runtime/"finish-document"));g=f["begin_offmenu_original"].__globals__
staged=fixture["stage"];pinned=fixture["pinned"];item=fixture["item"];run=fixture["run"]
# Never put runtime permanently on the isolated system path. Patch only
# established transport and owner API seams while temporarily selecting it.
sys.path.insert(0,str(runtime))
try:
 import offmenu_windmill_transport
 import offmenu_owner
finally:sys.path.pop(0)
assert "offmenu_owner_flow" not in sys.modules and "offmenu_status_owner" not in sys.modules
assert importlib.util.find_spec("offmenu_status_owner") is None and str(runtime) not in sys.path
calls=[]
class Validator:
 def get_reconciliation_parent(self,request,reservation,*,action):
  return fixture["old"] if action=="run" else fixture["new"]
 def run_script(self,path,args,*,job_id):
  assert path=="u/admin/offmenu_native_validation" and args["action"]=="status"
  calls.append((args["action"],job_id));return job_id
offmenu_windmill_transport.Transport.from_owner_file=classmethod(lambda cls,**kw: Validator())
offmenu_owner.check_scope=lambda api: 1
# Exact already observed stage and fresh owner/issue are fixture inputs;
# the real production entrypoint still projects, rechecks and calls prelude.
g["offmenu_owner_stage"]=lambda *a,**kw:(staged,pinned)
g["offmenu_fresh_authority"]=lambda *a,**kw:(pinned["source_authority"],dict(id=item["ID"],project_id=pinned["route"]["project_id"],state="In Review"))
g["offmenu_prehost_continuation"]=lambda *a,**kw:None
g["operator"]=lambda *a,**kw:dict(dispatchPaused=None,paused=[],running=[],retrying=[])
class Receiver:
 @contextlib.contextmanager
 def egress(self,*,authorize=None):
  if authorize:authorize()
  yield
owner=pathlib.Path(fixture["enrollment"]["validation_root"])
statusfile=owner/("offmenu-validation-"+fixture["key"]+".status-reconciliation-status.json")
def begin():return f["begin_offmenu_original"](item,run,receiver=Receiver(),enrollment=fixture["enrollment"])
if fixture.get("expected_failure"):
 try:begin()
 except ModuleNotFoundError as e:
  assert e.name=="offmenu_status_owner" and not statusfile.exists() and not calls
  print("Unmodified actual cold entrypoint reproduced ModuleNotFoundError offmenu_status_owner; no mock status")
 else:raise AssertionError("expected cold production import failure")
else:
 first=begin()
 assert first["status"]=="historical-validation-status-pending" and str(runtime) not in sys.path
 assert pathlib.Path(sys.modules["offmenu_status_owner"].__file__).parent==runtime
 assert pathlib.Path(sys.modules["offmenu_status_reconciliation"].__file__).parent==runtime
 second=begin()
 assert second["status"]=="historical-no-test-refusal-reconciled"
 assert calls==[("status",fixture["status_uuid"])] and statusfile.exists()
 assert not (owner/("offmenu-validation-"+fixture["key"]+".toolchain-successor.json")).exists()
 print("Real cold begin_offmenu_original after sys.path removal reaches historical prelude; one mock STATUS, zero RUN/PR")
'''


def copy_runtime(source,dest):
    dest.mkdir(mode=0o700)
    for p in source.iterdir():
        if p.is_file() and (p.name in ("finish-document","publish-document","verify-test","native-routes.json","scoped-project-routes.json")
                or p.suffix==".mjs" or (p.suffix==".py" and not p.name.startswith("test_"))):
            shutil.copy2(p,dest/p.name)


class ColdEntrypoint(unittest.TestCase):
    def test_real_isolated_entrypoint_historical_status(self):
        fixture=status_fixture.OwnerStatus("test_owner_status_then_future_exact_new_attempt")
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        from offmenu_owner_flow import _reserve
        _reserve(fixture.owner_file,fixture.owner_record)
        r=Path(self.enterContext(tempfile.TemporaryDirectory()))
        r.chmod(0o700);runtime=r/"publish-next";copy_runtime(Path(__file__).resolve().parent,runtime)
        state=r/"service/state/.itervox";state.mkdir(parents=True)
        (r/"service/logs").mkdir()
        receipts=runtime/"pr-receipts/public/offmenu";receipts.mkdir(parents=True,mode=0o700);receipts.parent.chmod(0o700)
        owner=state/"offmenu-owner-validation";owner.mkdir(mode=0o700)
        for file in (fixture.root/f"offmenu-validation-{fixture.key}.json",
                     fixture.root/f"offmenu-validation-{fixture.key}-status-0.json"):
            shutil.copy2(file,owner/file.name)
        # OwnerStatus fixture includes original and status reservations but
        # prepared PR is purpose-built here for real entrypoint ordering.
        i=fixture.request["identity"];pr=dict(pr=358,base=i["base"],head=i["head"],tree=i["tree"],
                 paths=i["paths"],public_branch=i["public_branch"],branch=i["public_branch"],issue=fixture.stage["identifier"],
                 awaiting_offmenu_validation=True)
        prepared=owner/f"offmenu-prepared-{fixture.key}.json"
        # The inherited owner fixture creates no prepared record.
        if not prepared.exists():_reserve(prepared,dict(operation_key=fixture.key,original=i,authority=fixture.request["authority"],pr=pr))
        shutil.copy2(fixture.owner_file,owner/fixture.owner_file.name)
        binding=[i["run_id"],i["head"],i["branch"]]
        _reserve(receipts/"358.json",dict(binding=binding,node="fixture",owner=1,base=i["base"],head=i["head"],tree=i["tree"]))
        _reserve(receipts/f'create-{i["head"]}.json',dict(binding=binding,owner=1,base=i["base"],tree=i["tree"],repository="maldous/offmenu",title="fixture",body="fixture"))
        raw=dict(fixture.stage);raw.pop("owner_source_projection");raw["repository"]="https://github.com/maldous/offmenu.git"
        auth=fixture.request["authority"]["source_authority"]
        pin=dict(issue_id=i["issue_id"],identifier=fixture.stage["identifier"],branch_name=i["branch"],
                 route=dict(key="offmenu",team_id=auth["team_id"],project_id=auth["project_id"],source_owner_id=auth["owner_id"],
                            clone_url=auth["repository"],base_branch="develop",reviewer_profile="offmenu-reviewer",
                            source_roots=["apps/web/src","tests/web"],owner_validation_root=str(owner),staging_url=raw["stage"]),
                 source_authority=auth,native_launch=dict(run_id=i["run_id"]))
        item=dict(ID=i["issue_id"],Identifier=raw["identifier"],State="In Review",Title="fixture")
        run=dict(Identifier=item["Identifier"],Kind="",runID=i["run_id"],Title="fixture",Status="succeeded")
        (state/"tracker_store.json").write_text(json.dumps(dict(Issues={item["ID"]:item})))
        (r/"service/logs/history.json").write_text(json.dumps([run]))
        enrollment=dict(validation_root=str(owner),script_hashes=fixture.observation_generation["script_hashes"],
                        policy_sha256="a"*64,capacity_policy_sha256="b"*64,implementation_actors=["fixture"],
                        unit_identity={},toolchain_generation=fixture.observation_generation)
        doc=dict(stage=raw,pinned=pin,item=item,run=run,enrollment=enrollment,key=fixture.key,
                 status_uuid=fixture.reservation["job_id"],old=fixture.old[:2],new=fixture.new)
        (r/"fixture.json").write_text(json.dumps(doc))
        env={"PATH":"/usr/bin:/bin","HOME":str(r),"LANG":"C.UTF-8","PYTHONDONTWRITEBYTECODE":"1"}
        out=subprocess.run([sys.executable,"-I","-c",CHILD,str(r)],env=env,capture_output=True,text=True)
        self.assertEqual(out.returncode,0,out.stderr)
        self.assertIn("one mock STATUS, zero RUN/PR",out.stdout)

if __name__=="__main__":unittest.main()
