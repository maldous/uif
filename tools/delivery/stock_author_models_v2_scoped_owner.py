"""Optional selected-version owner for the existing private coding-model class.

Construction and qualification make no RPC, thread, turn, claim or grant calls.
The protected producer supplies authenticated provider capability metadata;
normal discovery and every selected sender still recheck live account/quota,
current Control custody, workspace, effective tools and private policy.
"""
import hashlib
import importlib.util
from pathlib import Path
import re
import stat
import subprocess
import sys

from uif.handoff_store import digest, require
from uif.stokowski_cloudflare.remote_authority import protected_record

BASE=Path('/etc/uif/ordinary-uif1348/canary-20261210/owner/control')
PRIVATE_POLICY=BASE/'stock/private_stock_policy.scope-v1.py'
PRIVATE_POLICY_SHA='df69b6f305c85d6393335ca973373260825aae51aff3da4ad57dd6e074745f8f'
ENROLLED_SENDER=BASE/'stock_sender.candidate-v1.py'
ENROLLED_SENDER_SHA='7879a694ef819f2d46e3ed221f989bb910951a537c70d14ef54f0387d2647793'
RECIPE_SHA='8d660719cb9e75e7a836b5ac9dd228f53ade25b22fee212d8fcdd19cc480001c'
RECIPE=Path('/opt/uif-stokowski/uif1382-canary-20261210/stock_author_models_v2.'+RECIPE_SHA[:8]+'.py')


def _source(path,pin):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid==0 and info.st_nlink==1
            and stat.S_IMODE(info.st_mode)==0o444,'stock_v2_root_source')
    for parent in path.parents:
        mode=parent.lstat()
        require(stat.S_ISDIR(mode.st_mode) and mode.st_uid==0 and not mode.st_mode&0o022,
                'stock_v2_root_source_parent')
    data=path.read_bytes();after=path.lstat()
    require((info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns)==
            (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns)
            and hashlib.sha256(data).hexdigest()==pin,'stock_v2_source_pin')
    return data


def _module(path,pin):
    data=_source(path,pin)
    name='uif_stock_v2_'+pin
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);sys.modules[name]=module
    exec(compile(data,str(path),'exec'),module.__dict__)
    return module


def coding_class_qualifications(evidence,metadata):
    """Provider-declared coding+text class; never infer from a model's name.

    This class is an inference from authenticated provider descriptions and
    text/tool payload modality under the already enrolled coding interpreter.
    It does not assert a completed model turn or qualify other stage roles.
    """
    require(type(evidence) is dict
            and evidence.get('schema')=='uif.stock-coding-model-metadata/1'
            and evidence.get('source')=='authenticated-same-private-account-model/list'
            and evidence.get('ordinary_usage_allowed') is True
            and type(evidence.get('thread_operations')) is int and evidence['thread_operations']==0
            and type(evidence.get('turn_operations')) is int and evidence['turn_operations']==0
            and all(evidence.get(key)==metadata.get(key) for key in
                ('client_build_sha256','account_sha256','credential_epoch_sha256'))
            and type(evidence.get('models')) is list and 1<=len(evidence['models'])<=128,'stock_v2_capability_provenance')
    rows={};seen=set()
    for model in evidence['models']:
        require(type(model) is dict and type(model.get('id')) is str
                and model['id'] not in seen,'stock_v2_ambiguous_model')
        seen.add(model['id'])
        efforts=model.get('supportedReasoningEfforts')
        if (model.get('hidden') is not False or model.get('model')!=model['id']
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',model['id'])
                or type(model.get('description')) is not str
                or re.search(r'\bcoding\b',model['description'],re.IGNORECASE) is None
                or type(model.get('inputModalities')) is not list or 'text' not in model['inputModalities']
                or type(efforts) is not list or not efforts
                or not any(type(row) is dict and row.get('reasoningEffort')==model.get('defaultReasoningEffort')
                           for row in efforts)):
            continue
        rows[model['id']]={'capabilities':['author-general-coding'],'included_only':True,'fallback_disabled':True}
    require(bool(rows),'stock_v2_no_coding_class')
    return rows


