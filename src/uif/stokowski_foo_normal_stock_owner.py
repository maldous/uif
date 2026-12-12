"""Stock coding-class binding for the normal Native launcher."""
from pathlib import Path
from .handoff_store import digest,require
from .provider_discovery import Adapter
from .provider_pool import ProviderRoute,RouteAvailability
from .stokowski_cloudflare.remote_authority import protected_record
from .stokowski_cloudflare.stock_codex import StockCodexBinding,StockCodexRoute
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_author_owner_site import bind_foo_stock_author_attempt_grant
from .stokowski_foo_ordinary_stock_policy import (OrdinaryStockHost,
    bind_foo_ordinary_stock_policy, bind_ordinary_stock_host_observer)
from .stokowski_foo_stock_author_site import FooStockAuthorSender,StockAuthorMetadata
from .stokowski_foo_stock_coding_class import build_stock_coding_class,class_route_pin
from .stokowski_stock_thread_tools import StockThreadToolPolicy,_KNOWN_FEATURES

def bind_foo_normal_stock_owner(*, composition, host, metadata_path, class_policy_path,
                               class_policy_sha256, read_control_decision, observe_workspace):
    """Bind the enrolled private writer from protected configuration, without RPC."""
    require(type(host) is OrdinaryStockHost
            and callable(read_control_decision) and callable(observe_workspace),
            'normal_stock_coding_class_binding')
    metadata=protected_record(Path(metadata_path))
    policy=protected_record(Path(class_policy_path))
    require(digest(policy)==class_policy_sha256 and type(policy) is dict
        and set(policy)=={'schema','enrollment','private_policy_sha256','predicate','capabilities','included_only','fallback_disabled'}
        and policy['schema']=='uif.stock-author-coding-class-policy/1'
        and policy['predicate']=='provider-declared-coding-text-reasoning'
        and policy['capabilities']==['author-general-coding']
        and policy['included_only'] is True and policy['fallback_disabled'] is True,'stock_class_protected_policy')
    record=dict(policy['enrollment']);require(record.get('roles')==['author'],'stock_class_enrollment_role')
    enrollment=ProviderEnrollment(**{**record,'roles':frozenset({'author'})})
    require((enrollment.provider,enrollment.client,enrollment.repository)==('codex','codex','maldous/uif')
        and all(metadata.get(k)==getattr(enrollment,k) for k in ('client_build_sha256','account_sha256','credential_epoch_sha256'))
        and type(composition.managed_codex) is StockCodexBinding,'stock_class_enrolled_account')
    require(metadata['service']==host.release+'.service' and metadata['socket']==str(host.socket)
        and (metadata['client_build_sha256'],policy['private_policy_sha256'])
        ==(host.build_sha256,host.policy_sha256),'stock_class_physical_policy')
    observe_host=bind_ordinary_stock_host_observer(host)
    def assert_class_current():
        return protected_record(Path(class_policy_path))==policy
    tools=StockThreadToolPolicy(_KNOWN_FEATURES)
    def owner_pid():
        import subprocess
        return int(subprocess.check_output(['/usr/bin/systemctl','show',metadata['service'],
            '-p','MainPID','--value'],text=True,timeout=5))
    def observe_writer_incarnation(pid):
        selected = observe_host(pid)
        require(assert_class_current(), "stock_author_incarnation_class_changed")
        return {"service":metadata['service'], "uid":host.uid, "pid":selected.pid,
                "invocation":selected.invocation}
    def make_sender(model,capabilities,clock):
        require(capabilities==frozenset({'author-general-coding'}),'stock_class_capability')
        pin=class_route_pin(class_policy_sha256,model)
        route=ProviderRoute('stock-coding-class-'+digest({'enrollment':record,'model':model,'adapter':pin})[:32],
            'codex','codex',model,enrollment.client_build_sha256,enrollment.account_sha256,
            enrollment.credential_epoch_sha256,pin,enrollment.workspace_id,enrollment.project_id,
            enrollment.repository,frozenset({'author'}))
        stock=StockCodexBinding(auth_scope_id=composition.managed_codex.auth_scope_id,
            route=StockCodexRoute(model,metadata['user_id'],metadata['plan_type']),socket_path=metadata['socket'],included_only=True)
        grant=bind_foo_stock_author_attempt_grant(composition=composition,route=route,
            read_control_decision=read_control_decision,observe_workspace=observe_workspace)
        verify_private=bind_foo_ordinary_stock_policy(config=host,route=route,read_author_grant=grant,
            thread_tool_policy=tools,observe_host=observe_host)
        async def verify(*args,**kwargs):
            return (assert_class_current() is True and await verify_private(*args,**kwargs) is True
                and assert_class_current() is True)
        async def read():return None  # One authenticated class snapshot owns discovery.
        def project(evidence,request):
            if (type(evidence) is not StockAuthorMetadata or evidence.route!=route
                or not evidence.observed_at<=clock()<evidence.expires_at):return None
            return RouteAvailability(route,request,'available',evidence.observed_at,evidence.expires_at,
                digest({'class_policy':class_policy_sha256,'route':route.route_id,'observed_at':evidence.observed_at}),True,True,True)
        adapter=Adapter(route,read,project,lambda evidence,request:capabilities if project(evidence,request) is not None else frozenset())
        return FooStockAuthorSender(host.release,route,stock,owner_pid,lambda:metadata['credential_epoch_sha256'],
            verify,'codex',3600,adapter,grant,tools,observe_writer_incarnation)
    # Seed is only an authenticated metadata peer until the first fresh class
    # observation qualifies its model. It is not an admission by construction.
    clock_holder={'clock':lambda:0.}
    seed=make_sender(metadata['model'],frozenset({'author-general-coding'}),lambda:clock_holder['clock']())
    dynamic=build_stock_coding_class(seed=seed,enrollment=enrollment,class_policy_sha256=class_policy_sha256,make_sender=make_sender,assert_class_current=assert_class_current,composition=composition)
    from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
    original_prepare=dynamic.sender_ports.prepare_release
    def prepare(base_release,publication):
        clock_holder['clock']=base_release.discovery.clock
        return original_prepare(base_release,publication)
    dynamic.sender_ports=FooAuthorSenderPorts(enrollment,prepare,dynamic.sender_ports.read_terminal_route)
    return dynamic
