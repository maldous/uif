"""Versioned protected-owner recipe for dynamic private stock Author models.

Source preparation only. The selected owner supplies existing private metadata,
its independently pinned model capability policy and actual per-route policy
verifier. No account, credential, model capability or writable grant is inferred
from a catalogue. This module does not replace the frozen single-model canary.
"""
from dataclasses import asdict, replace
from math import isfinite
from pathlib import Path

from uif.handoff_store import digest, require
from uif.provider_discovery import Adapter
from uif.provider_pool import ProviderRoute, RouteAvailability
from uif.quota_handoff import SHA, TOKEN
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment
from uif.stokowski_foo_author_owner_site import bind_foo_stock_author_attempt_grant
from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts
from uif.stokowski_foo_stock_author_models import build_private_stock_author_models
from uif.stokowski_foo_stock_author_site import (
    FooStockAuthorSender, StockAuthorMetadata, read_private_stock_author_metadata,
)
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy, _KNOWN_FEATURES


def build_stock_author_models_v2(*, composition, metadata_path, model_policy_path, model_policy_sha256,
                                 owner_pid, bind_enrolled_policy, read_control_decision, observe_workspace):
    """Build actual per-model senders with the same account/PID/policy and grants.

    bind_enrolled_policy(route, grant_reader, thread_tool_policy) is the existing
    independently pinned private-host verifier factory, rebuilt for each route.
    It must retain its effective configuration, PID, isolation and thread checks.
    """
    metadata = protected_record(Path(metadata_path))
    policy = protected_record(Path(model_policy_path))
    require(type(policy) is dict and digest(policy) == model_policy_sha256
            and SHA.fullmatch(model_policy_sha256 or '') is not None
            and set(policy) == {'schema','enrollment','private_policy_sha256','model_qualifications'}
            and policy['schema'] == 'uif.foo-stock-author-model-policy/2'
            and SHA.fullmatch(policy['private_policy_sha256'] or '') is not None,
            'stock_models_v2_policy')
    require(all(callable(fn) for fn in (owner_pid, bind_enrolled_policy, read_control_decision, observe_workspace)),
            'stock_models_v2_owner_readers')
    record = dict(policy['enrollment'])
    require(record.get('roles') == ['author'], 'stock_models_v2_author_role')
    enrollment = ProviderEnrollment(**{**record, 'roles': frozenset({'author'})})
    require((enrollment.provider,enrollment.client,enrollment.repository)==('codex','codex','maldous/uif')
            and all(SHA.fullmatch(getattr(enrollment,name) or '') for name in (
                'client_build_sha256','account_sha256','credential_epoch_sha256'))
            and all(metadata.get(name)==getattr(enrollment,name) for name in (
                'client_build_sha256','account_sha256','credential_epoch_sha256')),
            'stock_models_v2_existing_account')
    existing = composition.managed_codex
    require(type(existing) is StockCodexBinding and type(metadata.get('service')) is str
            and metadata['service'].endswith('.service') and type(metadata.get('user_id')) is str
            and bool(metadata['user_id']) and metadata.get('plan_type') not in {None,'free','unknown'},
            'stock_models_v2_existing_stock')
    release = metadata['service'].removesuffix('.service')
    require(TOKEN.fullmatch(release) is not None and metadata.get('socket') == '/run/'+release+'/app.sock',
            'stock_models_v2_existing_socket')
    qualifications = policy['model_qualifications']
    require(type(qualifications) is dict and 1 <= len(qualifications) <= 128
            and all(type(model) is str and TOKEN.fullmatch(model) is not None
                    and type(row) is dict and set(row)=={'capabilities','included_only','fallback_disabled'}
                    and row['included_only'] is True and row['fallback_disabled'] is True
                    and type(row['capabilities']) is list and bool(row['capabilities'])
                    and len(row['capabilities'])==len(set(row['capabilities']))
                    and all(type(cap) is str and TOKEN.fullmatch(cap) is not None for cap in row['capabilities'])
                    for model,row in qualifications.items()), 'stock_models_v2_qualification')
    tools = StockThreadToolPolicy(_KNOWN_FEATURES)
    holder = {}
    senders = []
    for model, qualification in sorted(qualifications.items()):
        caps=qualification['capabilities']
        adapter_pin = digest({'schema':'uif.private-stock-author-model/2','model':model,
            'private_policy_sha256':policy['private_policy_sha256'],'qualification':qualification})
        route = ProviderRoute('stock-author-model-v2-'+digest({'enrollment':record,'model':model,
            'adapter':adapter_pin})[:32], 'codex','codex',model,enrollment.client_build_sha256,
            enrollment.account_sha256,enrollment.credential_epoch_sha256,adapter_pin,
            enrollment.workspace_id,enrollment.project_id,enrollment.repository,frozenset({'author'}))
        stock = StockCodexBinding(auth_scope_id=existing.auth_scope_id,
            route=StockCodexRoute(model,metadata['user_id'],metadata['plan_type']),
            socket_path=metadata['socket'],included_only=True)
        grant = bind_foo_stock_author_attempt_grant(composition=composition,route=route,
            read_control_decision=read_control_decision,observe_workspace=observe_workspace)
        verify = bind_enrolled_policy(route,grant,tools)
        require(callable(verify),'stock_models_v2_enrolled_policy')
        async def read(route=route):
            owner=holder.get('models');clock=holder.get('clock')
            port=owner.port_for_route(route) if owner is not None else None
            return None if port is None or clock is None else await read_private_stock_author_metadata(port,clock=clock)
        def project(evidence,request,route=route):
            clock=holder.get('clock')
            if (type(evidence) is not StockAuthorMetadata or evidence.route!=route or clock is None
                    or not evidence.observed_at <= clock() < evidence.expires_at):return None
            return RouteAvailability(route,request,'available',evidence.observed_at,evidence.expires_at,
                                     digest({'route':route.route_id,'observed_at':evidence.observed_at}),True,True,True)
        def qualified(evidence,request,project=project,caps=frozenset(caps)):
            return caps if project(evidence,request) is not None else frozenset()
        senders.append(FooStockAuthorSender(release,route,stock,owner_pid,
            lambda:metadata['credential_epoch_sha256'],verify,'codex',3600,
            Adapter(route,read,project,qualified),grant,tools))
    models = build_private_stock_author_models(senders=tuple(senders),enrollment=enrollment)
    holder['models']=models
    prepare=models.sender_ports.prepare_release
    def prepare_release(base,publication):
        holder['clock']=base.discovery.clock
        return prepare(base,publication)
    return replace(models,sender_ports=FooAuthorSenderPorts(enrollment,prepare_release,
                                                          models.sender_ports.read_terminal_route))


