"""Optional protected Stock coding-class owner: future additions need no table.

This recipe consumes one independently pinned class authorization. The complete
fresh authenticated same-account metadata supplies model identities/coding
claims, and the existing enrolled interpreter/private policy owns tools and
per-turn confinement. No account, permission or spend authority is created.
"""
from pathlib import Path
from uif.handoff_store import digest,require
from uif.provider_discovery import Adapter
from uif.provider_pool import ProviderRoute,RouteAvailability
from uif.stokowski_cloudflare.remote_authority import protected_record
from uif.stokowski_cloudflare.stock_codex import StockCodexBinding,StockCodexRoute
from uif.stokowski_dynamic_roster import ProviderEnrollment
from uif.stokowski_foo_author_owner_site import bind_foo_stock_author_attempt_grant
from uif.stokowski_foo_stock_author_site import FooStockAuthorSender,StockAuthorMetadata
from uif.stokowski_foo_stock_coding_class import build_stock_coding_class,class_route_pin
from uif.stokowski_stock_thread_tools import StockThreadToolPolicy,_KNOWN_FEATURES

def build_stock_sender_owner(*,composition,class_policy_path,class_policy_sha256,
        scoped_owner_module,read_control_decision,observe_retained_workspace,read_continuation):
    """The protected selected loader supplies source-pinned scoped_owner_module."""
    base=scoped_owner_module
    metadata=protected_record(base.BASE/'private-stock-account-metadata.json')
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
    private=base._module(base.PRIVATE_POLICY,base.PRIVATE_POLICY_SHA)
    require(metadata['service']==private.RELEASE+'.service' and metadata['socket']=='/run/'+private.RELEASE+'/app.sock'
        and policy['private_policy_sha256']==private.POLICY_SHA,'stock_class_physical_policy')
    def assert_class_current():
        return protected_record(Path(class_policy_path))==policy
    tools=StockThreadToolPolicy(_KNOWN_FEATURES)
    def owner_pid():
        import subprocess
        return int(subprocess.check_output(['/usr/bin/systemctl','show',metadata['service'],
            '-p','MainPID','--value'],text=True,timeout=5))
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
            read_control_decision=read_control_decision,observe_workspace=observe_retained_workspace)
        verify_private=private.bind_private_stock_policy(route=route,read_author_grant=grant,thread_tool_policy=tools)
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
        return FooStockAuthorSender(private.RELEASE,route,stock,owner_pid,lambda:metadata['credential_epoch_sha256'],
            verify,'codex',3600,adapter,grant,tools,helper_search_path='/usr/bin:/bin')
    # Seed is only an authenticated metadata peer until the first fresh class
    # observation qualifies its model. It is not an admission by construction.
    clock_holder={'clock':lambda:0.}
    seed=make_sender(metadata['model'],frozenset({'author-general-coding'}),lambda:clock_holder['clock']())
    dynamic=build_stock_coding_class(seed=seed,enrollment=enrollment,class_policy_sha256=class_policy_sha256,make_sender=make_sender,assert_class_current=assert_class_current,composition=composition)
    from uif.stokowski_foo_author_roster_site import FooAuthorSenderPorts
    original_prepare=dynamic.sender_ports.prepare_release
    def prepare(base_release,publication):
        clock_holder['clock']=base_release.discovery.clock
        return original_prepare(base_release,publication)
    dynamic.sender_ports=FooAuthorSenderPorts(enrollment,prepare,dynamic.sender_ports.read_terminal_route)
    previous_module=base._module(base.ENROLLED_SENDER,base.ENROLLED_SENDER_SHA)
    previous=previous_module.build_stock_sender_owner(composition=composition,read_control_decision=read_control_decision,
        observe_workspace=observe_retained_workspace,read_continuation=read_continuation)
    result=base._retain_previous_owner(dynamic,previous,metadata)
    composition._uif_canary_stock_author_owner=result
    return result
