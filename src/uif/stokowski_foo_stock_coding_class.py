"""Rolling authenticated coding-class admission on one enrolled Stock account.

The protected owner enrolls the class and sender factory once. A fresh provider
metadata snapshot may add a matching model without a per-name table. Every new
port retains the original account, effective private policy, per-turn Control
reader and tools; model visibility cannot add another role or authority.
"""
import asyncio
import json
from dataclasses import dataclass
from math import isfinite
import re
import time

from .codex_quota_observation import parse_account_rate_limits
from .handoff_store import Hold,digest,require,wire
from .native_model_adapter import Unavailable
from .stokowski_cloudflare.stock_codex import StockCodexBinding,_StockRPC
from .stokowski_dynamic_roster import ProviderEnrollment
from .stokowski_foo_stock_model_lineage import PrivateStockAuthorModels
from .stokowski_foo_stock_author_site import FooStockAuthorSender,StockAuthorMetadata,stock_author_release_ports
from .stokowski_foo_stock_model_feed import FooStockModelObservation,FooStockModelOwner,StockModelCapacity,stock_author_model_roster_ports
from .stokowski_native_stock_author import StockNativeAuthorPort,_binary_matches,_socket_identity,_verify_private_login
from .stokowski_foo_author_roster_site import FooAuthorSenderPorts
from .stokowski_diagnostics import record_diagnostic
from .quota_handoff import SHA


def _catalogue_diagnostic(outcome, reason, started):
    """Record bounded refresh state without changing the reader's behavior."""
    try:
        record_diagnostic('author', 'catalogue', outcome, reason, started)
    except Exception:
        pass  # Diagnostics are not a new availability, retry, or effect boundary.

def _author_admission_diagnostic(outcome, reason, started, *, stage='author_admission'):
    """Bounded observation only; it cannot change a route result."""
    try:
        record_diagnostic('author', stage, outcome, reason, started)
    except Exception:
        pass

def class_route_pin(class_policy_sha256,model):
    return digest({'schema':'uif.stock-author-coding-class-route/1','class_policy_sha256':class_policy_sha256,'model':model})

class RetainedClassRouteMismatch(Unavailable):
    pass

NAME=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z')

@dataclass(frozen=True)
class CodingModel:
    model: str
    description: str
    input_modalities: tuple[str,...]
    default_effort: str
    efforts: tuple[str,...]

    def qualifies(self):
        # The provider currently supplies no structured coding/tool capability
        # flag. Require its explicit positive model-for-coding declaration,
        # corroborated by text and a standard advertised reasoning default.
        positive=r'\bmodel\s+(?:(?:is\s+)?(?:designed|optimized|built|intended|suited|suitable)\s+for|for)\s+(?:(?:complex|general|advanced|professional|software)\s+)*coding\b'
        negative=r"\b(?:not|no|non|except|unsupported|unsuitable|unsuited|inappropriate|unfit|incapable|cannot|without|lacks?|lacking|avoid|discouraged|only)\b"
        reasoning=frozenset({'minimal','low','medium','high','xhigh','max','ultra'})
        return (type(self.model) is str and NAME.fullmatch(self.model) is not None
            and type(self.description) is str and re.search(positive,self.description,re.IGNORECASE) is not None
            and re.search(negative,self.description,re.IGNORECASE) is None
            and type(self.input_modalities) is tuple and all(type(value) is str for value in self.input_modalities) and 'text' in self.input_modalities
            and type(self.default_effort) is str and self.default_effort in reasoning
            and type(self.efforts) is tuple and all(type(value) is str and bool(value) for value in self.efforts)
            and self.default_effort in self.efforts)

@dataclass(frozen=True)
class CodingClassSnapshot:
    route: object
    rows: tuple[CodingModel,...]
    ordinary_usage_allowed: bool
    observed_at: float
    expires_at: float
    peer_pid: int

