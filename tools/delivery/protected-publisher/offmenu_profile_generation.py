"""Exact reviewed owner successor for the current parent-template correction.
Existing originals keep their native author binding. No validation replay.
"""
import copy,os,re
from pathlib import Path
from offmenu_validation_profiles import need,hexsha
from offmenu_profile_selection import _read,raw_sha,selection_name,load_profile_config
from offmenu_enrollment import referenced
OLD_CONFIG='a46212c922a6d13f6328a8fa3334d4713b4c800ea37699bb427e3e6cab0701c0'
OLD_HELPER='441e0b16418382719c83276d9b417ab327b9cd7ce6f6f90bc10da40d9d15ed05'
NEW_HELPER='485e72338e1db56fd0f92f5fe8ddd8d69f731e0dd2b04e27d2e418e3826c6a18'
OLD_WRAPPER='8acb3a4a7dac318108e3ea7a7798bcca3a87dc3ac0ac6681058db1ae698cfe81'
TEMPLATE='1a7953543c0bab5f97715e93c28494707ca749f5640cf0a485a20412e66aa450'
HELPER='u/admin/offmenu_nonweb_project_checks';WRAPPER='u/admin/offmenu_native_validation';INNER='u/admin/foo_root_jobs'
VERSION='offmenu-owner-profile-generation-successor/v1'
FIELDS={'version','old_config_sha256','new_config_sha256','old_helper_source_sha256','new_helper_source_sha256','old_wrapper_source_sha256','new_wrapper_source_sha256','new_wrapper_inverse_template_sha256','review_evidence_id'}

def name():return 'offmenu-profile-generation-successor-'+OLD_CONFIG+'.json'
def inverse_wrapper(raw,assigned):
    need(hexsha(assigned,16),'actual assigned helper hash')
    exact=('PROFILE_CHILD_HASHES={PROFILE_SCRIPT:"'+assigned+'",INNER:CHILD_HASHES[INNER]}').encode();placeholder=b'PROFILE_CHILD_HASHES={PROFILE_SCRIPT:None,INNER:CHILD_HASHES[INNER]}'
    need(raw.count(exact)==1 and placeholder not in raw and raw_sha(raw.replace(exact,placeholder,1))==TEMPLATE,'exact reviewed v1-preserving wrapper template successor')

def verify_generation(state,pinned):
    from offmenu_profile_enrollment import load_profile_enrollment
    root=Path(pinned['route']['owner_validation_root']);need(pinned['route']['owner_profile_config_sha256']==OLD_CONFIG,'only affected original owner generation')
    m,mraw=_read(root,name());need(set(m)==FIELDS and m['version']==VERSION and m['old_config_sha256']==OLD_CONFIG and hexsha(m['new_config_sha256'],64) and m['new_config_sha256']!=OLD_CONFIG and m['old_helper_source_sha256']==OLD_HELPER and m['new_helper_source_sha256']==NEW_HELPER and m['old_wrapper_source_sha256']==OLD_WRAPPER and hexsha(m['new_wrapper_source_sha256'],64) and m['new_wrapper_source_sha256']!=OLD_WRAPPER and m['new_wrapper_inverse_template_sha256']==TEMPLATE and isinstance(m['review_evidence_id'],str) and bool(m['review_evidence_id'].strip()),'exact independently reviewed owner generation successor')
    old,ou=load_profile_enrollment(state,pinned);_,oc,_=load_profile_config(pinned,old)
    effective=copy.deepcopy(pinned);effective['route']['owner_profile_config_sha256']=m['new_config_sha256'];new,nu=load_profile_enrollment(state,effective);_,nc,_=load_profile_config(effective,new)
    need(oc['helper_source_sha256']==OLD_HELPER and oc['wrapper_source_sha256']==OLD_WRAPPER and nc['helper_source_sha256']==NEW_HELPER and nc['wrapper_source_sha256']==m['new_wrapper_source_sha256'] and nu['review_evidence_id']==m['review_evidence_id'],'actual independently reviewed successor source')
    allowed={'helper_source_sha256','wrapper_source_sha256','unit_source_review_sha256','script_hashes'}
    need({k:v for k,v in oc.items() if k not in allowed}=={k:v for k,v in nc.items() if k not in allowed} and oc['script_hashes'][INNER]==nc['script_hashes'][INNER] and all(oc['script_hashes'][k]!=nc['script_hashes'][k] for k in (HELPER,WRAPPER)),'same owner profile/runtime/qualification, selected scripts only')
    need(all(old[k]==new[k] for k in old if k not in ('script_hashes','unit_source_review','owner_profile_config_sha256')),'same immutable owner policy/runtime/root intake')
    _,wr=referenced(root,nu['wrapper_source']);inverse_wrapper(wr,nc['script_hashes'][HELPER]);need(raw_sha(wr)==nc['wrapper_source_sha256'],'actual successor wrapper bytes')
    need(_read(root,name())[1]==mraw,'owner successor changed');return effective,new,nu,m

