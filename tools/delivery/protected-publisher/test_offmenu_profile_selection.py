import copy,json,os,tempfile,unittest,subprocess,hashlib
from pathlib import Path
from offmenu_validation import _record,sha
from offmenu_validation_profiles import OWNER,TEAM,PROJECT,URL,QUALIFICATION_MANIFEST_SHA256,fingerprint
from offmenu_profile_owner import terminal_profile_readback,profile_validation_receipt,profile_review_input,status_uuid
from offmenu_profile_selection import (CONFIG_VERSION,ARTIFACT_LOCK_SHA,raw_json,raw_sha,selection_name,load_profile_config,build_profile_reservation,reserve_profile_selection,retained_profile_material,profile_review_receipt,profile_git_readback)
import test_offmenu_profile_owner as fixture

class ProfileSelection(unittest.TestCase):
    def make(self,profile='python-affected'):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name)
        stage,request,trusted=fixture.fixtures(profile);a=stage['source_authority'];stage=dict(stage,repository=URL,stage='/fixture/offmenu/outgoing.git')
        launch=dict(run_id=stage['run_id'],session='author-session',profile='public-gateway',backend='opencode')
        pinned=dict(issue_id=stage['issue_id'],identifier=stage['identifier'],branch_name=stage['branch'],source_authority=a,native_launch=launch,route=dict(key='offmenu',team_id=TEAM,project_id=PROJECT,clone_url=URL,base_branch='develop',reviewer_profile='offmenu-reviewer',source_owner_id=OWNER,owner_validation_root=str(root),staging_url=stage['stage'],source_paths=a['paths']))
        reviewbytes=raw_json(dict(source='synthetic independently reviewed owner source'))
        unit=root/'review.json';unit.write_bytes(reviewbytes);unit.chmod(0o600)
        scripts={k:str(i)*16 for i,k in enumerate(('u/admin/offmenu_native_validation','u/admin/offmenu_nonweb_project_checks','u/admin/foo_root_jobs'),1)}
        cfg=dict(version=CONFIG_VERSION,owner_id=OWNER,team_id=TEAM,project_id=PROJECT,repository=URL,policy_sha256='6'*64,capacity_policy_sha256='7'*64,qualification_manifest_sha256=QUALIFICATION_MANIFEST_SHA256,artifact_lock_sha256=ARTIFACT_LOCK_SHA,artifact_intake_receipt_sha256='1'*64,host_profile_source_sha256='2'*64,runtime_source_sha256='3'*64,helper_source_sha256='4'*64,wrapper_source_sha256='5'*64,script_hashes=scripts,unit_source_review_sha256=raw_sha(reviewbytes),profiles={profile:dict(environment_sha256=trusted['qualified_environment_sha256'],qualification_receipt_sha256='8'*64)})
        pin=raw_sha(raw_json(cfg));pinned['route']['owner_profile_config_sha256']=pin;enrollment=dict(validation_root=str(root),owner_profile_config_sha256=pin,policy_sha256=cfg['policy_sha256'],capacity_policy_sha256=cfg['capacity_policy_sha256'],script_hashes=scripts,unit_source_review=dict(path=str(unit),sha256=raw_sha(reviewbytes)))
        _record(root/('offmenu-profile-config-'+pin+'.json'),cfg)
        kwargs={k:trusted[k] for k in ('trusted_head','trusted_tree','tracked_test_blobs')};return root,stage,pinned,enrollment,a,request,kwargs,cfg
    def complete(self,profile='python-affected'):
        root,s,p,en,a,expected,kw,cfg=self.make(profile)
        created,index,req=reserve_profile_selection(s,p,a,en,owner_selected_profile=profile,**kw);self.assertTrue(created);self.assertEqual(req,expected)
        index_path=root/selection_name(s['issue_id'],s['run_id'],s['head']);self.assertEqual(index_path.read_bytes(),raw_json(index));key=req['operation_key'];req_path=root/('offmenu-validation-'+key+'.json');self.assertFalse(req_path.exists())
        self.assertFalse(reserve_profile_selection(s,p,a,en,owner_selected_profile=profile,**kw)[0]);self.assertFalse(req_path.exists())
        outer,middle,inner,readback=fixture.observations(req,'status',status_uuid(key,0));terminal=terminal_profile_readback(req,outer,middle,inner);receipt=profile_validation_receipt(req,terminal,readback,policy_sha256=cfg['policy_sha256'],capacity_policy_sha256=cfg['capacity_policy_sha256'],implementation_actors=['native:model'])
        _record(req_path,req);_record(root/('offmenu-validation-'+key+'.receipt.json'),receipt)
        return root,s,p,en,a,req,kw,cfg,receipt,readback['outputs']
    def test_exact_profiles_index_before_request_and_review_input(self):
        for profile in ('python-affected','edge-affected','edge-built-affected'):
            with self.subTest(profile=profile):
                root,s,p,en,a,req,kw,cfg,v,outputs=self.complete(profile);m=retained_profile_material(s,p,a,en,**kw,outputs=outputs);self.assertEqual(m['visible'],profile_review_input(req,v));self.assertNotIn('cleanup_readback',m['visible'])
                # Distinct exact native reviewer claim and actual verdict
                # fixture; no reuse of old v1 or prevalidation approval.
                claim=dict(stage='review:offmenu-reviewer',role_profile='offmenu-reviewer',run_id='run-'+'2'*16,session='reviewer-session',profile='public-gateway',backend='opencode',requested_model='pool/uif-tools',reviewed_validation_sha=m['visible']['validation_receipt_sha256'],reviewed_validation_input_sha=fingerprint(m['visible']))
                p['native_stages']={claim['stage']:claim};author=dict(Identifier=s['identifier'],runID=s['run_id'],Status='succeeded',publicationPending=s,agentSessionID=p['native_launch']['session'],nativeProviderProfile=p['native_launch']['profile'],repositoryRoute=copy.deepcopy(p));verdict=json.dumps(dict(verdict='approve',reasons=['exact independent synthetic review'],comments=[])).encode();review=dict(Identifier=s['identifier'],Kind='reviewer',Status='succeeded',reviewVerdict='approve',runID=claim['run_id'],nativeOriginalRunID=claim['run_id'],nativeProviderProfile=claim['profile'],profileName=claim['role_profile'],nativeClaimStage=claim['stage'],agentSessionID=claim['session'],branchName=s['branch'],reviewedHead=s['head'],reviewedTree=s['tree'],reviewedValidationSHA=claim['reviewed_validation_sha'],reviewedValidationInputSHA=claim['reviewed_validation_input_sha'],reviewedVerdictSHA=sha(verdict),repositoryRoute=copy.deepcopy(p))
                actors=['native:'+s['run_id']+':author-session'];result=profile_review_receipt(s,p,a,en,[author,review],verdict,implementation_actors=actors,**kw,outputs=outputs);self.assertEqual(result['verdict'],'accept');self.assertEqual(result['validation_input_sha256'],fingerprint(m['visible']))
                for field in ('reviewedValidationSHA','reviewedValidationInputSHA','reviewedHead','agentSessionID'):
                    bad=dict(review,**{field:'author-session' if field=='agentSessionID' else '0'*64})
                    with self.assertRaises(ValueError):profile_review_receipt(s,p,a,en,[author,bad],verdict,implementation_actors=actors,**kw,outputs=outputs)
    def test_real_local_staged_selected_blob(self):
        root,s,p,en,a,req,kw,cfg=self.make();work=root/'work';bare=root/'outgoing.git';work.mkdir(mode=0o700)
        env=dict(PATH='/usr/bin:/bin',HOME=str(root),GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_NOSYSTEM='1',GIT_ALLOW_PROTOCOL='file',GIT_AUTHOR_NAME='Fixture',GIT_AUTHOR_EMAIL='fixture@example.invalid',GIT_COMMITTER_NAME='Fixture',GIT_COMMITTER_EMAIL='fixture@example.invalid')
        def git(*args,cwd=work):return subprocess.check_output(['/usr/bin/git',*args],cwd=cwd,env=env,stderr=subprocess.DEVNULL).decode().strip()
        git('init','-b','develop');rel=s['paths'][0];file=work/rel;file.parent.mkdir(parents=True);file.write_bytes(b'# before\n');git('add','.');git('commit','-m','base');base=git('rev-parse','HEAD');git('switch','-c',s['branch']);changed=b'# after\n';file.write_bytes(changed);git('add',rel);git('commit','-m','change');head=git('rev-parse','HEAD');tree=git('rev-parse','HEAD^{tree}');git('init','--bare',str(bare),cwd=root);bare.chmod(0o700);git('push',str(bare),'HEAD:refs/heads/'+s['branch'])
        s.update(stage=str(bare),base=base,head=head,tree=tree);p['route']['staging_url']=str(bare)
        rb=profile_git_readback(s,p,a,en,owner_selected_profile='python-affected');self.assertEqual(rb['outputs'],{rel:raw_sha(changed)});self.assertEqual(rb['tracked_test_blobs'],{rel:hashlib.sha1(b'blob '+str(len(changed)).encode()+b'\0'+changed).hexdigest()})
        with self.assertRaises(ValueError):profile_git_readback(dict(s,tree='0'*40),p,a,en,owner_selected_profile='python-affected')
    def test_current_web_enrollment_and_wrong_selection_refused(self):
        root,s,p,en,a,req,kw,cfg=self.make();old=dict(en);old.pop('owner_profile_config_sha256')
        with self.assertRaises(ValueError):load_profile_config(p,old)
        for field in ('owner_profile_config_sha256','policy_sha256','script_hashes','unit_source_review'):
            bad=dict(en,**{field:{}}) if field in ('script_hashes','unit_source_review') else dict(en,**{field:'0'*64})
            with self.assertRaises(ValueError):load_profile_config(p,bad)
        with self.assertRaises(ValueError):build_profile_reservation(s,p,a,en,owner_selected_profile='edge-affected',**kw)
        bad=copy.deepcopy(p);bad['source_authority']['paths']=['src/offmenu/no_test.py'];bad['route']['source_paths']=bad['source_authority']['paths'];changed=dict(s,paths=['src/offmenu/no_test.py'])
        with self.assertRaises(ValueError):build_profile_reservation(changed,bad,bad['source_authority'],en,owner_selected_profile='python-affected',**dict(kw,tracked_test_blobs={}))
    def test_retained_bytes_and_root_private_no_fallback(self):
        root,s,p,en,a,req,kw,cfg,v,outputs=self.complete();paths=[root/selection_name(s['issue_id'],s['run_id'],s['head']),root/('offmenu-validation-'+req['operation_key']+'.json'),root/('offmenu-validation-'+req['operation_key']+'.receipt.json'),root/('offmenu-profile-config-'+en['owner_profile_config_sha256']+'.json')]
        def check():return retained_profile_material(s,p,a,en,**kw,outputs=outputs)
        for path in paths:
            old=path.read_bytes();path.write_bytes(old+b'\n')
            with self.assertRaises(ValueError):check()
            path.write_bytes(old);path.chmod(0o644)
            with self.assertRaises(ValueError):check()
            path.chmod(0o600);alias=path.with_suffix('.alias');os.link(path,alias)
            with self.assertRaises(ValueError):check()
            alias.unlink();path.rename(alias);path.symlink_to(alias)
            with self.assertRaises(ValueError):check()
            path.unlink();alias.rename(path)
        self.assertEqual(check()['request'],req)
        with self.assertRaises(ValueError):retained_profile_material(s,p,a,en,**dict(kw,tracked_test_blobs={}),outputs=outputs)
        with self.assertRaises(ValueError):retained_profile_material(s,p,a,en,**kw,outputs={})
if __name__=='__main__':unittest.main()