async def _read_class_pages(rpc):
    rows=[];seen=set();cursors=set();cursor=None
    for _ in range(8):
        params={'limit':32,'includeHidden':False}
        if cursor is not None:params['cursor']=cursor
        reply=await rpc.request('model/list',params)
        require(type(reply) is dict and type(reply.get('data')) is list and len(reply['data'])<=32
            and 'nextCursor' in reply,'stock_class_page')
        for row in reply['data']:
            require(type(row) is dict and type(row.get('id')) is str and row['id'] not in seen
                and type(row.get('model')) is str and type(row.get('hidden')) is bool,'stock_class_model_identity')
            seen.add(row['id'])
            if row['hidden'] or row['id']!=row['model'] or NAME.fullmatch(row['id']) is None:continue
            modalities=row.get('inputModalities');efforts=row.get('supportedReasoningEfforts')
            if (type(row.get('description')) is not str or type(modalities) is not list
                or any(type(item) is not str for item in modalities) or type(efforts) is not list
                or type(row.get('defaultReasoningEffort')) is not str
                or any(type(item) is not dict or type(item.get('reasoningEffort')) is not str for item in efforts)):
                continue  # No inferred capability for incomplete provider metadata.
            rows.append(CodingModel(row['id'],row['description'],tuple(modalities),row['defaultReasoningEffort'],
                tuple(item['reasoningEffort'] for item in efforts)))
        cursor=reply['nextCursor']
        if cursor is None:return tuple(rows)
        require(type(cursor) is str and 0<len(cursor)<=128 and cursor not in cursors and reply['data'],
            'stock_class_cursor');cursors.add(cursor)
    raise ValueError('Stock coding-class catalogue exceeds bounded refresh')

async def read_stock_coding_class(port,*,clock):
    """Same-peer/binary/epoch/account/quota-bounded metadata; no thread/turn API."""
    require(type(port) is StockNativeAuthorPort and type(port.stock) is StockCodexBinding
        and callable(clock),'stock_class_enrolled_peer')
    stock,route=port.stock,port.route
    started=time.monotonic()
    try:
        async def observed():
            # The enclosing enrolled discovery lifecycle owns cancellation. A
            # catalogue read is authenticated observation only; no local timer
            # may turn a delayed authenticated result into absence.
            async with stock._connect(stock.socket_path,uri='ws://localhost/rpc',proxy=None,
                max_size=256*1024,close_timeout=1) as connection:
                pid=_socket_identity(connection,port.owner_pid)
                if (port.credential_epoch()!=route.credential_epoch_sha256
                    or not await asyncio.to_thread(_binary_matches,pid,route.client_build_sha256)):
                    _catalogue_diagnostic('unavailable','peer_binding_precheck',started);return None
                rpc=_StockRPC(connection,stock.route.plan_type)
                await rpc.request('initialize',{'clientInfo':{'name':'uif-stock-coding-class','version':'1'},
                    'capabilities':{'experimentalApi':True}})
                await connection.send(wire({'method':'initialized'}).decode())
                await _verify_private_login(rpc,port)
                async def allowance():
                    stock._verify_account(await rpc.request('account/read',{'refreshToken':False}))
                    limits=await rpc.request('account/rateLimits/read',{});account=limits.get('accountId')
                    if type(account) is not str or digest(account)!=route.account_sha256:return None
                    observed=parse_account_rate_limits(wire(limits),account=account,limit_id=port.limit_id,
                        now_epoch_seconds=int(time.time()))
                    stock._verify_account(await rpc.request('account/read',{'refreshToken':False}))
                    return observed
                before=await allowance()
                if before is None:
                    _catalogue_diagnostic('unavailable','account_precheck_unavailable',started);return None
                rows=await _read_class_pages(rpc)
                after=await allowance()
                if after is None:
                    _catalogue_diagnostic('unavailable','account_postcheck_unavailable',started);return None
                await _verify_private_login(rpc,port)
                if (port.credential_epoch()!=route.credential_epoch_sha256
                    or _socket_identity(connection,port.owner_pid)!=pid
                    or not await asyncio.to_thread(_binary_matches,pid,route.client_build_sha256)):
                    _catalogue_diagnostic('unavailable','peer_binding_changed',started);return None
                return pid,before,rows,after
        result=await observed()
        if result is None:
            return None
        pid,before,rows,after=result
        now=clock()
        if type(now) not in (int,float) or not isfinite(now) or now<0:
            _catalogue_diagnostic('invalid_response','clock_invalid',started);return None
        allowed=all(observed.ordinary_usage_allowed is True and observed.spend_control_reached is False
            and all(window.used_percent<100 for window in observed.windows) for observed in (before,after))
        if not allowed:
            _catalogue_diagnostic('empty','ordinary_usage_inactive',started)
        elif not rows:
            _catalogue_diagnostic('empty','catalogue_empty',started)
        else:
            _catalogue_diagnostic('observed','catalogue_complete',started)
        return CodingClassSnapshot(route,rows,allowed,now,now+30,pid)
    except asyncio.CancelledError:
        _catalogue_diagnostic('cancelled','catalogue_cancelled',started)
        raise
    except TimeoutError:
        _catalogue_diagnostic('timeout','catalogue_deadline',started)
        return None
    except EOFError:
        _catalogue_diagnostic('eof','catalogue_eof',started)
        raise
    except Hold:
        _catalogue_diagnostic('hold','catalogue_hold',started)
        return None
    except (KeyError,TypeError,ValueError):
        _catalogue_diagnostic('invalid_response','catalogue_response',started)
        return None
    except (OSError,stock._connection_error):
        _catalogue_diagnostic('unavailable','catalogue_transport',started)
        return None


