"""Dormant immutable owner config/selection compatibility; no route activation.

Requires independent reviewed actual owner enrollment and an already verified
native stage/current owner authority. Never derives a profile from model prose,
filename alone, the current default environment, or a receipt's own claims.
"""
import hashlib,json,os,re,stat,subprocess
from pathlib import Path
from offmenu_validation import _record
from offmenu_enrollment import referenced
from offmenu_validation_profiles import (OWNER,TEAM,PROJECT,REPO,URL,AUTHORITY,PROFILES,
    QUALIFICATION_MANIFEST_SHA256,known_environment,canonical_path,declared_path,normalized,
    PY_TEST,EDGE_TEST,exact_uuid,hexsha,fingerprint,need,project_profile_original,request_for_profile)
from offmenu_profile_owner import profile_review_input

CONFIG_VERSION='offmenu-owner-profile-config/v2'
INDEX_VERSION='offmenu-profile-selection-index/v2'
ARTIFACT_LOCK_SHA='44db740b570ea691624f0aef634988d3aee0d513ca2457bd9c42184944f60b0b'
CONFIG_FIELDS={'version','owner_id','team_id','project_id','repository','policy_sha256','capacity_policy_sha256','qualification_manifest_sha256','artifact_lock_sha256','artifact_intake_receipt_sha256','host_profile_source_sha256','runtime_source_sha256','helper_source_sha256','wrapper_source_sha256','script_hashes','unit_source_review_sha256','profiles'}
INDEX_FIELDS={'version','issue_id','source_run_id','head','tree','base','source_authority_sha256','owner_config_sha256','selection','operation_key','request_sha256'}
SCRIPT_PATHS={'u/admin/offmenu_native_validation','u/admin/offmenu_nonweb_project_checks','u/admin/foo_root_jobs'}
RECEIPT_FIELDS={'version','operation_key','status','head','base','tree','branch','repository','source_paths','outputs','policy_sha256','capacity_policy_sha256','route','child_tree_gone','reconcile_required','validator_revision','independent','executor_actor','evidence_id','windmill_job_id','environment_sha256','environment_observation_sha256','runtime_proof_sha256','dependencies_sha256','installed_dependency_sha256','profile_selection','checks','original_receipt_sha256','source_clone_after_clean','cleanup_readback','cleanup_identity_sha256','coverage_limit'}