def build_stock_sender_owner_v2(*, composition, metadata_path, model_policy_path, model_policy_sha256,
                                owner_pid, bind_enrolled_policy, read_control_decision, observe_workspace,
                                read_continuation):
    """Versioned replacement entrypoint; the frozen canary entrypoint is untouched."""
    from types import SimpleNamespace
    from uif.native_model_adapter import Unavailable
    from uif.stokowski_foo_stock_model_lineage import bind_stock_model_lineage
    require(callable(read_continuation),'stock_models_v2_continuation_reader')
    models=build_stock_author_models_v2(composition=composition,metadata_path=metadata_path,
        model_policy_path=model_policy_path,model_policy_sha256=model_policy_sha256,
        owner_pid=owner_pid,bind_enrolled_policy=bind_enrolled_policy,
        read_control_decision=read_control_decision,observe_workspace=observe_workspace)
    holder={}
    prepare=models.sender_ports.prepare_release
    def prepare_release(base,publication):
        result=prepare(base,publication)
        holder['lineage']=bind_stock_model_lineage(models,publication,composition=composition)
        return result
    def lineage():
        value=holder.get('lineage')
        if value is None:raise Unavailable('Actual private stock model release has not been prepared')
        return value
    async def read_author(stage,review):return await lineage().read_author(stage,review)
    async def read_author_original(request):return await lineage().read_author_original(request)
    def read_candidate(hint,admission):return lineage().read_normal_candidate(hint,admission)
    async def prepare_candidate(owner,issue,attempt,admission):
        return await lineage().prepare_candidate(owner,issue,attempt,admission)
    return SimpleNamespace(sender_ports=FooAuthorSenderPorts(models.sender_ports.enrollment,prepare_release,
            models.sender_ports.read_terminal_route),read_author=read_author,
            read_author_original=read_author_original,read_candidate=read_candidate,
            read_normal_candidate=read_candidate,prepare_candidate=prepare_candidate,models=models)