def build_stock_coding_class(*,seed,enrollment,class_policy_sha256,make_sender,assert_class_current,max_cold_restores=256,composition=None):
    """Bind the protected class factory, preserving all constructed originals.

    make_sender(model, capabilities, clock) is enrolled source, never supplied
    by a model-list response. Its route must remain stable for the same class,
    model, account, epoch and effective private policy after reconstruction.
    """
    require(type(seed) is FooStockAuthorSender and type(enrollment) is ProviderEnrollment
        and enrollment.roles==frozenset({'author'}) and enrollment.permits(seed.route)
        and type(class_policy_sha256) is str and SHA.fullmatch(class_policy_sha256) is not None
        and callable(make_sender) and callable(assert_class_current)
        and type(max_cold_restores) is int and 1<=max_cold_restores<=256,'stock_class_owner_enrollment')
    ports={};senders={};by_model={};holder={};cold_only=set();capacity=StockModelCapacity()
    def identity(sender):
        return (sender.release,sender.stock.auth_scope_id,sender.stock.socket_path,sender.stock.route.user_id,
            sender.stock.route.plan_type,sender.limit_id,sender.thread_tool_policy,
            sender.observe_writer_incarnation)
    def mount(sender,base,publication):
        require(type(sender) is FooStockAuthorSender and enrollment.permits(sender.route)
            and sender.route.roles==frozenset({'author'}) and sender.route.model==sender.stock.route.model
            and sender.route.adapter_route_sha256==class_route_pin(class_policy_sha256,sender.route.model)
            and identity(sender)==identity(seed),'stock_class_sender_account')
        previous=senders.get(sender.route.route_id)
        require(previous is None,'stock_class_route_collision')
        port=stock_author_release_ports(sender)[0](base,publication).stock_author
        require(type(port) is StockNativeAuthorPort and port.route==sender.route,'stock_class_prepared_port')
        ports[sender.route.route_id]=port;senders[sender.route.route_id]=sender;by_model[sender.route.model]=sender
        return port
    class Models:
        @property
        def routes(self):return tuple(sender.route for sender in senders.values())
        def port_for_route(self,route):
            port=ports.get(route.route_id)
            return port if port is not None and port.route==route else None
    models=Models()
    def restore_selector(model,route_id):
        # A retained selector only chooses a deterministic port recipe. The
        # existing complete receipt/proof verifiers still authorize its use.
        # This never adds a row to new-admission discovery.
        if type(model) is not str or NAME.fullmatch(model) is None or 'base' not in holder:
            raise RetainedClassRouteMismatch('Retained coding-class model selector is invalid')
        sender=by_model.get(model)
        if sender is None:
            if len(cold_only)>=max_cold_restores:raise Unavailable('Unverified cold coding-class selector capacity is full')
            candidate=make_sender(model,frozenset({'author-general-coding'}),holder['clock'])
            if type(candidate) is not FooStockAuthorSender or candidate.route.route_id!=route_id:
                raise RetainedClassRouteMismatch('Retained coding-class route identity changed')
            mount(candidate,holder['base'],holder['publication']);cold_only.add(model);sender=candidate
        if sender.route.route_id!=route_id:raise RetainedClassRouteMismatch('Retained coding-class route identity changed')
        return sender
    def terminal(admission,receipt):
        if type(receipt) is not dict:return None
        sender=senders.get(receipt.get('route_id'))
        if sender is None:
            try:sender=restore_selector(receipt.get('model'),receipt.get('route_id'))
            except RetainedClassRouteMismatch:return None
        return None if sender is None else stock_author_release_ports(sender)[1](admission,receipt)
    def prepare(base,publication):
        require('publication' not in holder,'stock_class_owner_already_prepared')
        holder.update(publication=publication,base=base,clock=base.discovery.clock);clock=base.discovery.clock
        peer=mount(seed,base,publication)
        async def qualified():
            started=time.monotonic()
            if assert_class_current() is not True:
                _author_admission_diagnostic('unavailable','stock_class_not_current',started);return None
            snapshot=await read_stock_coding_class(peer,clock=clock);now=clock()
            if (type(snapshot) is not CodingClassSnapshot or snapshot.route!=peer.route
                or type(snapshot.rows) is not tuple or any(type(row) is not CodingModel for row in snapshot.rows)
                or len(snapshot.rows)>256 or len({row.model for row in snapshot.rows})!=len(snapshot.rows)
                or type(snapshot.ordinary_usage_allowed) is not bool
                or any(type(value) not in (int,float) or not isfinite(value) for value in
                    (now,snapshot.observed_at,snapshot.expires_at))):
                _author_admission_diagnostic('invalid_response','stock_snapshot_invalid',started);return None
            if not snapshot.observed_at<=now<snapshot.expires_at<=now+30:
                _author_admission_diagnostic('unavailable','stock_snapshot_stale',started);return None
            if (peer.owner_pid()!=snapshot.peer_pid
                    or peer.credential_epoch()!=peer.route.credential_epoch_sha256):
                _author_admission_diagnostic('unavailable','stock_snapshot_identity_changed',started);return None
            if assert_class_current() is not True:
                _author_admission_diagnostic('unavailable','stock_class_not_current',started);return None
            if not snapshot.ordinary_usage_allowed:
                _author_admission_diagnostic('hold','stock_usage_inactive',started);return ()
            matching=[row for row in snapshot.rows if row.qualifies()]
            _author_admission_diagnostic('empty' if not matching else 'observed',
                'stock_no_qualified_model' if not matching else 'stock_qualification_observed',started)
            # Intake is bounded by the authenticated eight-page catalogue.
            # Keep every authentic historical identity: process memory grows
            # with distinct observed models; no lifetime admission ceiling.
            for row in matching:
                if row.model not in by_model:
                    sender=make_sender(row.model,frozenset({'author-general-coding'}),clock)
                    require(type(sender) is FooStockAuthorSender and sender.route.model==row.model,'stock_class_factory_model')
                    mount(sender,base,publication)
                cold_only.discard(row.model)  # Authentic observation has its own capacity.
            return tuple(FooStockModelObservation(ports[sender.route.route_id],sender.author_adapter,
                StockAuthorMetadata(sender.route,snapshot.observed_at,snapshot.expires_at),snapshot.expires_at)
                for row in matching if row.model in by_model for sender in (by_model[row.model],))
        source=FooStockModelOwner(enrollment,qualified,terminal,capacity)
        return stock_author_model_roster_ports(source).prepare_release(base,publication)
    sender_ports=FooAuthorSenderPorts(enrollment,prepare,terminal)
    def lineage():
        from .stokowski_foo_stock_model_lineage import bind_stock_model_lineage
        if 'publication' not in holder:raise Unavailable('Stock coding-class release is not prepared')
        snapshot=PrivateStockAuthorModels(sender_ports,models.port_for_route,models.routes)
        return bind_stock_model_lineage(snapshot,holder['publication'],composition=composition)
    def workspace_selector(workspace):
        from .stokowski_trial_original import ORDINARY_FIELD,read_settlement
        record=read_settlement(holder['publication'],workspace)
        original=record.get(ORDINARY_FIELD) if type(record) is dict else None
        intent=original.get('intent') if type(original) is dict else None
        if type(intent) is not dict:
            _author_admission_diagnostic('hold','stock_retained_selector_unavailable',time.monotonic(),stage='settlement')
            raise Unavailable('Retained coding-class original is unavailable')
        restore_selector(intent.get('model'),intent.get('route_id'))
    async def read_author(stage,review):
        try:
            record=json.loads(review.author_settlement_json)
            proof=record['provider_receipt']['stock_author_proof']
            restore_selector(proof['model'],proof['route_id'])
        except (AttributeError,KeyError,TypeError,ValueError,RetainedClassRouteMismatch):return None
        return await lineage().read_author(stage,review)
    async def read_author_original(request):
        workspace_selector(request.workspace)
        return await lineage().read_author_original(request)
    def read_candidate(hint,admission):
        workspace_selector(admission.workspace)
        return lineage().read_normal_candidate(hint,admission)
    async def prepare_candidate(owner,issue,attempt,admission):
        workspace_selector(admission.workspace)
        return await lineage().prepare_candidate(owner,issue,attempt,admission)
    def restore_retained_selector(intent):
        if type(intent) is not dict:return False
        try:restore_selector(intent.get('model'),intent.get('route_id'))
        except RetainedClassRouteMismatch:return False
        return True
    from types import SimpleNamespace
    return SimpleNamespace(restore_retained_selector=restore_retained_selector,sender_ports=sender_ports,models=models,read_author=read_author,
        read_author_original=read_author_original,read_candidate=read_candidate,
        read_normal_candidate=read_candidate,prepare_candidate=prepare_candidate)