def raw_json(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()+b'\n'
def raw_sha(raw):return hashlib.sha256(raw).hexdigest()
def selection_name(uid,run,head):
    need(exact_uuid(uid) and re.fullmatch(r'run-(?:[a-f0-9]{16}|[0-9]{19,20})',run or '') and hexsha(head,40),'exact profile index identity')
    return 'offmenu-profile-selection-'+raw_sha((uid+'\0'+run+'\0'+head).encode())+'.json'

def _root(path):
    root=Path(path);info=root.lstat()
    need(root.is_absolute() and root.resolve()==root and stat.S_ISDIR(info.st_mode) and info.st_uid==os.geteuid() and stat.S_IMODE(info.st_mode)==0o700,'exact private profile owner root')
    return root

def _read(root,name):
    need(Path(name).name==name,'direct owner profile path')
    p=_root(root)/name;need(p.resolve()==p,'private profile path alias')
    fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as f:
        st=os.fstat(f.fileno());need(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and st.st_nlink==1 and stat.S_IMODE(st.st_mode)==0o600 and 0<st.st_size<=1024*1024,'private profile material extent')
        raw=f.read(1024*1024+1);after=os.fstat(f.fileno());now=p.lstat()
        identity=lambda x:(x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns,x.st_nlink,x.st_mode)
        need(len(raw)==st.st_size and identity(st)==identity(after)==identity(now),'profile owner material changed')
    def unique(pairs):
        out={}
        for k,v in pairs:need(k not in out,'duplicate profile field');out[k]=v
        return out
    value=json.loads(raw,object_pairs_hook=unique)
    need(type(value) is dict and raw==raw_json(value),'canonical profile owner object')
    return value,raw


def load_profile_config(pinned,enrollment):
    """Owner-supplied reviewed enrollment, not a worker/caller digest.

    Current v1 enrollment intentionally fails this distinct new profile path.
    Future owner must independently verify root artifact/runtime/source and pin
    this exact raw file digest in the existing reviewed enrollment generation.
    """
    route=pinned['route'];pin=route.get('owner_profile_config_sha256');need(hexsha(pin,64) and type(enrollment) is dict and enrollment.get('owner_profile_config_sha256')==pin,'independent profile enrollment pin absent')
    need(route.get('key')=='offmenu' and route.get('source_owner_id')==OWNER and route.get('team_id')==TEAM and route.get('project_id')==PROJECT and route.get('clone_url')==URL and route.get('base_branch')=='develop' and route.get('reviewer_profile')=='offmenu-reviewer' and not route.get('source_evidence_only') and not route.get('issue_ids') and not route.get('existing_labels'),'exact retained profile route')
    root=_root(route['owner_validation_root']);need(enrollment.get('validation_root')==str(root),'owner profile validation root differs')
    cfg,raw=_read(root,'offmenu-profile-config-'+pin+'.json')
    need(raw_sha(raw)==pin and set(cfg)==CONFIG_FIELDS and cfg['version']==CONFIG_VERSION and cfg['owner_id']==OWNER and cfg['team_id']==TEAM and cfg['project_id']==PROJECT and cfg['repository']==URL and cfg['qualification_manifest_sha256']==QUALIFICATION_MANIFEST_SHA256 and cfg['artifact_lock_sha256']==ARTIFACT_LOCK_SHA,'immutable owner configuration differs')
    digests=set(CONFIG_FIELDS)-{'version','owner_id','team_id','project_id','repository','profiles','script_hashes'};need(all(hexsha(cfg[k],64) for k in digests),'profile source/intake evidence missing')
    need(cfg['policy_sha256']==enrollment.get('policy_sha256') and cfg['capacity_policy_sha256']==enrollment.get('capacity_policy_sha256') and cfg['script_hashes']==enrollment.get('script_hashes') and cfg['unit_source_review_sha256']==(enrollment.get('unit_source_review') or {}).get('sha256'),'profile existing reviewed owner enrollment differs')
    # Existing owner-reviewed source receipt is an actual retained file, not
    # a digest merely supplied by config or the worker. Root artifact bytes
    # themselves remain outside the publisher's unprivileged access.
    _,unit_raw=referenced(root,enrollment['unit_source_review'])
    need(raw_sha(unit_raw)==cfg['unit_source_review_sha256'],'actual owner unit source review absent')
    need(type(cfg['script_hashes']) is dict and set(cfg['script_hashes'])==SCRIPT_PATHS and all(isinstance(v,str) and bool(re.fullmatch(r'[a-f0-9]{16}',v)) for v in cfg['script_hashes'].values()),'exact v2 host script enrollment')
    profiles=cfg['profiles']; need(type(profiles) is dict and bool(profiles) and set(profiles)<=PROFILES,'exact owner profile set')
    for profile,v in profiles.items():need(type(v) is dict and set(v)=={'environment_sha256','qualification_receipt_sha256'} and known_environment(profile,v['environment_sha256']) and hexsha(v['qualification_receipt_sha256'],64),'exact owner environment qualification')
    return root,cfg,pin


def profile_stage_projection(staged,pinned,fresh):
    """Existing protected offmenu_owner_stage/fresh_authority outputs only."""
    route=pinned['route'];a=pinned['source_authority'];launch=pinned.get('native_launch') or {}
    need(fresh==a and type(a) is dict and set(a)==AUTHORITY and launch.get('run_id')==staged.get('run_id') and bool(launch.get('session')),'exact original profile author/source')
    need(staged.get('issue_id')==pinned['issue_id'] and staged.get('identifier')==pinned['identifier'] and staged.get('branch')==pinned['branch_name'] and staged.get('route_key')=='offmenu' and staged.get('repository')==URL and staged.get('stage')==route.get('staging_url'),'exact native profile stage')
    bounds=route.get('source_paths',[]);roots=route.get('source_roots',[]);need(type(bounds) is list and type(roots) is list and all(isinstance(p,str) for p in bounds+roots) and normalized(a['paths']) and all(p in bounds or any(p.startswith(r+'/') for r in roots) for p in a['paths']),'no owner profile scope expansion')
    stage=dict(staged,repository=REPO,public_branch='feature/'+pinned['identifier'].lower()+'-'+staged['head'][:12],source_authority=a)
    projection=project_profile_original(stage,fresh)
    return stage,projection


def profile_git_readback(staged,pinned,fresh,enrollment,*,owner_selected_profile):
    """Independent exact local protected stage blob readback, no fetch or write.

    Called only after existing offmenu_owner_stage author/commit/source check.
    The chosen profile is existing owner decision, not inferred from filenames.
    """
    _,cfg,_=load_profile_config(pinned,enrollment);stage,projection=profile_stage_projection(staged,pinned,fresh)
    need(owner_selected_profile in cfg['profiles'],'no independently selected profile')
    matcher=PY_TEST if owner_selected_profile=='python-affected' else EDGE_TEST
    paths=projection['source_authority']['paths'];tests=[p for p in paths if canonical_path(p) and matcher.fullmatch(p)]
    need(normalized(tests) and all(declared_path(p,owner_selected_profile) for p in paths),'no exact existing selected test scope')
    bare=_root(staged['stage']);need((bare/'objects').is_dir(),'private original staging repository')
    env={'PATH':'/usr/bin:/bin','GIT_CONFIG_NOSYSTEM':'1','GIT_CONFIG_GLOBAL':'/dev/null','GIT_ALLOW_PROTOCOL':'file','GIT_OPTIONAL_LOCKS':'0','GIT_NO_LAZY_FETCH':'1'}
    def git(*args):return subprocess.check_output(['/usr/bin/git','--no-replace-objects','--git-dir='+str(bare),*args],env=env,timeout=4)
    head=git('rev-parse','--verify','refs/heads/'+stage['branch']).decode().strip();tree=git('rev-parse',head+'^{tree}').decode().strip()
    need(head==stage['head'] and tree==stage['tree'] and git('rev-list','--parents','-n','1',head).decode().strip()==head+' '+stage['base'],'exact profile stage head/tree/base')
    changed=sorted(p.decode('utf-8') for p in git('diff','--name-only','--no-renames','-z',stage['base'],head,'--').split(b'\0') if p)
    need(changed==stage['paths'] and bool(changed),'exact profile changed paths')
    output={};blobs={}
    for p in sorted(set(changed)|set(tests)):
        need(canonical_path(p),'exact profile stage path')
        for ref in (stage['base'],head):
            info=git('ls-tree',ref,'--',p).decode().strip().split('\t',1)
            need(len(info)==2 and info[1]==p and bool(re.fullmatch(r'100644 blob [a-f0-9]{40}',info[0])),'existing regular tracked profile file')
        data=git('cat-file','blob',head+':'+p);need(b'\0' not in data,'non-text profile source');data.decode('utf-8')
        if p in changed:output[p]=raw_sha(data)
        if p in tests:blobs[p]=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
    return dict(trusted_head=head,trusted_tree=tree,tracked_test_blobs=blobs,outputs=output)


def build_profile_reservation(staged,pinned,fresh,enrollment,*,owner_selected_profile,trusted_head,trusted_tree,tracked_test_blobs):
    """Pure expected reservation. owner_selected_profile must come from the
    protected owner reviewed exact task/test plan, not arbitrary caller/model.
    No automatic selection for missing or ambiguous tests/profile.
    """
    root,cfg,pin=load_profile_config(pinned,enrollment);stage,projection=profile_stage_projection(staged,pinned,fresh)
    need(isinstance(owner_selected_profile,str) and owner_selected_profile in cfg['profiles'],'no independently selected profile')
    profile=owner_selected_profile;a=projection['source_authority'];matcher=PY_TEST if profile=='python-affected' else EDGE_TEST
    tests=[p for p in a['paths'] if canonical_path(p) and matcher.fullmatch(p)]
    need(normalized(tests) and all(declared_path(p,profile) for p in a['paths']) and type(tracked_test_blobs) is dict and set(tracked_test_blobs)==set(tests),'exact owner-selected tracked test set unavailable')
    env=cfg['profiles'][profile]['environment_sha256'];selection=dict(version='offmenu-owner-validation-profile/v2',source_authority_sha256=projection['source_authority_sha256'],profile=profile,test_paths=tests,test_blob_sha1=tracked_test_blobs,environment_sha256=env)
    request=request_for_profile(stage,projection,selection,trusted_head=trusted_head,trusted_tree=trusted_tree,tracked_test_blobs=tracked_test_blobs,qualified_profile=profile,qualified_environment_sha256=env)
    index=dict(version=INDEX_VERSION,issue_id=stage['issue_id'],source_run_id=stage['run_id'],head=stage['head'],tree=stage['tree'],base=stage['base'],source_authority_sha256=projection['source_authority_sha256'],owner_config_sha256=pin,selection=selection,operation_key=request['operation_key'],request_sha256=raw_sha(raw_json(request)))
    return root,index,request


def _reserve_profile_index(root,index,request):
    """Owner-only future call under existing custody. Index FIRST, never send.
    Existing request reservation remains solely validation_profile_step's job.
    """
    need(set(index)==INDEX_FIELDS and index['version']==INDEX_VERSION and index['request_sha256']==raw_sha(raw_json(request)) and index['operation_key']==request['operation_key'],'exact expected profile reservation')
    root=_root(root);name=selection_name(index['issue_id'],index['source_run_id'],index['head']);path=root/name
    if os.path.lexists(path):
        _,old=_read(root,name);need(old==raw_json(index),'retained profile selection changed');return False
    try:_record(path,index)
    except FileExistsError:
        _,old=_read(root,name);need(old==raw_json(index),'concurrent profile selection changed');return False
    return True


def reserve_profile_selection(staged,pinned,fresh,enrollment,*,owner_selected_profile,trusted_head,trusted_tree,tracked_test_blobs):
    """Future existing protected owner invocation only; reverify config and
    exact stage before immutable index creation. No request or egress here."""
    root,index,request=build_profile_reservation(staged,pinned,fresh,enrollment,owner_selected_profile=owner_selected_profile,trusted_head=trusted_head,trusted_tree=trusted_tree,tracked_test_blobs=tracked_test_blobs)
    created=_reserve_profile_index(root,index,request)
    return created,index,request


def retained_profile_material(staged,pinned,fresh,enrollment,*,trusted_head,trusted_tree,tracked_test_blobs,outputs):
    """Read exact existing selection/request/receipt. Never pick a new profile."""
    root,cfg,pin=load_profile_config(pinned,enrollment)
    stage,projection=profile_stage_projection(staged,pinned,fresh)
    name=selection_name(stage['issue_id'],stage['run_id'],stage['head']);index,index_raw=_read(root,name)
    need(set(index)==INDEX_FIELDS and index['version']==INDEX_VERSION and index['owner_config_sha256']==pin and type(index['selection']) is dict,'exact retained profile index')
    _,expected,request=build_profile_reservation(staged,pinned,fresh,enrollment,owner_selected_profile=index['selection'].get('profile'),trusted_head=trusted_head,trusted_tree=trusted_tree,tracked_test_blobs=tracked_test_blobs)
    need(index_raw==raw_json(expected),'retained profile stage/config/selection differs')
    key=request['operation_key'];req_name='offmenu-validation-'+key+'.json';receipt_name='offmenu-validation-'+key+'.receipt.json';saved,req_raw=_read(root,req_name)
    need(raw_sha(req_raw)==index['request_sha256'] and saved==request,'exact retained owner request differs')
    validation,receipt_raw=_read(root,receipt_name)
    need(set(validation)==RECEIPT_FIELDS and validation['policy_sha256']==cfg['policy_sha256'] and validation['capacity_policy_sha256']==cfg['capacity_policy_sha256'] and validation['validator_revision']==stage['base'] and exact_uuid(validation['windmill_job_id']) and validation['evidence_id']==validation['windmill_job_id'] and validation['outputs']==outputs and type(outputs) is dict and set(outputs)==set(stage['paths']) and validation['coverage_limit']=='Exact owner-selected fixed nonweb source validation; no release or live product acceptance.','independent exact profile receipt/source output differs')
    checks=validation['checks'];need(type(checks) is list and all(type(c) is dict and set(c)=={'id','argv','required','status','exit_code','skipped','log_sha256'} and c['id']=='source-'+str(i) for i,c in enumerate(checks)),'exact fixed profile check set')
    cleanup=validation['cleanup_readback'];unit='uif-foo-'+raw_sha(request['host_job_id'].encode())+'.service';need(type(cleanup) is dict and unit in cleanup and all(type(row) is dict and row.get('Id')==k and row.get('MainPID')==row.get('ControlPID')=='0' and row.get('ActiveState')=='inactive' and row.get('SubState')=='dead' and row.get('Result')=='success' for k,row in cleanup.items()),'exact profile child cleanup')
    visible=profile_review_input(request,validation)
    need(visible['validation_receipt_sha256']==raw_sha(receipt_raw[:-1]),'profile receipt canonical digest differs')
    for path,raw in ((name,index_raw),(req_name,req_raw),(receipt_name,receipt_raw)):
        _,again=_read(root,path);need(again==raw,'profile original changed during read')
    _,again=_read(root,'offmenu-profile-config-'+pin+'.json');need(raw_sha(again)==pin,'profile owner config changed')
    return dict(stage=stage,projection=projection,index=index,request=request,validation=validation,visible=visible)


def profile_review_receipt(staged,pinned,fresh,enrollment,history,verdict_raw,*,implementation_actors,trusted_head,trusted_tree,tracked_test_blobs,outputs):
    """No v1 approval reuse; first native v2 original only, already enrolled.

    Recompute immutable original owner material before shared exact independent
    native review identity/receipt/actual verdict checks. No settlement sent.
    """
    from offmenu_review_receipt import _review_receipt_with_input
    m=retained_profile_material(staged,pinned,fresh,enrollment,trusted_head=trusted_head,trusted_tree=trusted_tree,tracked_test_blobs=tracked_test_blobs,outputs=outputs)
    stage=dict(m['stage'],owner_profile_projection=m['projection'])
    from offmenu_profile_generation import history_generation_pinned
    history_pinned=history_generation_pinned(pinned,stage,history)
    return _review_receipt_with_input(stage,m['visible'],history,history_pinned,verdict_raw,implementation_actors=implementation_actors)