def resolve_generation(state,item,staged,pinned,fresh,*,allow_first=False):
    route=pinned['route'];root=Path(route['owner_validation_root'])
    if route.get('owner_profile_config_sha256')!=OLD_CONFIG or not os.path.lexists(root/name()):return pinned
    index_name=selection_name(staged['issue_id'],staged['run_id'],staged['head'])
    try:index,_=_read(root,index_name)
    except FileNotFoundError:index=None
    # Retain already selected original; no old reservation replay or migration.
    if index is not None and index.get('owner_config_sha256')==OLD_CONFIG:return pinned
    effective,new,nu,m=verify_generation(state,pinned)
    if index is not None:
        need(index.get('owner_config_sha256')==m['new_config_sha256'],'foreign retained owner generation');return effective
    if not allow_first:return pinned
    from offmenu_profile_enrollment import load_profile_enrollment
    from offmenu_profile_selection_producer import prepare_reviewed_profile_reservation
    from offmenu_enrollment import load_enrollment
    web=load_enrollment(state);need(web['script_hashes'][WRAPPER]==new['script_hashes'][WRAPPER],'current owner wrapper generation differs before first validation')
    old,_=load_profile_enrollment(state,pinned)
    prior=prepare_reviewed_profile_reservation(staged,pinned,fresh,old,item.get('Description'));candidate=prepare_reviewed_profile_reservation(staged,effective,fresh,new,item.get('Description'))
    need(prior is not None and candidate is not None and prior[0]==candidate[0]==root and prior[2]==candidate[2] and prior[1]['operation_key']==candidate[1]['operation_key'],'exact first validation same original request')
    k=prior[2]['operation_key'];need(not any(os.path.lexists(root/n) for n in ('offmenu-validation-'+k+'.json','offmenu-validation-'+k+'.receipt.json','offmenu-validation-'+k+'-status-0.json','offmenu-prepared-'+k+'.json',index_name)),'prior original reservation possible; no replay')
    return effective


def corrected_web_wrapper_source(web,review):
    """The narrow v1 wrapper source identity exception is the same actual owner correction.
    The old web helper/commands/assigned wrapper still checked by existing caller.
    """
    from offmenu_validation_profiles import OWNER,TEAM,PROJECT,URL
    root=Path(web['validation_root']);route=dict(key='offmenu',owner_validation_root=str(root),owner_profile_config_sha256=OLD_CONFIG,source_owner_id=OWNER,team_id=TEAM,project_id=PROJECT,clone_url=URL,base_branch='develop',reviewer_profile='offmenu-reviewer')
    if not os.path.lexists(root/name()):return False
    _,en,_,m=verify_generation(root.parent,{'route':route})
    return (review.get('wrapper_sha256')==m['new_wrapper_source_sha256'] and web['script_hashes'][WRAPPER]==en['script_hashes'][WRAPPER])


def history_generation_pinned(effective,stage,history):
    """Keep exact native route identity for author/reviewer history; the
    independently validated effective config is validation-only, not a route rewrite.
    """
    authors=[r for r in history if r.get('Identifier')==stage['identifier'] and r.get('runID')==stage['run_id'] and not r.get('Kind') and r.get('Status')=='succeeded']
    if len(authors)!=1:return effective  # existing strict history reader refuses
    old_route=(authors[0].get('repositoryRoute') or {}).get('route')
    if old_route==effective['route']:return effective
    original=copy.deepcopy(effective);original['route']['owner_profile_config_sha256']=OLD_CONFIG
    need(old_route==original['route'],'native original route changed beyond reviewed validation generation')
    root=Path(original['route']['owner_validation_root']);verified,_,_,_=verify_generation(root.parent,original)
    need(verified==effective,'native historical route not exact owner-reviewed validation successor')
    return original
