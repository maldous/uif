"""Source-only terminal report predecessor and first real distinct revision."""
import base64,copy,json,os,runpy,unittest,subprocess
from pathlib import Path
from unittest.mock import patch
from report_author_terminal import PHASE,archive_name,terminal_archive_proof,sha,_compact
from test_report_owner import ReportOwner,UID,KEY,BRANCH

class TerminalReport(unittest.TestCase):
    def setUp(self):
        x=ReportOwner();x.setUp();self.addCleanup(x.doCleanups);self.x=x
        root=Path(x.temp.name)
        wrapper=subprocess.check_output(["git","--no-replace-objects","-C",str(Path(__file__).resolve().parents[3]),"show",
              "4d3dc286fc87a1d92e19b889ce919fcbaf89b6d9:tools/delivery/local/opencode"],timeout=5)
        self.assertEqual(sha(wrapper),"fb0a4fe815aa1b57ab9991a6e87184bd411c906eeb29c3abfd834ed4f6aa9d53")
        l=root/'reviewed-launcher';(l/'create-only').mkdir(parents=True)
        old_route=copy.deepcopy(x.run['repositoryRoute']);r=old_route['route'];r.update(trusted_launcher=str(l/'opencode'),trusted_inputs=[])
        entry=dict(team=r["team_id"],project=r["project_id"],repository=r["clone_url"],base=r["base_branch"],root=r["root"],
                   staging=r["staging_url"],source_owner_id=r["source_owner_id"],source_registry_root=str(x.reg),
                   source_paths=r.get("source_paths",[]),source_roots=r.get("source_roots",[]),editable_roots=[],issue_scopes={})
        if r.get("source_evidence_only") is True:entry["source_evidence_only"]=True
        policy=dict(asset_root=str(root),routes={r["key"]:entry})
        for n,raw in (('opencode',wrapper),('local-provider.json',b'{}'),('native-launcher-routes.json',json.dumps(policy).encode()),('entry',b'entry'),('create-only/server.js',b'plugin')):(l/n).write_bytes(raw)
        config,_=x.m['evidence_transport_config'](l/'opencode');self.launcher=sha(wrapper)
        old=dict(x.run,Status='failed',StartedAt='2026-12-23T00:59:55Z',nativeExitSessionID=x.run['agentSessionID'],repositoryRoute=old_route);old.pop('evidencePending')
        self.old=old;self.old_route=old_route;uid_hash=sha(UID.encode());oldid=old['runID'];newid='run-c3'
        oldfile=x.reg/('model-turn-'+uid_hash+'-'+sha(oldid.encode())+'.json');oldfile.unlink()
        journal=dict(issue_id=UID,run_id=oldid,role_original_run=oldid,role='read',stage='evidence',role_profile=old['profileName'],phase='reserved',turn=1,session='',launcher_sha256=self.launcher,config_sha256=config,prompt_sha256='d'*64)
        self.journal_path=x.reg/('model-turn-'+uid_hash+'-'+sha((oldid+'\0'+'1').encode())+'.json');x.write(self.journal_path,journal);jraw=self.journal_path.read_bytes()
        packet=dict(version=1,phase=PHASE,issue_id=UID,identifier=KEY,route_key=r['key'],repository=r['clone_url'],branch=BRANCH,original_run_id=oldid,
                    description_sha256=old_route['source_authority']['description_sha256'],base=x.record['base'],tree=x.record['tree'],journal_sha256=sha(jraw),launcher_sha256=self.launcher,config_sha256=config,
                    session_sha256=sha(old['agentSessionID'].encode()),session_store_key='f'*64,session_busy_ms=1797987596000,session_idle_ms=1797987599000,idle_outcome='failed',error_type='provider.rate-limit',http_status=429,
                    assistant_error_sha256='e'*64,idle_error_sha256='e'*64,user_message_count=1,assistant_message_count=2,idle_message_count=1,session_part_count=0,job_count=0,
                    tools=[dict(name='read',status='completed',count=1)],clean_source=True,report_absent=True,source_stage_absent=True,local_staged_ref_absent=True,protected_report_acceptance_absent=True,receiver_intent_count=0)
        # Construct exact synthetic UTC times, no fake native production archive.
        import datetime as dt
        packet['session_busy_ms']=int(dt.datetime.fromisoformat('2026-12-23T00:59:56+00:00').timestamp()*1000);packet['session_idle_ms']=int(dt.datetime.fromisoformat('2026-12-23T00:59:59+00:00').timestamp()*1000)
        hraw=_compact(old);praw=_compact(packet);self.packet=packet
        receipt=dict(version=1,phase=PHASE,issue_id=UID,identifier=KEY,original_run_id=oldid,base=packet['base'],tree=packet['tree'],history_sha256=sha(hraw),journal_sha256=sha(jraw),packet_sha256=sha(praw))
        b64=lambda v:base64.b64encode(v).decode();archive=_compact(dict(receipt=receipt,history=b64(hraw),journal=b64(jraw),packet=b64(praw)))
        self.archive=x.reg/archive_name(UID,oldid);self.archive.write_bytes(archive);self.archive.chmod(0o600)
        _,marker,_,_=terminal_archive_proof(old_route,old,archive,jraw)
        alias='evidence-author-terminal:'+oldid;claim=dict(marker,stage=alias,run_id=newid,session='new-author-session',role_profile='shared')
        old_report=x.record.copy();x.evidence.unlink();record=dict(old_report,run_id=newid)
        rev=x.reg/('evidence-revision-'+uid_hash+'-'+newid+'.json');rev.write_bytes(json.dumps(record,separators=(',',':')).encode());rev.chmod(0o600)
        reviewer=x.reviewer.copy();review_stage='review:cix-reviewer:evidence:'+newid
        prior=json.loads(x.routepath.read_bytes())['native_stages']['review:cix-reviewer'];review_claim=dict(prior,stage=review_stage,reviewed_evidence_input_sha=sha(rev.read_bytes()))
        pinned=dict(old_route,native_stages={alias:claim,review_stage:review_claim});self.pinned=pinned;x.write(x.routepath,pinned)
        new=dict(x.run,runID=newid,nativeOriginalRunID=newid,nativeClaimStage=alias,agentSessionID=claim['session'],nativeExitSessionID=claim['session'],
                 repositoryRoute=dict(old_route,native_stages={alias:claim}),StartedAt='2026-12-23T01:00:01Z',FinishedAt='2026-12-23T01:00:02Z',evidencePending={k:v for k,v in record.items() if k!='contents'})
        reviewer.update(repositoryRoute=pinned,nativeClaimStage=review_stage,StartedAt='2026-12-23T01:00:03Z',reviewedEvidenceInputSHA=sha(rev.read_bytes()))
        self.successor=new;self.reviewer=reviewer;self.record=record;self.claim=claim;self.review_claim=review_claim
        x.write(x.history,[old,new,reviewer]);x.run=new
        reviewer_path=x.reg/('model-turn-'+uid_hash+'-'+sha(reviewer['runID'].encode())+'.json');model=json.loads(reviewer_path.read_bytes());x.write(reviewer_path,dict(model,stage=review_stage,launcher_sha256=self.launcher,config_sha256=config));x.write(x.reg/('model-turn-'+uid_hash+'-'+sha(newid.encode())+'.json'),dict(model,run_id=newid,role_original_run=newid,role='read',stage=alias,role_profile='shared',launcher_sha256=self.launcher,config_sha256=config))
    def test_first_real_revision_and_independent_settlement(self):
        x=self.x;p=x.m['verify_report_original'](x.item,x.run);self.assertEqual(p['run_id'],self.successor['runID']);self.assertEqual(p['review_run'],self.reviewer['runID'])
        self.assertEqual(self.old['Status'],'failed');self.assertEqual(json.loads(self.journal_path.read_bytes())['phase'],'reserved')
        x.settle();self.assertEqual(x.effects,['comment','state']);x.item['State']='Done';x.settle();self.assertEqual(x.effects,['comment','state'])
    def test_prior_wire_and_report_tamper_hold(self):
        x=self.x
        for path in (self.archive,self.journal_path):
            raw=path.read_bytes();path.write_bytes(raw+b' ')
            with self.subTest(path=path.name),self.assertRaises((ValueError,SystemExit)):x.m['verify_report_original'](x.item,x.run)
            path.write_bytes(raw)
        original=x.reg/('evidence-'+sha(UID.encode())+'.json');original.write_bytes(b'{}');original.chmod(0o600)
        with self.assertRaises((ValueError,SystemExit)):x.m['verify_report_original'](x.item,x.run)
    def test_old_contradictory_terminal_receipt_refused_only(self):
        x=self.x
        old=self.journal_path.with_name(self.journal_path.name.replace('model-turn-','model-terminal-',1))
        old.write_bytes(b'{}');old.chmod(0o600)
        with self.assertRaises((ValueError,SystemExit)):x.m['verify_report_original'](x.item,x.run)
        old.unlink()
        new=x.reg/('model-terminal-'+sha(UID.encode())+'-'+sha((self.successor['runID']+'\0'+'1').encode())+'.json')
        new.write_bytes(b'{}');new.chmod(0o600)
        self.assertEqual(x.m['verify_report_original'](x.item,x.run)['run_id'],self.successor['runID'])

    def test_wrapper_exact_readonly_distinct_author_and_new_review(self):
        wrapper=runpy.run_path(str(Path(__file__).parent.parent/'local/opencode'));verify=wrapper['verify_model_role'];route=dict(source_authority=self.pinned['source_authority'],source_registry_root=str(self.x.reg),editable_files=[],editable_roots=[])
        with patch.dict(os.environ,ITERVOX_ROUTE_KEY='cix-public-general',ITERVOX_ROUTE_RUN_ID=self.successor['runID']):
            verify(route,'read',self.claim['stage'],self.claim['run_id'],self.pinned)
            with self.assertRaises(SystemExit):verify(route,'edit',self.claim['stage'],self.claim['run_id'],self.pinned)
        with patch.dict(os.environ,ITERVOX_ROUTE_KEY='cix-public-general',ITERVOX_ROUTE_RUN_ID=self.reviewer['runID']):
            verify(route,'review',self.review_claim['stage'],self.review_claim['run_id'],self.pinned)
            raw=self.archive.read_bytes();self.archive.write_bytes(raw+b' ')
            with self.assertRaises(SystemExit):verify(route,'review',self.review_claim['stage'],self.review_claim['run_id'],self.pinned)
            self.archive.write_bytes(raw)

if __name__=='__main__':unittest.main()