def _retain_previous_owner(dynamic,previous,metadata):
    """Keep actual v1 proof readers; its discovery is never installed or polled."""
    from dataclasses import replace
    from types import SimpleNamespace
    from uif.native_model_adapter import Unavailable
    from uif.stokowski_dynamic_roster import QualifiedModelRoster
    from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts
    from uif.stokowski_trial_original import ORDINARY_FIELD,read_settlement
    publication_holder={}
    def new_keys():return {(r.route_id,r.client,r.model) for r in dynamic.models.routes}
    old_key=('canary-stock-author-'+metadata['model'].replace('.','-'),'codex',metadata['model'])
    require(old_key not in new_keys(),'stock_v2_previous_identity_overlap')
    def prepare(base,publication):
        # Bind the same real retained port using an isolated, unscheduled roster.
        # Discard its discovery: v1 gets no new-admission source or polling job.
        previous.sender_ports.prepare_release(replace(base,
            model_roster=QualifiedModelRoster(clock=base.model_roster.clock)),publication)
        result=dynamic.sender_ports.prepare_release(base,publication)
        publication_holder['publication']=publication
        return result
    def terminal(admission,receipt):
        found=[route for read in (dynamic.sender_ports.read_terminal_route,
            previous.sender_ports.read_terminal_route) if (route:=read(admission,receipt)) is not None]
        require(len(found)<=1,'stock_v2_retained_identity_ambiguous')
        return found[0] if found else None
    def selected(workspace):
        publication=publication_holder.get('publication')
        if publication is None:raise Unavailable('Stock model owner is not prepared')
        record=read_settlement(publication,workspace)
        retained=record.get(ORDINARY_FIELD) if type(record) is dict else None
        intent=retained.get('intent') if type(retained) is dict else None
        if type(intent) is not dict:raise Unavailable('Retained stock original selector is unavailable')
        key=tuple(intent.get(k) for k in ('route_id','client','model'))
        if key in new_keys():return dynamic
        if key==old_key:return previous
        restore=getattr(dynamic,'restore_retained_selector',None)
        if callable(restore) and restore(intent) is True:return dynamic
        raise Unavailable('Retained stock original identity is not enrolled')
    async def read_author(stage,review):
        # Both existing readers authenticate full same-original proofs. A None
        # result is a route mismatch, never an exception/denial downgrade.
        found=await dynamic.read_author(stage,review)
        return found if found is not None else await previous.read_author(stage,review)
    async def read_author_original(request):
        return await selected(request.workspace).read_author_original(request)
    def read_candidate(hint,admission):
        return selected(admission.workspace).read_candidate(hint,admission)
    async def prepare_candidate(owner,issue,attempt,admission):
        chosen=selected(admission.workspace)
        prepare=getattr(chosen,'prepare_candidate',None)
        require(callable(prepare),'stock_v2_candidate_owner_unavailable')
        return await prepare(owner,issue,attempt,admission)
    return SimpleNamespace(sender_ports=FooAuthorSenderPorts(dynamic.sender_ports.enrollment,prepare,terminal),
        read_author=read_author,read_author_original=read_author_original,read_candidate=read_candidate,
        read_normal_candidate=read_candidate,prepare_candidate=prepare_candidate,models=dynamic.models)


def build_stock_sender_owner(*,composition,model_policy_path,model_policy_sha256,
        qualification_path,qualification_sha256,read_control_decision,
        observe_retained_workspace,read_continuation):
    """Select explicitly from the physical scope policy with retained placement.

    The ordinary Native owner supplies its full current/retained admission
    reader and metadata-only retained workspace observer. Fresh clean checkout
    preparation remains in that owner; this effect-time observer cannot use a
    clean pre-Author intermediate after the enrolled author has edited files.
    """
    require(all(callable(fn) for fn in (read_control_decision,observe_retained_workspace,read_continuation)),
            'stock_v2_retained_owner_inputs')
    metadata_path=BASE/'private-stock-account-metadata.json'
    metadata=protected_record(metadata_path)
    evidence=protected_record(Path(qualification_path))
    policy=protected_record(Path(model_policy_path))
    require(digest(evidence)==qualification_sha256 and digest(policy)==model_policy_sha256
            and policy.get('model_qualifications')==coding_class_qualifications(evidence,metadata),
            'stock_v2_qualified_class_pin')
    _source(ENROLLED_SENDER,ENROLLED_SENDER_SHA)
    private=_module(PRIVATE_POLICY,PRIVATE_POLICY_SHA)
    recipe=_module(RECIPE,RECIPE_SHA)
    require(metadata['service']==private.RELEASE+'.service'
            and policy['private_policy_sha256']==private.POLICY_SHA,'stock_v2_physical_private_policy')
    def owner_pid():
        return int(subprocess.check_output(['/usr/bin/systemctl','show',metadata['service'],
            '-p','MainPID','--value'],text=True,timeout=5))
    def bind_policy(route,grant,tools):
        return private.bind_private_stock_policy(route=route,read_author_grant=grant,thread_tool_policy=tools)
    dynamic=recipe.build_stock_sender_owner_v2(composition=composition,metadata_path=metadata_path,
        model_policy_path=model_policy_path,model_policy_sha256=model_policy_sha256,owner_pid=owner_pid,
        bind_enrolled_policy=bind_policy,read_control_decision=read_control_decision,
        observe_workspace=observe_retained_workspace,read_continuation=read_continuation)
    previous_module=_module(ENROLLED_SENDER,ENROLLED_SENDER_SHA)
    previous=previous_module.build_stock_sender_owner(composition=composition,
        read_control_decision=read_control_decision,observe_workspace=observe_retained_workspace,
        read_continuation=read_continuation)
    retained=_retain_previous_owner(dynamic,previous,metadata)
    composition._uif_canary_stock_author_owner=retained
    return retained
