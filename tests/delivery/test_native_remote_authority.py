"""Changed contracts of the native Cloudflare authority composition, offline."""
import asyncio
from contextlib import asynccontextmanager, contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import errno
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from uif.effect_authority import (AuthorityIdentity, ClaimFence, Completion, Lease, OriginalEffect,
                                  ReleaseReceipt, ReleaseRequest, RenewRequest, Scope, SourcePin,
                                  TerminalEffect, transition_request_sha256)
from uif.handoff_store import Hold, digest
from uif.openai_quota_admission import CodexEvidence, CodexRoute, CodexWindow
from uif.quota_handoff import LinearKey
from uif.stokowski_cloudflare.account_admission import FreeRoute
from uif.stokowski_cloudflare.client import GLM_MODEL
from uif.stokowski_cloudflare.budget import BudgetRefused
from uif.stokowski_cloudflare.managed_codex import ManagedCodexBinding, PassiveCodexEvidence
from uif.stokowski_cloudflare.native_composition import (NativeComposition, _COMMENT_SLOTS, _LinearClient,
                                                       install_sinks, load_guarded_startup,
                                                       workspace_recovery_digest)
from uif.stokowski_cloudflare.remote_authority import AccessTransport, NativeAssignment, RemoteAuthority, _origin
from uif.stokowski_cloudflare.shared_admission import NativeClaim
from uif.stokowski_cloudflare.stock_codex import (
    StockCodexBinding, StockCodexRoute, StockCodexUnresolved, _StockRPC,
)

OWNER = AuthorityIdentity('realm', 'a'*64, 'b'*64, 'native-session')
QUOTA = AuthorityIdentity('quota', 'a'*64, 'b'*64, 'quota-session')
SCOPE = Scope('repository-1', LinearKey(*(f'00000000-0000-4000-8000-{n:012d}' for n in (1,2,3))))
SOURCE = SourcePin('maldous/offmenu', 'develop', '1'*40, '2'*40, '3'*40)
GRANT = NativeAssignment(SCOPE, SOURCE, '4'*64, '5'*64, 1, ('assess', 'investigate', 'review'))
NOW = datetime(2030, 1, 11, 12, tzinfo=timezone.utc)
ROUTE = FreeRoute('c'*32, GLM_MODEL, 'fixture', '6'*64)
SECOND = replace(ROUTE, account_id='d'*32)
FENCE = ClaimFence(SCOPE,SOURCE,OWNER.session_id,1,1,'lease',OWNER.authority_id,OWNER.deployment_sha256,OWNER.policy_sha256)
RECORD = NativeClaim('OffMenu','assess',Lease(FENCE,int(NOW.timestamp())+200))
ISSUE = SCOPE.key.issue_id

class Worker:
    def __init__(self):
        self.calls = []
        self.original, self.claim, self.completion = None, None, None
        self.effects = {}
        self.transitions = {}

    def request(self, path, data=None, **options):
        self.calls.append((path, data, options))
        if path == '/v1/status':
            return dict(asdict(OWNER), stopped=False, role='native', coordinator_epoch=1,
                        lease_seconds=300, quota_issuer=asdict(QUOTA),
                        installation_sha256='3'*64, commissioned_sha256='3'*64)
        if path == '/v1/claim/read':
            return asdict(self.claim) if self.claim else None
        if path == '/v1/claim/observe':
            return self.original
        if path == '/v1/claim':
            self.claim = RECORD
            request = GRANT.claim(OWNER)
            self.original = dict(request_id=data['request_id'], request_kind=request.kind,
                         request_sha256=transition_request_sha256(request),lease=asdict(RECORD.lease))
            return self.original
        if path == '/v1/claim/attempt':
            if data['expected_attempt_id'] != self.claim.attempt_id:
                raise Hold('stale_attempt')
            self.claim = replace(self.claim, attempt_id=data['attempt_id'])
            return asdict(self.claim)
        if path == '/v1/renew':
            request = RenewRequest(OWNER,self.claim.lease,data['request_id'])
            self.claim = replace(self.claim, lease=replace(self.claim.lease, expires_at=self.claim.lease.expires_at+1))
            return dict(request_id=request.request_id,request_kind=request.kind,
                request_sha256=transition_request_sha256(request),lease=asdict(self.claim.lease))
        if path == '/v1/usage/read':
            return dict(issuer=asdict(QUOTA), receipt_sha256='7'*64,source_receipt_sha256='8'*64,
                        admission_binding_sha256='9'*64,projection=dict(route=data['route'],utc_day='2030-01-11',
                            covered_through=int(NOW.timestamp()),valid_until=int(NOW.timestamp())+200,
                            upper=1234,gap_upper=2400,completeness_verified=True,free_standard_no_fallback=True))
        if path == '/v1/startup/read':
            return dict(data,**asdict(OWNER),coordinator_epoch=1,expires_at=int(NOW.timestamp())+5)
        if path == '/v1/completion/read':
            return asdict(self.completion) if self.completion else None
        if path == '/v1/transition/original':
            if data['installation_sha256'] != '3'*64 or data['session_id'] != OWNER.session_id:
                raise Hold('fixture original realm or owner changed')
            return self.transitions.get(data['request_id'])
        if path == '/v1/release':
            req = ReleaseRequest(OWNER,self.completion,data['request_id'])
            reply = asdict(ReleaseReceipt(req.kind,req.request_id,transition_request_sha256(req),self.completion))
            self.transitions[req.request_id] = reply
            return reply
        if path == '/v1/linear/receipt':
            previous = self.effects.get(data['operation']['original_id'])
            if previous:
                if previous[0] != data['operation']:
                    raise Hold('different_original')
                return previous[1]
            return None
        if path in ('/v1/linear/comment','/v1/linear/upload'):
            result = {'receipt_sha256':'f'*64}
            if path.endswith('comment'):
                result['id'] = '10000000-0000-4000-8000-000000000001'
            else:
                result['asset_url'] = 'https://uploads.linear.app/example/one'
            self.effects[data['operation']['original_id']] = (data['operation'],result)
            return result
        if path == '/v1/original':
            return {'operation':data['operation'],'state':'terminal','terminal':{
                'operation':data['operation'],'status':'verified','receipt_sha256':'f'*64}}
        raise AssertionError(path)


def make():
    worker = Worker()
    remote = RemoteAuthority(worker,native=OWNER,quota_issuer=QUOTA,route=ROUTE,reviewer_route=SECOND,
            repository_id=SCOPE.repository_id,workspace_id=SCOPE.key.workspace_id,
            project_id=SCOPE.key.project_id,clock=lambda:NOW)
    return worker, remote


class DynamicProjectNativeClaimTest(unittest.TestCase):
    def setUp(self):
        self.project = 'Third-Fixture'
        self.scope = Scope('other-repository-id', replace(SCOPE.key,
            project_id='00000000-0000-4000-8000-000000000019'))
        self.source = replace(SOURCE, repository='example/third-fixture')
        self.record = NativeClaim(self.project, 'other-attempt', replace(RECORD.lease,
            fence=replace(FENCE, scope=self.scope, source=self.source)))
        self.grant = replace(GRANT, scope=self.scope, source=self.source, attempts=(self.record.attempt_id,))
        self.binding = {'project': self.project, 'workspace_id': self.scope.key.workspace_id,
            'project_id': self.scope.key.project_id, 'repository_id': self.scope.repository_id,
            'repository': self.source.repository}
        self.calls = []
        self.claimed = False
        self.worker = Worker()
        self.worker.request = Mock(side_effect=self.request)
        self.remote = RemoteAuthority(self.worker, native=OWNER, quota_issuer=None, route=None,
            repository_id=SCOPE.repository_id, workspace_id=SCOPE.key.workspace_id,
            project_id=SCOPE.key.project_id, clock=lambda: NOW)

    def request(self, path, value=None, **_):
        self.calls.append(path)
        if path == '/v1/project/read':
            self.assertEqual(value, {'project': self.project})
            return {'binding': dict(self.binding), 'evidence_sha256': 'e' * 64}
        if path == '/v1/status':
            return dict(asdict(OWNER), stopped=False, role='native', coordinator_epoch=1,
                lease_seconds=300, installation_sha256='3' * 64, commissioned_sha256='3' * 64)
        if path == '/v1/claim/read':
            self.assertEqual(value['project'], self.project)
            return asdict(self.record) if self.claimed else None
        if path == '/v1/claim/observe' and not self.claimed:
            return None
        if path in ('/v1/claim', '/v1/claim/observe'):
            self.assertEqual(value['scope'], asdict(self.scope))
            self.assertEqual(value['source'], asdict(self.source))
            self.claimed = True
            request = self.grant.claim(OWNER)
            return {'request_id': request.request_id, 'request_kind': request.kind,
                'request_sha256': transition_request_sha256(request), 'lease': asdict(self.record.lease)}
        if path == '/v1/renew':
            request = RenewRequest(OWNER, self.record.lease, value['request_id'])
            self.record = replace(self.record, lease=replace(self.record.lease,
                expires_at=self.record.lease.expires_at + 1))
            return {'request_id': request.request_id, 'request_kind': request.kind,
                'request_sha256': transition_request_sha256(request), 'lease': asdict(self.record.lease),
                **({'project': self.record.project, 'attempt_id': self.record.attempt_id}
                   if 'attempt_id' in value else {})}
        self.fail(path)

    def test_dynamic_claim_uses_authenticated_tuple_for_acquire_reobserve_and_renew(self):
        first = self.remote.acquire(self.grant, self.record.attempt_id, project=self.project)
        self.assertEqual(self.remote.acquire(self.grant, self.record.attempt_id, project=self.project), first)
        self.assertEqual(self.calls.count('/v1/claim'), 1)
        self.assertEqual(self.remote.renew(first), self.record)
        self.assertFalse(self.remote.verify_claim(OWNER, self.record))
        observed = self.remote.read_claim(self.project, self.record.attempt_id, True)
        self.assertTrue(self.remote.verify_claim(OWNER, observed))

    def test_atomic_current_renewal_returns_verified_claim_without_claim_read(self):
        self.claimed = True
        self.remote = RemoteAuthority(self.worker, native=OWNER, quota_issuer=None, route=None,
            repository_id=SCOPE.repository_id, workspace_id=SCOPE.key.workspace_id,
            project_id=SCOPE.key.project_id, clock=lambda: NOW, atomic_claim_renewal=True)
        before = self.record
        self.calls.clear()
        renewed = self.remote.renew(before)
        self.assertEqual(self.calls, ['/v1/renew'])
        sent = self.worker.request.call_args.args[1]
        self.assertEqual(sent['attempt_id'], before.attempt_id)
        self.assertEqual(sent['request_id'], digest({'renew': asdict(before.lease),
                                                     'attempt': before.attempt_id}))
        self.assertEqual(renewed, self.record)
        self.assertTrue(self.remote.verify_claim(OWNER, renewed))

    def test_atomic_current_renewal_rejects_a_different_returned_attempt(self):
        self.claimed = True
        self.remote = RemoteAuthority(self.worker, native=OWNER, quota_issuer=None, route=None,
            repository_id=SCOPE.repository_id, workspace_id=SCOPE.key.workspace_id,
            project_id=SCOPE.key.project_id, clock=lambda: NOW, atomic_claim_renewal=True)
        original = self.request

        def changed(path, value=None, **options):
            result = original(path, value, **options)
            if path == '/v1/renew':
                result['attempt_id'] = 'different-attempt'
            return result

        self.worker.request.side_effect = changed
        with self.assertRaisesRegex(Hold, 'authority_current_renewal_binding'):
            self.remote.renew(self.record)

    def test_wrong_project_scope_or_source_has_no_claim_side_effect(self):
        for field, value in [('project', 'different-alias'), ('repository', 'example/other'),
                ('workspace_id', 'wrong-workspace'), ('repository_id', SCOPE.repository_id),
                ('project_id', SCOPE.key.project_id)]:
            original, self.binding[field] = self.binding[field], value
            with self.subTest(field=field), self.assertRaises(Hold):
                self.remote.acquire(self.grant, self.record.attempt_id, project=self.project)
            self.binding[field] = original
        forged = replace(self.grant, scope=replace(self.scope, repository_id='wrong-repository-id'))
        with self.assertRaises(Hold):
            self.remote.acquire(forged, self.record.attempt_id, project=self.project)
        self.assertNotIn('/v1/claim', self.calls)

    def test_dynamic_project_read_uses_exact_mounted_access_transport(self):
        with patch('uif.stokowski_cloudflare.remote_authority.HTTPSConnection') as http, \
             patch('uif.stokowski_cloudflare.remote_authority.protected_record', return_value={
                 'client_id': 'fixture-id', 'client_secret': 'fixture-secret'}):
            conn = http.return_value
            reply = conn.getresponse.return_value
            reply.status = 200
            reply.getheader.return_value = 'application/json'
            reply.read.return_value = json.dumps({
                'binding': self.binding, 'evidence_sha256': 'e' * 64}).encode()
            self.remote.transport = AccessTransport('https://authority.example', '/unused')
            self.assertEqual(self.remote.project_scope(self.project, ISSUE, self.source), self.scope)
            http.assert_called_once_with('authority.example', timeout=4)
            args, kwargs = conn.request.call_args
            self.assertEqual(args, ('POST', '/v1/project/read'))
            self.assertEqual(json.loads(kwargs['body']), {'project': self.project})
            self.assertEqual(kwargs['headers']['CF-Access-Client-Id'], 'fixture-id')
            # Transport must not turn a login page / absent registry into acceptance.
            reply.status = 404
            with self.assertRaisesRegex(Hold, 'authority_http_404'):
                self.remote.project_scope(self.project, ISSUE, self.source)

    def test_dynamic_assignment_requires_managed_stock_and_never_enables_special_paths(self):
        # Assignment uses the installed sender type, not WebSocket internals.
        stock = StockCodexBinding.__new__(StockCodexBinding)
        data = {'project': self.project, 'scope_sha256': self.grant.scope_sha256,
            'source': asdict(self.source), 'reconstruction_sha256': self.grant.reconstruction_sha256,
            'attempts': [self.record.attempt_id]}
        native = NativeComposition(self.remote, '/unused', managed_codex=stock)
        native.installation = lambda: {'assignments': {ISSUE: data}, 'coordinator_epoch': 1}
        self.assertEqual(native.assignment(self.project, ISSUE, self.grant.scope_sha256), self.grant)
        self.assertIsNone(native.assignment('OffMenu', ISSUE, self.grant.scope_sha256))
        for key in ('publisher', 'source_overlays', 'fresh_assessment', 'recipient_original'):
            data[key] = {}
            self.assertIsNone(native.assignment(self.project, ISSUE, self.grant.scope_sha256))
            del data[key]
        native.managed_codex = None
        self.assertIsNone(native.assignment(self.project, ISSUE, self.grant.scope_sha256))


class ManagedCodexJournalTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.workspace = Path(workspace.name).resolve()
        (self.workspace / '.git').mkdir()
        _, self.remote = make()
        self.claim = replace(RECORD, attempt_id='investigate')
        route = CodexRoute('included-fixture', 'a' * 64, 'fixture-model', ('primary',))
        window = CodexWindow('primary', 90, 100, 0, 1, NOW + timedelta(minutes=5))
        proof = CodexEvidence(route, NOW, NOW + timedelta(seconds=90), True, True, (window,))
        evidence = PassiveCodexEvidence('fixture-signed-in-cli', proof)
        self.port = SimpleNamespace(read_passive=Mock(return_value=evidence), original_clear=Mock(return_value=True))
        self.port.dispatch_fenced = AsyncMock(side_effect=self.send)
        self.binding = ManagedCodexBinding(evidence.auth_scope_id, route, self.port)
        self.issue = SimpleNamespace(id=ISSUE)

    async def send(self, *, run_native, **_):
        return await run_native(environment={'CODEX_HOME': '/protected-fixture'})

    def composition(self, binding=None):
        native = NativeComposition(self.remote, '/unused', managed_codex=binding)
        native.installation = lambda: {'assignments': {ISSUE: {'workspace_binding': {'path': str(self.workspace)}}}}
        native._running.set((GRANT, self.claim))
        native.current = Mock(return_value=self.claim)
        return native

    async def dispatch(self, native, invoke):
        return await native.dispatch_managed_codex(issue=self.issue, attempt=object(),
            attempt_id=self.claim.attempt_id, seconds=30, model=self.binding.route.model,
            prompt_sha256='b' * 64, run_native=invoke)

    @asynccontextmanager
    async def stock_fixture(self, outcome, *, accounts=('chatgpt', 'chatgpt'), admission_seconds=30):
        try:
            from websockets.asyncio.server import unix_serve
        except ImportError:
            self.skipTest('stock Codex optional WebSocket dependency is unavailable')
        socket_path = self.workspace / 'app.sock'
        route = StockCodexRoute('fixture-model', 'fixture-user', 'pro')
        with self.assertRaises(ValueError):
            StockCodexBinding(auth_scope_id='fixture', route=route, socket_path=socket_path,
                              included_only=False)
        binding = StockCodexBinding(auth_scope_id='fixture', route=route,
                                   socket_path=socket_path, included_only=True)
        native = self.composition(binding)
        if outcome in {'delayed-terminal', 'lost-custody'}:
            native.current = NativeComposition.current.__get__(native)
            native.assignment = Mock(return_value=GRANT)
            self.remote.transport.claim = self.claim
        directory, original = native._managed_codex_original(ISSUE, self.claim.attempt_id)
        intent = directory / (original + '.codex-intent')
        receipt = directory / (original + '.codex-result')
        methods = []
        thread = '00000000-0000-4000-8000-000000000004'
        observed_accounts = iter(accounts)

        def author_final(text, *, turn_id='fixture-turn', item_id='final-message'):
            return {'method': 'item/completed', 'params': {
                'threadId': thread, 'turnId': turn_id, 'item': {
                    'id': item_id, 'type': 'agentMessage', 'phase': 'final_answer', 'text': text,
                },
            }}

        async def server(socket):
            self.assertEqual(socket.request.path, '/rpc')
            async for raw in socket:
                row = json.loads(raw)
                method = row['method']
                methods.append(method)
                params = row.get('params', {})
                if method == 'initialized':
                    continue
                if method == 'initialize':
                    self.assertFalse(params['capabilities']['experimentalApi'])
                    result = {}
                elif method == 'account/read':
                    self.assertEqual(params, {'refreshToken': False})
                    result = {'account': {'type': next(observed_accounts), 'planType': 'pro'},
                              'userId': 'fixture-user'}
                elif method == 'thread/start':
                    self.assertEqual((params['model'], params['modelProvider'], params['sandbox']),
                                     ('fixture-model', 'openai', 'read-only'))
                    self.assertIsNone(params['serviceTier'])
                    self.assertEqual(params['config'], {
                        'features.multi_agent': False,
                        'features.multi_agent_v2': False,
                        'agents.enabled': False,
                    })
                    self.assertFalse(intent.exists())
                    model = 'different-model' if outcome == 'wrong-model' else 'fixture-model'
                    provider = 'gateway' if outcome == 'wrong-provider' else 'openai'
                    result = {'thread': {'id': thread, 'ephemeral': True, 'modelProvider': provider}, 'model': model,
                              'modelProvider': 'openai', 'serviceTier': None, 'approvalPolicy': 'never',
                              'cwd': str(self.workspace), 'sandbox': {'type': 'readOnly', 'networkAccess': False}}
                else:
                    self.assertEqual(method, 'turn/start')
                    self.assertEqual(params['threadId'], thread)
                    self.assertEqual(params['model'], 'fixture-model')
                    self.assertEqual(params['serviceTierForTurn'], 'default')
                    self.assertEqual(params['input'][0]['text'], 'fixture prompt')
                    self.assertTrue(intent.exists())
                    retained = json.loads(intent.read_bytes())['route']
                    self.assertEqual((retained['kind'], retained['thread_id']), ('stock-codex', thread))
                    self.assertNotIn('user_id', retained)
                    self.assertFalse(receipt.exists())
                    if outcome == 'lost':
                        await socket.close()
                        return
                    if outcome == 'rpc-error':
                        await socket.send(json.dumps({'id': row['id'], 'error': {'code': -32600}}))
                        continue
                    changed = {
                        'rerouted': ('model/rerouted', {'fromModel': 'fixture-model', 'toModel': 'another-model',
                                                      'reason': 'highRiskCyberActivity'}),
                        'auth-recovery': ('modelProvider/authRecoveryStarted',
                                          {'provider': 'openai', 'message': 'Refreshing authentication'}),
                    }.get(outcome)
                    if changed:
                        event, fields = changed
                        await socket.send(json.dumps({'method': event, 'params': {
                            'threadId': thread, 'turnId': 'fixture-turn', **fields,
                        }}))
                    if outcome == 'account-changed':
                        await socket.send(json.dumps({'method': 'account/updated', 'params': {
                            'authMode': 'apikey', 'planType': None, 'reason': None,
                        }}))
                    result = {'turn': {'id': 'fixture-turn'}}
                if method == 'turn/start' and outcome == 'item-before-start-response':
                    await socket.send(json.dumps(author_final('authoritative early result')))
                await socket.send(json.dumps({'id': row['id'], 'result': result}))
                if method == 'turn/start':
                    if outcome == 'lost-after-start':
                        await socket.close()
                        return
                    if outcome == 'delayed-terminal':
                        await asyncio.sleep(admission_seconds + 0.05)
                    if outcome == 'lost-custody':
                        self.remote.transport.claim = None
                    if outcome == 'success':
                        await socket.send(json.dumps({'method': 'account/updated', 'params': {
                            'authMode': 'chatgpt', 'planType': 'pro', 'reason': 'workspaceRoutingReady',
                        }}))
                        await socket.send(json.dumps({'method': 'modelProvider/authRecoveryStarted', 'params': {
                            'threadId': thread, 'turnId': 'other-turn', 'provider': 'openai',
                            'message': 'Refreshing authentication',
                        }}))
                        await socket.send(json.dumps({'method': 'item/completed', 'params': {
                            'threadId': thread, 'turnId': 'fixture-turn', 'item': {
                                'type': 'agentMessage', 'phase': 'commentary', 'text': 'interim fixture text',
                            },
                        }}))
                    if outcome == 'rerouted-late':
                        await socket.send(json.dumps({'method': 'model/rerouted', 'params': {
                            'threadId': thread, 'turnId': 'fixture-turn', 'fromModel': 'fixture-model',
                            'toModel': 'another-model', 'reason': 'highRiskCyberActivity',
                        }}))
                    terminal = {'id': 'fixture-turn', 'status': 'completed', 'error': None, 'itemsView': 'summary',
                                'items': [{'id': 'final-message', 'type': 'agentMessage', 'phase': None,
                                           'text': 'exact fixture result'}]}
                    if outcome == 'exhausted':
                        terminal.update(status='failed', itemsView='notLoaded', items=[],
                                        error={'message': 'Usage limit exceeded',
                                               'codexErrorInfo': 'usageLimitExceeded'})
                    if outcome == 'untyped-failure':
                        terminal.update(status='failed', itemsView='notLoaded', items=[],
                                        error={'message': 'rate limit', 'codexErrorInfo': None})
                    if outcome in {'item-not-loaded', 'item-before-start-response', 'foreign-final',
                                   'progress-only', 'duplicate-final'}:
                        terminal.update(itemsView='notLoaded', items=[])
                    if outcome == 'item-summary-omitted':
                        terminal['items'] = []
                    if outcome in {'item-not-loaded', 'item-summary-omitted'}:
                        await socket.send(json.dumps(author_final('authoritative event result')))
                    if outcome == 'both-final-sources-agree':
                        terminal['items'][0]['text'] = 'agreed final result'
                        await socket.send(json.dumps(author_final('agreed final result')))
                    if outcome == 'summary-conflict':
                        await socket.send(json.dumps(author_final('conflicting event result')))
                    if outcome == 'foreign-final':
                        await socket.send(json.dumps(author_final('foreign result', turn_id='other-turn')))
                    if outcome == 'progress-only':
                        await socket.send(json.dumps({'method': 'item/completed', 'params': {
                            'threadId': thread, 'turnId': 'fixture-turn',
                            'item': {'id': 'plan-message', 'type': 'plan', 'text': 'not an answer'},
                        }}))
                    if outcome == 'duplicate-final':
                        await socket.send(json.dumps(author_final('one result', item_id='first-final')))
                        await socket.send(json.dumps(author_final('one result', item_id='second-final')))
                    await socket.send(json.dumps({'method': 'turn/completed',
                        'params': {'threadId': thread, 'turn': terminal}}))

        unused = AsyncMock(side_effect=AssertionError('alternate CLI runner called'))

        async def dispatch(native=native):
            return await native.dispatch_managed_codex(issue=self.issue,
                attempt=SimpleNamespace(turn_count=0), attempt_id=self.claim.attempt_id,
                seconds=admission_seconds,
                model=route.model, prompt_sha256=sha256(b'fixture prompt').hexdigest(),
                run_native=unused, prompt='fixture prompt', workspace=self.workspace,
                project_active=lambda: True)

        async with unix_serve(server, path=socket_path):
            yield binding, native, dispatch, methods, intent, receipt
        unused.assert_not_awaited()

    async def test_stock_codex_rejects_api_key_even_after_thread_preflight(self):
        async with self.stock_fixture('success', accounts=('chatgpt', 'apiKey')) as (_, _, dispatch, methods, intent, _):
            with self.assertRaisesRegex(BudgetRefused, 'before turn submission'):
                await dispatch()
            self.assertEqual(methods, ['initialize', 'initialized', 'account/read', 'thread/start', 'account/read'])
            self.assertFalse(intent.exists())

    async def test_stock_codex_rejects_different_effective_profile_before_send(self):
        for outcome in ('wrong-model', 'wrong-provider'):
            with self.subTest(outcome=outcome):
                async with self.stock_fixture(outcome) as (_, _, dispatch, methods, intent, _):
                    with self.assertRaisesRegex(BudgetRefused, 'before turn submission'):
                        await dispatch()
                    self.assertNotIn('turn/start', methods)
                    self.assertFalse(intent.exists())

    async def test_stock_codex_retains_exact_result(self):
        async with self.stock_fixture('success') as (binding, native, dispatch, methods, _, receipt):
            module = 'uif.stokowski_cloudflare.native_composition'
            unit, stage = 'stokowski-foo.service', 'stock-fixture'
            path = '/protected/remote-authority.json'
            selector = dict(schema='uif.stokowski-remote-authority/1', unit=unit,
                            stage=stage, coordinator_epoch=1, route=None)
            factory = Mock(return_value=binding)
            with (
                patch(module + '.protected_record', return_value=selector),
                patch(module + '.load_composition', return_value=native) as load,
                patch.object(native, 'startup_arguments', return_value={'fixture': True}),
            ):
                mounted, args = load_guarded_startup(path, unit, stage, managed_codex_factory=factory)
            factory.assert_called_once_with(path, unit, stage)
            load.assert_called_once_with(path, managed_codex=binding)
            self.assertIs(mounted.managed_codex, binding)
            self.assertEqual(args, {'fixture': True})
            result = await dispatch()
            self.assertEqual(result.result_text, 'exact fixture result')
            self.assertEqual(json.loads(receipt.read_bytes())['result_text'], result.result_text)
            self.assertEqual(methods.count('turn/start'), 1)

    async def test_stock_codex_buffers_authoritative_item_before_turn_start_reply(self):
        socket = AsyncMock()
        event = {'method': 'item/completed', 'params': {
            'threadId': 'thread-1', 'turnId': 'turn-1', 'item': {
                'id': 'final-1', 'type': 'agentMessage', 'phase': 'final_answer',
                'text': 'authoritative event result',
            },
        }}
        terminal = {'method': 'turn/completed', 'params': {'threadId': 'thread-1', 'turn': {
            'id': 'turn-1', 'status': 'completed', 'error': None,
            'itemsView': 'notLoaded', 'items': [],
        }}}
        noise = [{'method': 'item/completed', 'params': {
            'threadId': 'other-thread', 'turnId': f'other-turn-{index}',
            'item': {'id': f'tool-{index}', 'type': 'commandExecution', 'status': 'completed'},
        }} for index in range(33)]
        socket.recv = AsyncMock(side_effect=[*(json.dumps(row) for row in noise), json.dumps(event),
            json.dumps({'id': 1, 'result': {'turn': {'id': 'turn-1'}}}), json.dumps(terminal)])
        rpc = _StockRPC(socket, 'pro')
        started = Mock()
        final, exhausted = await rpc.turn('thread-1', 'fixture-model', 'fixture prompt',
                                          on_started=started)
        self.assertEqual((final, exhausted), ('authoritative event result', False))
        started.assert_called_once_with()
        self.assertEqual(socket.send.await_count, 1)

        reviewer_socket = AsyncMock()
        reviewer_socket.recv = AsyncMock(side_effect=[json.dumps(event),
            json.dumps({'id': 1, 'result': {'turn': {'id': 'turn-1'}}})])
        reviewer = _StockRPC(reviewer_socket, 'pro')
        await reviewer.request('turn/start', {'threadId': 'thread-1', 'outputSchema': {'type': 'object'}})
        self.assertEqual(reviewer.early_events, [])

    async def test_stock_codex_author_item_requires_matching_successful_terminal(self):
        def event(*, item_id='final-1', text='authoritative event result', turn_id='turn-1',
                  item_type='agentMessage', phase='final_answer'):
            return {'method': 'item/completed', 'params': {
                'threadId': 'thread-1', 'turnId': turn_id,
                'item': {'id': item_id, 'type': item_type, 'phase': phase, 'text': text},
            }}

        def terminal(*, status='completed', error=None, items_view='notLoaded', items=()):
            turn = {'id': 'turn-1', 'status': status, 'error': error, 'items': list(items)}
            if items_view is not None:
                turn['itemsView'] = items_view
            return {'method': 'turn/completed', 'params': {'threadId': 'thread-1', 'turn': turn}}

        async def run(events, completed):
            rpc = object.__new__(_StockRPC)
            rpc.early_events = []
            rpc.request = AsyncMock(return_value={'turn': {'id': 'turn-1'}})
            rpc.receive = AsyncMock(side_effect=[*events, completed])
            return await rpc.turn('thread-1', 'fixture-model', 'fixture prompt', on_started=Mock())

        for completed in (
                terminal(),
                terminal(items_view='summary', items=[]),
                terminal(items_view='summary', items=[{
                    'type': 'agentMessage', 'phase': 'final_answer',
                    'text': 'authoritative event result',
                }]),
                terminal(items_view='full', items=[
                    {'type': 'agentMessage', 'phase': 'commentary', 'text': 'display text'},
                    {'id': 'final-1', 'type': 'agentMessage', 'phase': 'final_answer',
                     'text': 'authoritative event result'},
                ]),
                terminal(items_view=None, items=[]),
        ):
            with self.subTest(accepted=completed['params']['turn'].get('itemsView', 'default-full')):
                self.assertEqual(await run([event()], completed),
                                 ('authoritative event result', False))

        rejected = (
            ([event(text='event result')], terminal(items_view='summary', items=[{
                'type': 'agentMessage', 'phase': 'final_answer', 'text': 'summary result',
            }])),
            ([event(text='event result')], terminal(items_view='summary', items=[{
                'type': 'agentMessage', 'phase': None, 'text': 'legacy summary result',
            }])),
            ([event(turn_id='other-turn')], terminal()),
            ([event(item_type='plan', phase=None)], terminal()),
            ([event(item_id='first'), event(item_id='second')], terminal()),
            ([event(item_id=None)], terminal()),
            ([event()], terminal(status='failed', error={'message': 'failed'})),
            ([event()], terminal(items=[{
                'id': 'final-1', 'type': 'agentMessage', 'phase': 'final_answer',
                'text': 'authoritative event result',
            }])),
            ([event()], terminal(items_view='full', items=[
                {'id': 'first', 'type': 'agentMessage', 'phase': 'final_answer', 'text': 'one'},
                {'id': 'second', 'type': 'agentMessage', 'phase': 'final_answer', 'text': 'two'},
            ])),
            ([event()], terminal(items_view='full', items=[
                {'type': 'agentMessage', 'phase': 'final_answer', 'text': 'authoritative event result'},
                {'id': 'final-1', 'type': 'agentMessage', 'phase': 'final_answer',
                 'text': 'authoritative event result'},
                {'id': 'other-final', 'type': 'agentMessage', 'phase': 'final_answer',
                 'text': 'authoritative event result'},
            ])),
            ([event()], terminal(items_view='invalid', items=[])),
        )
        for events, completed in rejected:
            with self.subTest(events=events, status=completed['params']['turn']['status']):
                with self.assertRaisesRegex(Hold, 'terminal'):
                    await run(events, completed)

    async def assert_stock_codex_author_result(self, outcome, final):
        async with self.stock_fixture(outcome) as (_, _, dispatch, methods, _, receipt):
            result = await dispatch()
            self.assertEqual(result.result_text, final)
            self.assertEqual(json.loads(receipt.read_bytes())['result_text'], final)
            self.assertEqual(methods.count('turn/start'), 1)

    async def test_stock_codex_retains_author_item_when_terminal_items_are_not_loaded(self):
        await self.assert_stock_codex_author_result('item-not-loaded', 'authoritative event result')

    async def test_stock_codex_retains_author_item_when_terminal_summary_omits_it(self):
        await self.assert_stock_codex_author_result('item-summary-omitted', 'authoritative event result')

    async def test_stock_codex_retains_author_item_received_before_the_start_response(self):
        await self.assert_stock_codex_author_result('item-before-start-response', 'authoritative early result')

    async def test_stock_codex_retains_author_item_when_both_evidence_sources_agree(self):
        await self.assert_stock_codex_author_result('both-final-sources-agree', 'agreed final result')

    async def test_stock_codex_exhaustion_cools_only_new_turns_and_keeps_original(self):
        async with self.stock_fixture('exhausted') as (binding, native, dispatch, methods, _, receipt):
            self.assertEqual((await dispatch()).status, 'failed')
            self.assertEqual(json.loads(receipt.read_bytes())['status'], 'failed')
            self.assertIsNone(binding.ready(NOW, 30, model='fixture-model'))
            self.assertIsNotNone(binding.ready(NOW + timedelta(minutes=5), 30, model='fixture-model'))
            self.assertFalse(native.managed_codex_original_clear(ISSUE, self.claim.attempt_id))
            self.assertEqual(methods.count('turn/start'), 1)

    async def test_stock_codex_receives_terminal_after_the_submission_window(self):
        real_sleep = asyncio.sleep

        async def elapse_to_renewal(delay):
            if delay == 110:
                self.remote.clock = lambda: NOW + timedelta(seconds=110)
            else:
                await real_sleep(delay)

        module = 'uif.stokowski_cloudflare.native_composition'
        with patch(module + '.asyncio', wraps=asyncio) as clocked_asyncio:
            clocked_asyncio.sleep.side_effect = elapse_to_renewal
            async with self.stock_fixture('delayed-terminal', admission_seconds=1) as (_, native, dispatch, methods, _, receipt):
                result = await asyncio.wait_for(dispatch(), 3)
                self.assertEqual(result.result_text, 'exact fixture result')
                self.assertEqual(json.loads(receipt.read_bytes())['status'], 'succeeded')
                self.assertEqual(methods.count('turn/start'), 1)
                renewed = self.remote.transport.claim
                self.assertEqual(renewed.lease.fence, self.claim.lease.fence)
                self.assertEqual(renewed.attempt_id, self.claim.attempt_id)
                self.assertGreater(renewed.lease.expires_at, self.claim.lease.expires_at)
                # The terminal is real author evidence, but the next
                # independent-review preparation must use the renewed
                # same-fence custody rather than the now-expired original.
                self.assertEqual(native._running.get(), (GRANT, renewed))

    async def test_stock_codex_terminal_evidence_cannot_settle_without_custody(self):
        async with self.stock_fixture('lost-custody') as (_, _, dispatch, methods, intent, receipt):
            with self.assertRaisesRegex(Hold, 'original_unresolved'):
                await dispatch()
            self.assertEqual(json.loads(receipt.read_bytes())['intent_sha256'],
                             sha256(intent.read_bytes()).hexdigest())
            self.assertEqual(methods.count('turn/start'), 1)

    async def test_stock_codex_unknown_turn_start_keeps_original_and_refuses_replay(self):
        for outcome in ('lost', 'rpc-error', 'untyped-failure', 'rerouted', 'rerouted-late', 'auth-recovery',
                        'account-changed', 'summary-conflict', 'foreign-final', 'progress-only',
                        'duplicate-final'):
            with self.subTest(outcome=outcome):
                async with self.stock_fixture(outcome) as (binding, _, dispatch, methods, intent, receipt):
                    with self.assertRaisesRegex(Hold, 'original_unresolved'):
                        await dispatch()
                    self.assertTrue(intent.exists())
                    self.assertFalse(receipt.exists())
                    restarted = StockCodexBinding(auth_scope_id=binding.auth_scope_id, route=binding.route,
                                                  socket_path=binding.socket_path, included_only=True)
                    _, self.remote = make()
                    with self.assertRaisesRegex(Hold, 'requires_reconciliation'):
                        await dispatch(self.composition(restarted))
                    self.assertEqual(methods.count('turn/start'), 1)
                intent.unlink()
                observation = intent.with_name(intent.name.removesuffix('.codex-intent') +
                                                '.codex-observation')
                if observation.exists():
                    observation.unlink()

    async def test_stock_codex_post_start_uncertainty_retains_only_allowlisted_observation(self):
        for outcome, reason in (('lost-after-start', 'connection-lost'), ('untyped-failure', 'unmatched-terminal')):
            with self.subTest(outcome=outcome):
                async with self.stock_fixture(outcome) as (binding, _, dispatch, methods, intent, receipt):
                    observation = intent.with_name(intent.name.removesuffix('.codex-intent') +
                                                    '.codex-observation')
                    with self.assertRaises(StockCodexUnresolved) as raised:
                        await dispatch()
                    self.assertEqual(str(raised.exception), 'authority_stock_codex_original_unresolved')
                    self.assertEqual(raised.exception.reason, reason)
                    self.assertEqual(json.loads(observation.read_bytes()), {
                        'schema': 'uif.native-codex-observation/1',
                        'intent_sha256': sha256(intent.read_bytes()).hexdigest(),
                        'reason': reason,
                    })
                    self.assertFalse(receipt.exists())
                    restarted = StockCodexBinding(auth_scope_id=binding.auth_scope_id, route=binding.route,
                                                  socket_path=binding.socket_path, included_only=True)
                    _, self.remote = make()
                    with self.assertRaisesRegex(Hold, 'requires_reconciliation'):
                        await dispatch(self.composition(restarted))
                    self.assertEqual(methods.count('turn/start'), 1)
                    intent.unlink()
                    observation.unlink()

    async def test_stock_codex_observation_write_failure_keeps_generic_hold_and_no_replay(self):
        module = 'uif.stokowski_cloudflare.native_composition'
        from uif.stokowski_cloudflare import native_composition

        for failure in (OSError('fixture disk unavailable'), Hold('fixture custody hold')):
            with self.subTest(failure=type(failure).__name__):
                async with self.stock_fixture('lost-after-start') as (binding, _, dispatch, methods, intent, receipt):
                    observation = intent.with_name(intent.name.removesuffix('.codex-intent') +
                                                    '.codex-observation')
                    retain = native_composition._retain_handoff_original

                    def fail_observation(directory, name, raw, limit):
                        if name.endswith('.codex-observation'):
                            raise failure
                        return retain(directory, name, raw, limit)

                    with patch(module + '._retain_handoff_original', side_effect=fail_observation):
                        with self.assertRaisesRegex(Hold, '^authority_stock_codex_original_unresolved$'):
                            await dispatch()
                    self.assertTrue(intent.exists())
                    self.assertFalse(observation.exists())
                    self.assertFalse(receipt.exists())
                    restarted = StockCodexBinding(auth_scope_id=binding.auth_scope_id, route=binding.route,
                                                  socket_path=binding.socket_path, included_only=True)
                    _, self.remote = make()
                    with self.assertRaisesRegex(Hold, 'requires_reconciliation'):
                        await dispatch(self.composition(restarted))
                    self.assertEqual(methods.count('turn/start'), 1)
                    intent.unlink()

    async def test_intent_precedes_spawn_and_terminal_receipt_precedes_return(self):
        native = self.composition(self.binding)
        directory, original_id = native._managed_codex_original(ISSUE, self.claim.attempt_id)
        original = directory / (original_id + '.codex-intent')
        terminal = directory / (original_id + '.codex-result')
        result = SimpleNamespace(status='succeeded', result_text='Bound fixture result')

        async def invoke(**kwargs):
            self.assertEqual(kwargs['maximum_runtime_ms'], 30_000)
            self.assertEqual(json.loads(original.read_bytes())['prompt_sha256'], 'b' * 64)
            self.assertFalse(terminal.exists())
            return result

        self.assertIs(await self.dispatch(native, invoke), result)
        self.assertEqual(json.loads(terminal.read_bytes()), {'schema': 'uif.native-codex-result/1',
            'intent_sha256': sha256(original.read_bytes()).hexdigest(),
            'status': 'succeeded', 'result_text': 'Bound fixture result'})
        self.assertFalse(self.composition().managed_codex_original_clear(ISSUE, self.claim.attempt_id))

    async def test_lost_original_blocks_after_reconstruction(self):
        native = self.composition(self.binding)
        invoke = AsyncMock(side_effect=OSError('fixture interrupted'))
        with self.assertRaises(OSError):
            await self.dispatch(native, invoke)
        resumed = self.composition(self.binding)
        self.assertFalse(resumed.managed_codex_original_clear(ISSUE, self.claim.attempt_id))
        with self.assertRaisesRegex(Hold, 'original_requires_reconciliation'):
            await self.dispatch(resumed, invoke)
        invoke.assert_awaited_once()
        self.port.dispatch_fenced.assert_awaited_once()

    async def _assert_mutated_result_held(self, field, changed_value):
        native = self.composition(self.binding)
        directory, original_id = native._managed_codex_original(ISSUE, self.claim.attempt_id)
        terminal = directory / (original_id + '.codex-result')
        result = SimpleNamespace(status='succeeded', result_text='Original fixture result')
        invoke = AsyncMock(return_value=result)

        async def mutate_after_return(**kwargs):
            outcome = await self.send(**kwargs)
            self.assertIs(outcome, result)
            self.assertEqual(json.loads(terminal.read_bytes())['result_text'], 'Original fixture result')
            setattr(outcome, field, changed_value)
            return outcome

        self.port.dispatch_fenced.side_effect = mutate_after_return
        with self.assertRaisesRegex(Hold, 'result_changed_after_retention'):
            await self.dispatch(native, invoke)
        durable = terminal.read_bytes()
        self.assertEqual(json.loads(durable)['status'], 'succeeded')
        self.assertEqual(json.loads(durable)['result_text'], 'Original fixture result')
        resumed = self.composition(self.binding)
        self.assertFalse(resumed.managed_codex_original_clear(ISSUE, self.claim.attempt_id))
        with self.assertRaisesRegex(Hold, 'original_requires_reconciliation'):
            await self.dispatch(resumed, invoke)
        self.assertEqual(terminal.read_bytes(), durable)
        invoke.assert_awaited_once()
        self.port.dispatch_fenced.assert_awaited_once()

    async def test_same_object_with_changed_status_is_held(self):
        await self._assert_mutated_result_held('status', 'failed')

    async def test_same_object_with_changed_result_text_is_held(self):
        await self._assert_mutated_result_held('result_text', 'Unretained fixture result')


class NativeRemoteTest(unittest.TestCase):
    def test_candidate_diagnostic_distinguishes_local_custody_and_missing_grant(self):
        _, remote = make()
        remote.transport = Mock()
        composition = NativeComposition(remote, '/unused')
        issue = SimpleNamespace(id=ISSUE)
        item = {'source': asdict(SOURCE), 'scope_sha256': GRANT.scope_sha256,
                'reconstruction_sha256': GRANT.reconstruction_sha256, 'attempts': list(GRANT.attempts)}
        installation = {'coordinator_epoch': 1, 'assignments': {}}
        with patch.object(composition, 'installation', return_value=installation):
            lookup = lambda: composition.observe_candidate_assignment(
                'OffMenu', issue, GRANT.scope_sha256, GRANT.attempts[0])
            self.assertEqual(lookup(), {'state': 'missing_verified_assignment'})
            remote.transport.request.assert_not_called()
            installation['assignments'][ISSUE] = item
            status = dict(asdict(OWNER), stopped=False, role='native', coordinator_epoch=1,
                          lease_seconds=30, quota_issuer=asdict(QUOTA),
                          installation_sha256='3' * 64, commissioned_sha256='3' * 64)
            remote.transport.request.side_effect = [status, Hold('issue_grant_missing')]
            self.assertEqual(lookup(), {'state': 'issue_grant_missing'})
            self.assertEqual([call.args[0] for call in remote.transport.request.call_args_list],
                             ['/v1/status', '/v1/native/assignment/read'])
            self.assertEqual(remote.transport.request.call_args.args[1],
                {'scope': asdict(SCOPE), 'source': asdict(SOURCE),
                 'reconstruction_sha256': GRANT.reconstruction_sha256,
                 'attempt_id': GRANT.attempts[0], 'expected_coordinator_epoch': 1})
            expected = dict(authority=asdict(OWNER), installation_sha256='3' * 64,
                            coordinator_epoch=1, state='unclaimed')
            remote.transport.request.side_effect = [status, expected]
            self.assertEqual(lookup(), expected)
            remote.transport.request.side_effect = [status, dict(expected, installation_sha256='e' * 64)]
            with self.assertRaisesRegex(Hold, 'authority_native_assignment_observation_binding'):
                lookup()
            remote.transport.request.side_effect = [status, Hold('authority_http_403')]
            with self.assertRaisesRegex(Hold, 'authority_http_403'):
                lookup()

    def test_optional_identity_pair_reuses_bound_native_status_only(self):
        from uif.service_identity_readback import IdentityReadbackExpectation
        from uif.service_identity_readback import IdentityReadbackUnavailable

        remote = object.__new__(RemoteAuthority)
        remote.identity, remote.quota_issuer = OWNER, QUOTA
        remote.transport = Mock()
        current = dict(asdict(OWNER), role="native", stopped=False, coordinator_epoch=1,
                       lease_seconds=30, quota_issuer=asdict(QUOTA),
                       installation_sha256="c"*64, commissioned_sha256="c"*64)
        remote.transport.request.return_value = current
        expected = IdentityReadbackExpectation("native", OWNER, 1, "c"*64, False)
        finish = remote.begin_identity_readback(expected)
        self.assertEqual(remote.transport.request.call_count, 1)
        self.assertEqual(finish(), dict(role="native", stopped=False, coordinator_epoch=1))
        self.assertEqual(remote.transport.request.call_count, 2)
        self.assertTrue(all(c.args == ("/v1/status",) for c in remote.transport.request.call_args_list))
        remote.transport.request.side_effect = Hold("redacted test sentinel")
        with self.assertRaisesRegex(IdentityReadbackUnavailable, "^same_runtime_role_read_unavailable$"):
            finish()

    def test_claim_original_fingerprint_and_attempt_cas(self):
        w,r=make()
        self.assertEqual(r.acquire(GRANT,'assess'),RECORD)
        self.assertEqual(r.acquire(GRANT,'assess'),RECORD)
        self.assertEqual(r.acquire(GRANT,'investigate').attempt_id,'investigate')
        self.assertEqual([p for p,_,_ in w.calls].count('/v1/claim'),1)
        call=next(d for p,d,_ in w.calls if p.endswith('/attempt'))
        self.assertEqual(call['expected_attempt_id'],'assess')
        self.assertNotIn('authority',next(d for p,d,_ in w.calls if p=='/v1/claim'))
        self.assertGreater(r.renew(w.claim).lease.expires_at,RECORD.lease.expires_at)

    def test_preexisting_unverified_reconstruction_and_changed_receipt_hold(self):
        w,r=make()
        w.claim=RECORD
        with self.assertRaisesRegex(Hold,'original_claim_unverified'):
            r.acquire(GRANT,'assess')
        w.claim=None
        r.acquire(GRANT,'assess')
        w.original['request_sha256']='9'*64
        with self.assertRaisesRegex(Hold,'request_binding'):
            r.acquire(GRANT,'investigate')
        self.assertFalse(any(p=='/v1/claim/attempt' for p,_,_ in w.calls))

    def test_verified_usage_per_account_and_short_deadline(self):
        _,r=make()
        c=NativeComposition(r,'/unused')
        w=c.usage(600)
        self.assertEqual(set(w.usage_snapshots),{'UIF','OffMenu'})
        self.assertEqual(w.request_not_after.timestamp(),NOW.timestamp()+90)
        c._running.set((GRANT,RECORD))
        c.current=Mock(return_value=RECORD)
        c.installation=lambda:{'assignments':{ISSUE:{'review_of':{'review':'investigate'}}}}
        self.assertEqual(set(c.usage(600).usage_snapshots),{'OffMenu'})
        c.current.return_value=replace(RECORD,attempt_id='review')
        self.assertEqual(set(c.usage(600).usage_snapshots),{'UIF'})

    def test_challenge_binds_same_request_object_and_deadline(self):
        w,r=make()
        c=NativeComposition(r,'/unused')
        c.installation=lambda:{'unit':'stokowski-foo.service','stage':'stage','coordinator_epoch':1}
        args=c.startup_arguments()
        deadline=time.monotonic_ns()+5_000_000_000
        req=('uif.stokowski.native-start/1',args['startup_binding'],deadline)
        receipt=args['startup_verifier'](req)
        self.assertIs(receipt[0],req)
        self.assertEqual(receipt[1],args['startup_binding'])
        self.assertLessEqual(receipt[3],deadline)
        self.assertGreater(receipt[3],time.monotonic_ns())
        self.assertTrue(w.calls[-1][1]['nonce'])
        with self.assertRaisesRegex(Hold,'start_challenge'):
            args['startup_verifier']((req[0],req[1],0))

    def test_idle_start_uses_only_authenticated_stopped_status_for_the_exact_installation(self):
        unit, stage = 'stokowski-foo.service', 'staged-idle'
        config = dict(schema='uif.stokowski-remote-idle/1', unit=unit, stage=stage,
                      origin='https://authority.example.test',
                      access_credential='/etc/fixture-access.json', native_identity=asdict(OWNER),
                      coordinator_epoch=1, hold_reason='free_quota_unavailable')
        target = '/protected/remote-authority.json'
        module = 'uif.stokowski_cloudflare.native_composition'
        with (
            patch(module + '.protected_record', return_value=config) as local,
            patch(module + '.AccessTransport') as make_transport,
            patch(module + '.load_composition') as normal,
        ):
            transport = make_transport.return_value
            readback = dict(asdict(OWNER), role='native', stopped=True, coordinator_epoch=1)
            transport.request.return_value = readback
            composition, args = load_guarded_startup(target, unit, stage)
            self.assertIsNone(composition)
            self.assertEqual(args['idle_reason'], config['hold_reason'])
            verify = args['startup_verifier']
            deadline = time.monotonic_ns() + 5_000_000_000
            req = ('uif.stokowski.native-start/1', args['startup_binding'], deadline)
            receipt = verify(req)
            self.assertIs(receipt[0], req)
            self.assertEqual(receipt[1:], (args['startup_binding'], 'stopped_idle', deadline))
            transport.request.assert_called_once_with('/v1/status', timeout=4)
            normal.assert_not_called()
            for drift in ({'stopped': False}, {'role': 'morgan'}, {'coordinator_epoch': 2},
                          {'policy_sha256': 'e'*64}):
                transport.request.return_value = readback | drift
                with self.assertRaisesRegex(Hold, 'idle_status_binding'):
                    verify(req)
            transport.request.reset_mock()
            with self.assertRaisesRegex(Hold, 'idle_challenge'):
                verify((req[0], req[1], 0))
            local.return_value = config | {'hold_reason': 'free_route_unavailable'}
            with self.assertRaisesRegex(Hold, 'idle_challenge'):
                verify(req)
            transport.request.assert_not_called()
            with self.assertRaisesRegex(Hold, 'idle_installation'):
                load_guarded_startup(target, unit, 'wrong-stage')
            local.return_value = {'schema': 'uif.stokowski-remote-authority/1'}
            composition, args = load_guarded_startup(target, unit, stage)
            normal.assert_called_once_with(target, managed_codex=None)
            self.assertIs(composition, normal.return_value)
            self.assertIs(args, composition.startup_arguments.return_value)

    def test_local_commissioned_startup_uses_only_pinned_unix_transport(self):
        path, unit, stage = '/protected/native.json', 'stokowski-foo.service', 'local-stage'
        pin = ('/run/uif-fixture/native.sock', 1001, 0)
        socket = dict(zip(('path', 'peer_uid', 'directory_uid'), pin, strict=True))
        config = dict(schema='uif.stokowski-local-authority/1', unit=unit, stage=stage,
                      coordinator_epoch=2, native_identity=asdict(OWNER), route=None,
                      local_socket=socket)
        module = 'uif.stokowski_cloudflare.native_composition'

        def challenge(_self, endpoint, params, *, timeout):
            self.assertEqual((endpoint, timeout), ('/v1/startup/read', 4))
            self.assertEqual((_self._unix_path.as_posix(), _self._unix_uid, _self._unix_dir_uid), pin)
            return dict(asdict(OWNER), **params, coordinator_epoch=2,
                        expires_at=int(time.time()) + 3)

        with (
            patch(module + '.protected_record', return_value=config) as read,
            patch(module + '.AccessTransport', side_effect=AssertionError('No HTTPS transport')),
            patch(module + '.UnixAuthorityTransport.request', autospec=True, side_effect=challenge) as query,
        ):
            mounted, args = load_guarded_startup(path, unit, stage, expected_local_socket=pin)
            self.assertIsNone(mounted)
            self.assertIs(args['commissioned_no_route'], True)
            request = ('uif.stokowski.native-start/1', args['startup_binding'], time.monotonic_ns() + 5_000_000_000)
            self.assertEqual(args['startup_verifier'](request)[2], 'mounted')
            query.assert_called_once()
            for changed in (config | {'local_socket': socket | {'peer_uid': True}},
                            config | {'local_socket': socket | {'directory_uid': 1001}},
                            config | {'origin': 'https://not-local.invalid'},
                            config | {'schema': 'uif.stokowski-remote-authority/1'}):
                read.return_value = changed
                with self.assertRaisesRegex(Hold, 'authority_local_start_pin'):
                    load_guarded_startup(path, unit, stage, expected_local_socket=pin)
            with self.assertRaisesRegex(Hold, 'authority_installation_changed'):
                args['startup_verifier'](request)
            query.assert_called_once()

    def test_local_dynamic_start_constructs_exact_authority_without_a_codex_binder(self):
        path, unit, stage = '/protected/native.json', 'stokowski-foo.service', 'local-dynamic'
        pin = ('/run/uif-fixture/native.sock', 1001, 0)
        config = dict(schema='uif.stokowski-local-authority/1', unit=unit, stage=stage,
            coordinator_epoch=2, native_identity=asdict(OWNER), route=None, reviewer_route=None,
            local_socket=dict(zip(('path', 'peer_uid', 'directory_uid'), pin, strict=True)),
            workspace_id=SCOPE.key.workspace_id, project_id=SCOPE.key.project_id,
            repository_id=SCOPE.repository_id, assignments={})
        module = 'uif.stokowski_cloudflare.native_composition'

        def challenge(_self, endpoint, params, *, timeout):
            self.assertEqual((endpoint, timeout), ('/v1/startup/read', 4))
            self.assertEqual((_self._unix_path.as_posix(), _self._unix_uid, _self._unix_dir_uid), pin)
            return dict(asdict(OWNER), **params, coordinator_epoch=2,
                        expires_at=int(time.time()) + 3)

        with (
            patch(module + '.protected_record', return_value=config),
            patch(module + '.AccessTransport', side_effect=AssertionError('No HTTPS transport')),
            patch(module + '.UnixAuthorityTransport.request', autospec=True, side_effect=challenge) as query,
        ):
            mounted, args = load_guarded_startup(path, unit, stage, expected_local_socket=pin,
                                                allow_local_dynamic_routing=True)
            self.assertIs(type(mounted), NativeComposition)
            self.assertIsNone(mounted.managed_codex)
            self.assertIsNone(mounted.remote.route)
            self.assertEqual(mounted.remote.routes, {})
            self.assertNotIn('commissioned_no_route', args)
            request = ('uif.stokowski.native-start/1', args['startup_binding'],
                       time.monotonic_ns() + 5_000_000_000)
            self.assertEqual(args['startup_verifier'](request)[2], 'mounted')
            query.assert_called_once()
            # The option constructs a protected local authority client only;
            # it cannot select cloud authority or remove the socket binding.
            with self.assertRaisesRegex(Hold, 'authority_local_dynamic_start_pin'):
                load_guarded_startup(path, unit, stage, allow_local_dynamic_routing=True)
            with self.assertRaisesRegex(Hold, 'authority_local_start_pin'):
                load_guarded_startup(path, unit, stage, expected_local_socket=('/wrong.sock', 1001, 0),
                                     allow_local_dynamic_routing=True)

    def test_commissioned_authority_hold_retries_only_read_and_reports_no_effects(self):
        from uif.stokowski_cloudflare import launcher
        from unittest.mock import patch
        verify = Mock(side_effect=[False, False, True])
        with patch.object(launcher, '_idle_notify') as notify, patch.object(launcher.time, 'sleep') as sleep:
            launcher.wait_for_normal_authority(verify)
        self.assertEqual(verify.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        first, last = [call.args[0] for call in notify.call_args_list]
        self.assertIn('authority_unavailable; admissions and effects closed', first)
        self.assertNotIn('READY=1', first)
        self.assertIn('checking normal admission', last)

    def test_managed_idle_reports_hold_to_supervisor_and_stops_on_sigterm(self):
        try:
            notify_socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EACCES):
                raise
            self.skipTest('sandbox forbids AF_UNIX datagram socket creation')
        with notify_socket as notify, tempfile.TemporaryDirectory() as directory:
            address = str(Path(directory) / 'notify')
            notify.bind(address)
            notify.settimeout(5)
            env = os.environ | {'NOTIFY_SOCKET': address,
                                'PYTHONPATH': str(Path(__file__).resolve().parents[2] / 'src')}
            command = [sys.executable, '-c',
                       'from uif.stokowski_cloudflare.launcher import serve_supervised_idle; '
                       'serve_supervised_idle("free_route_unavailable")']
            with subprocess.Popen(command, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) as process:
                try:
                    ready = notify.recv(512).decode()
                    self.assertEqual(ready, 'READY=1\nSTATUS=Stokowski idle: free_route_unavailable; '
                                            'admissions and effects closed')
                    self.assertIsNone(process.poll())
                    process.terminate()
                    self.assertEqual(notify.recv(512).decode(),
                                     'STOPPING=1\nSTATUS=Stokowski idle shutdown')
                    out, err = process.communicate(timeout=5)
                    self.assertEqual(process.returncode, 0, err)
                    self.assertIn('Stokowski idle shutdown', out)
                finally:
                    if process.poll() is None:
                        process.kill()

    def test_linear_reuses_verified_original_and_conflicting_content_holds(self):
        w,r=make()
        c=NativeComposition(r,'/unused')
        c.current=lambda issue:RECORD
        c._slot.set('_publish_run_report')
        c._running.set((GRANT, RECORD))
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent)
            (path / '.git').mkdir()
            c.installation = lambda: {'assignments': {ISSUE: {'workspace_binding': {'path': str(path)}}}}
            self.check_linear_receiving(c, w)

    def check_linear_receiving(self, c, w):
        self.assertTrue(c.linear('comment', ISSUE, {'body':'review'}))
        self.assertTrue(c.linear('comment', ISSUE, {'body':'review'}))
        with self.assertRaisesRegex(Hold,'different_original_payload'):
            c.linear('comment', ISSUE, {'body':'changed'})
        self.assertEqual([p for p,_,_ in w.calls].count('/v1/linear/comment'),1)
        self.assertEqual(c.upload('sum.txt','text/plain',b'abc'),'https://uploads.linear.app/example/one')
        self.assertEqual(c.upload('sum.txt','text/plain',b'abc'),'https://uploads.linear.app/example/one')
        self.assertEqual([p for p,_,_ in w.calls].count('/v1/linear/upload'),1)
        self.assertFalse(asyncio.run(_LinearClient(None,c).update_issue_state(ISSUE,'Done')))

    def test_stage_report_observation_uses_exact_original_without_sending(self):
        worker, remote = make()
        composition = NativeComposition(remote, '/unused')
        composition._slot.set('_publish_run_report')
        composition.current = lambda issue_id: RECORD
        with tempfile.TemporaryDirectory() as parent:
            path = Path(parent)
            (path / '.git').mkdir()
            composition.installation = lambda: {'assignments': {ISSUE: {'workspace_binding': {'path': str(path)}}}}
            self.assertTrue(composition.linear('comment', ISSUE, {'body': 'report'}))
        sent_op, result = next(iter(worker.effects.values()))
        worker.calls.clear()
        comment_id, terminal = composition.observe_stage_report(FENCE, 'assess', 'report')
        self.assertEqual(comment_id, result['id'])
        self.assertEqual(asdict(terminal.operation), sent_op)
        self.assertEqual(terminal.status, 'verified')
        self.assertEqual(terminal.receipt_sha256, result['receipt_sha256'])
        self.assertIsNone(composition.observe_stage_report(FENCE, 'different-attempt', 'report'))
        with self.assertRaisesRegex(Hold, 'different_original'):
            composition.observe_stage_report(FENCE, 'assess', 'report\n')
        with self.assertRaisesRegex(Hold, 'different_original'):
            composition.observe_stage_report(replace(FENCE, lease_id='different'), 'assess', 'report')
        result['receipt_sha256'] = 'a'*64
        with self.assertRaisesRegex(Hold, 'authority_linear_effect_unsettled'):
            composition.observe_stage_report(FENCE, 'assess', 'report')
        self.assertEqual({path for path, _, _ in worker.calls}, {'/v1/linear/receipt', '/v1/original'})

    def test_release_requires_original_independent_completion(self):
        w,r=make()
        self.assertIsNone(r.release_verified(RECORD.lease))
        self.assertFalse(any(p=='/v1/release' for p,_,_ in w.calls))
        w.completion=Completion(FENCE,True,'a'*64)
        self.assertEqual(r.release_verified(RECORD.lease).completion,w.completion)
        w.completion=Completion(replace(FENCE,lease_id='another'),True,'a'*64)
        with self.assertRaisesRegex(Hold,'completion_changed'):
            r.release_verified(RECORD.lease)

    def test_standing_grant_absence_is_local_and_exact(self):
        from uif.stokowski_cloudflare.remote_authority import UnixAuthorityTransport

        local = UnixAuthorityTransport('/fixture/authority.sock', peer_uid=0, directory_uid=0)
        first = '/v1/ordinary/delivery/initial-original'
        successor = '/v1/ordinary/delivery/original'
        with patch.object(local, '_connection') as connect:
            reply = connect.return_value.getresponse.return_value
            reply.status = 200
            reply.getheader.return_value = 'application/json'
            for path in (first, successor):
                reply.read.return_value = b'null'
                self.assertIsNone(local.request(path, {}, allow_absent=True))
                with self.assertRaises(Hold):
                    local.request(path, {})
                for invalid in (b'', b'null\n', b'[]', b'false', b'null{}'):
                    reply.read.return_value = invalid
                    with self.assertRaises(Hold):
                        local.request(path, {}, allow_absent=True)
                reply.read.return_value = b'{"reserved":true}'
                self.assertEqual(local.request(path, {}, allow_absent=True), {'reserved': True})
            reply.read.return_value = b'null'
            with self.assertRaises(Hold):
                local.request('/v1/grant', {}, allow_absent=True)
            with self.assertRaisesRegex(Hold, 'authority_route'):
                local.request(first + '-other', {}, allow_absent=True)
            reply.status = 404
            with self.assertRaises(Hold):
                local.request(first, {}, allow_absent=True)
        remote = AccessTransport('https://authority.example', '/unused')
        with patch.object(remote, '_connection') as connect, patch.object(remote, '_auth_headers', return_value={}):
            reply = connect.return_value.getresponse.return_value
            reply.status = 200
            reply.getheader.return_value = 'application/json'
            reply.read.return_value = b'null'
            for path in (first, successor):
                with self.assertRaises(Hold):
                    remote.request(path, {}, allow_absent=True)

    def test_stopped_author_routes_are_exact_and_unix_only(self):
        from uif.stokowski_cloudflare.remote_authority import UnixAuthorityTransport

        local = UnixAuthorityTransport('/fixture/authority.sock', peer_uid=0, directory_uid=0)
        remote = AccessTransport('https://authority.example', '/unused')
        paths = ('/v1/ordinary/delivery/stopped-author/read',
                 '/v1/ordinary/delivery/stopped-author/attest')
        with patch.object(local, '_connection') as connect, patch.object(remote, '_connection') as cloud:
            reply = connect.return_value.getresponse.return_value
            reply.status = 200
            reply.getheader.return_value = 'application/json'
            reply.read.return_value = b'{"fixture":true}'
            for path in paths:
                self.assertEqual(local.request(path, {'fixture': True}), {'fixture': True})
                self.assertEqual(connect.return_value.request.call_args.args, ('POST', path))
                with self.assertRaisesRegex(Hold, 'authority_route'):
                    remote.request(path, {'fixture': True})
                with self.assertRaisesRegex(Hold, 'authority_route'):
                    local.request(path + '-other', {'fixture': True})
            cloud.assert_not_called()

    def test_proxy_404_or_redirect_never_proves_absence(self):
        for value in ('http://example.com','https://example.com:443','https://u@example.com','https://example.com/v1'):
            with self.assertRaises(Hold):
                _origin(value)
        http=Mock()
        def reply(code, raw):
            response=Mock(status=code)
            response.getheader.return_value='application/json'
            response.read.return_value=raw
            http.return_value.getresponse.return_value=response
        with patch('uif.stokowski_cloudflare.remote_authority.HTTPSConnection',http), \
             patch('uif.stokowski_cloudflare.remote_authority.protected_record',return_value={
                'client_id':'fixture','client_secret':'fixture-value'}):
            transport=AccessTransport('https://authority.example','/unused')
            for code,obj in ((302,b'{}'),(404,b'{"error":"unknown_route"}')):
                reply(code,obj)
                with self.assertRaises(Hold):
                    transport.request('/v1/claim/read',{},allow_absent=True)
            reply(404,b'{"error":"claim_absent"}')
            self.assertIsNone(transport.request('/v1/claim/read',{},allow_absent=True))
            self.assertEqual(http.call_count,3)

    def test_usage_cooldown_preserves_valid_http_hints_without_retrying_any_request(self):
        from uif.provider_discovery import ProviderReadCooldown

        with patch('uif.stokowski_cloudflare.remote_authority.HTTPSConnection') as http, \
             patch('uif.stokowski_cloudflare.remote_authority.protected_record', return_value={
                 'client_id': 'fixture', 'client_secret': 'fixture-value'}), \
             patch('uif.stokowski_cloudflare.remote_authority.datetime') as clock:
            clock.now.return_value = datetime(2026, 11, 28, 10, tzinfo=timezone.utc)
            reply = http.return_value.getresponse.return_value
            transport = AccessTransport('https://authority.example', '/unused')
            for status, header, seconds in ((429, '600', 600),
                    (503, 'Sat, 28 Nov 2026 10:02:00 GMT', 120)):
                reply.status, reply.getheader.return_value = status, header
                with self.assertRaises(ProviderReadCooldown) as cooldown:
                    transport.request('/v1/usage/read', {})
                self.assertEqual(cooldown.exception.delay_seconds, seconds)
            reply.status, reply.getheader.return_value = 429, '1, 300'
            with self.assertRaisesRegex(Hold, 'authority_http_429'):
                transport.request('/v1/usage/read', {})
            reply.getheader.return_value = '600'
            with self.assertRaisesRegex(Hold, 'authority_http_429'):
                transport.request('/v1/send', {}, provider=True)
            self.assertEqual(http.return_value.request.call_count, 4)
            reply.read.assert_not_called()

    def test_raw_recovery_digest_detects_untracked_retained_and_index_changes(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/'.git').mkdir()
            (p/'.git/index').write_bytes(b'index')
            (p/'.stokowski').mkdir()
            (p/'.stokowski/settlement.json').write_bytes(b'{}')
            a=workspace_recovery_digest(p)
            (p/'.stokowski/settlement.json').write_bytes(b'{"original":2}')
            b=workspace_recovery_digest(p)
            (p/'untracked').write_bytes(b'extra')
            c=workspace_recovery_digest(p)
            (p/'.git/index').write_bytes(b'another-index')
            self.assertEqual(len({a,b,c,workspace_recovery_digest(p)}),4)

    def test_release_lookup_failure_never_transmits_or_claims_success(self):
        from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable
        for failure in (AuthorityUnavailable('original lookup transport failed'), Hold('original lookup refused')):
            worker, remote = make()
            worker.completion = Completion(FENCE, True, 'a'*64)
            transport = worker.request
            def request(path, body=None, **options):
                if path == '/v1/transition/original':
                    raise failure
                return transport(path, body, **options)
            worker.request = request
            with self.subTest(failure=type(failure).__name__), self.assertRaises(type(failure)):
                remote.release_verified(RECORD.lease)
            self.assertFalse(any(path == '/v1/release' for path, _, _ in worker.calls))

    def test_release_lookup_rejects_mismatched_and_foreign_receipts_before_send(self):
        for field in ('request_kind', 'request_id', 'request_sha256', 'completion'):
            worker, remote = make()
            completion = worker.completion = Completion(FENCE, True, 'a'*64)
            request = ReleaseRequest(OWNER, completion, digest({'release':asdict(completion)}))
            receipt = asdict(ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request), completion))
            receipt[field] = (asdict(Completion(replace(FENCE, owner_session='foreign-session'), True, 'a'*64))
                              if field == 'completion' else 'f'*64)
            worker.transitions[request.request_id] = receipt
            with self.subTest(field=field), self.assertRaises(Hold):
                remote.release_verified(RECORD.lease)
            self.assertFalse(any(path == '/v1/release' for path, _, _ in worker.calls))

    def test_release_original_under_stop_is_read_only_and_false_completion_stays_exact(self):
        worker, remote = make()
        completion = worker.completion = Completion(FENCE, False, 'a'*64)
        request = ReleaseRequest(OWNER, completion, digest({'release':asdict(completion)}))
        exact = asdict(ReleaseReceipt(request.kind, request.request_id, transition_request_sha256(request), completion))
        worker.transitions[request.request_id] = exact
        transport = worker.request
        def stopped(path, body=None, **options):
            result = transport(path, body, **options)
            if path == '/v1/status':
                result.update(stopped=True, coordinator_epoch=2)
            return result
        worker.request = stopped
        self.assertEqual(asdict(remote.release_verified(RECORD.lease)), exact)
        self.assertFalse(any(path == '/v1/release' for path, _, _ in worker.calls))
        lookup = next(body for path, body, _ in worker.calls if path == '/v1/transition/original')
        self.assertEqual(lookup, {'installation_sha256':'3'*64, 'session_id':OWNER.session_id,
                                  'request_id':request.request_id})

    def test_release_first_absence_keeps_worker_eligibility_and_false_completion(self):
        worker, remote = make()
        worker.completion = Completion(FENCE, False, 'a'*64)
        transport = worker.request
        def stopped(path, body=None, **options):
            result = transport(path, body, **options)
            if path == '/v1/status':
                result.update(stopped=True, coordinator_epoch=2)
            return result
        worker.request = stopped
        self.assertEqual(remote.release_verified(RECORD.lease).completion, worker.completion)
        paths = [path for path, _, _ in worker.calls]
        self.assertLess(paths.index('/v1/transition/original'), paths.index('/v1/release'))
        self.assertEqual(paths.count('/v1/release'), 1)
        self.assertFalse(any(path.startswith('/v1/linear') or path == '/v1/send' for path in paths))

    def test_release_lookup_requires_commissioned_same_authority_realm(self):
        for change in ('realm', 'authority'):
            worker, remote = make()
            worker.completion = Completion(FENCE, True, 'a'*64)
            transport = worker.request
            def status(path, body=None, **options):
                result = transport(path, body, **options)
                if path == '/v1/status':
                    if change == 'realm': result['commissioned_sha256'] = '4'*64
                    else: result['session_id'] = 'foreign-session'
                return result
            worker.request = status
            with self.subTest(change=change), self.assertRaises(Hold):
                remote.release_verified(RECORD.lease)
            self.assertFalse(any(path in ('/v1/release', '/v1/transition/original') for path, _, _ in worker.calls))


class RealCheckoutTest(unittest.TestCase):
    def setUp(self):
        import subprocess
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'UIF-1'
        self.path.mkdir(mode=0o700)
        def git(*args):
            return subprocess.check_output(['git', '-C', str(self.path), *args], text=True,
                                           stderr=subprocess.DEVNULL).strip()
        self.git = git
        git('init', '-b', 'develop')
        git('config','user.email','fixture@example.invalid')
        git('config','user.name','Fixture')
        git('remote','add','origin','https://github.com/maldous/offmenu.git')
        (self.path/'guide.md').write_text('original\n')
        git('add','guide.md')
        git('commit','-m','fixture original')
        self.base = git('rev-parse','HEAD')
        self.grant = replace(GRANT, source=SourcePin('maldous/offmenu','develop',self.base,self.base,
                                                    git('rev-parse','HEAD^{tree}')))
        self.worker, self.r=make()
        self.c=NativeComposition(self.r,'/unused')
        self.issue=SimpleNamespace(id=ISSUE,identifier=self.path.name)
        self.owner=SimpleNamespace(project_name='OffMenu',running={},
                    cfg=SimpleNamespace(workspace=SimpleNamespace(resolved_root=lambda:self.path.parent)))
        st=self.path.stat()
        self.item={'workspace_binding':{'path':str(self.path),'device':st.st_dev,'inode':st.st_ino,
                    'original_claim_id':self.grant.claim(OWNER).request_id},
                    'git_config_sha256':sha256((self.path/'.git/config').read_bytes()).hexdigest(),
                    'prepared_tree_sha256':workspace_recovery_digest(self.path),
                    'publisher':'offmenu-cloud','publisher_target':{'repository':'maldous/offmenu','base':'develop'}}
        self.c.installation=lambda:{'assignments':{ISSUE:self.item},'workspace_root':str(self.path.parent)}

    def test_clean_workspace_observation_matches_runtime_without_issuing_authority(self):
        from uif.stokowski_cloudflare.native_composition import observe_clean_assignment_workspace

        path, source = self.path, self.grant.source
        config = self.item['git_config_sha256']
        before = workspace_recovery_digest(path)
        observed = observe_clean_assignment_workspace(path, source, config)
        self.assertEqual(observed, {**{k: self.item['workspace_binding'][k]
                                      for k in ('path', 'device', 'inode')},
            'git_config_sha256': config, 'prepared_tree_sha256': before})
        self.assertEqual(workspace_recovery_digest(path), before)
        self.assertEqual(self.worker.calls, [])
        with self.assertRaisesRegex(Hold, 'private_git_config'):
            observe_clean_assignment_workspace(path, source, 'e'*64)
        (path / 'unexpected').write_text('unexpected')
        with self.assertRaisesRegex(Hold, 'dirty_workspace'):
            observe_clean_assignment_workspace(path, source, config)
        (path / 'unexpected').unlink()
        self.git('update-index', '--assume-unchanged', 'guide.md')
        (path / 'guide.md').write_text('hidden mutation')
        with self.assertRaisesRegex(Hold, 'source_tree_bytes'):
            observe_clean_assignment_workspace(path, source, config)

    def test_workspace_observation_rejects_config_drift_and_ignores_ambient_git(self):
        from uif.stokowski_cloudflare import native_composition as module

        path, source = self.path, self.grant.source
        config = self.item['git_config_sha256']
        with patch.dict(os.environ, {'GIT_DIR': '/nonexistent', 'GIT_WORK_TREE': '/nonexistent'}):
            observed = module.observe_clean_assignment_workspace(path, source, config)
        self.assertEqual(observed['git_config_sha256'], config)

        real_inventory = module.workspace_recovery_digest
        def observe_then_mutate(candidate):
            result = real_inventory(candidate)
            with (candidate / '.git/config').open('a') as out:
                out.write('# changed between checks\n')
            return result

        with patch.object(module, 'workspace_recovery_digest', side_effect=observe_then_mutate):
            with self.assertRaisesRegex(Hold, 'private_git_config'):
                module.observe_clean_assignment_workspace(path, source, config)

    def test_clean_raw_tree_and_hidden_tracked_change(self):
        self.c.verify_workspace(self.owner,self.issue,self.grant)
        self.c._first_workspace(self.path,self.grant,None)
        self.git('update-index','--assume-unchanged','guide.md')
        (self.path/'guide.md').write_text('untracked-by-status\n')
        self.assertEqual(self.git('status','--porcelain'),'')
        with self.assertRaisesRegex(Hold,'tree_bytes'):
            self.c._first_workspace(self.path,self.grant,None)

    def test_author_baseline_review_child_and_single_commit_publisher_handoff(self):
        self.git('switch','-c','review-fixture')
        (self.path/'guide.md').write_text('reviewed\n')
        self.git('add','guide.md')
        self.git('commit','-m','reviewed candidate')
        head=self.git('rev-parse','HEAD')
        tree=self.git('rev-parse','HEAD^{tree}')
        with self.assertRaisesRegex(Hold,'source_changed'):
            self.c.verify_workspace(self.owner,self.issue,self.grant)
        self.c.verify_workspace(self.owner,self.issue,self.grant,review_postimage=(head,tree,'review-fixture'))
        claim=NativeClaim('OffMenu','review',Lease(replace(FENCE,source=self.grant.source),RECORD.lease.expires_at))
        self.c._running.set((self.grant,claim))
        self.c.current=lambda _:claim
        accepted={'binding':{'repo':'maldous/offmenu','base':'develop','kind':'git','scope_sha256':self.grant.scope_sha256,
                         'issue_id':ISSUE,'candidate':head,'branch':'review-fixture'},
                  'accepted_review':{'original':'accepted example'}}
        self.c.assignment = lambda *args: self.grant
        self.worker.claim = claim
        original = self.c.publisher_handoff(self.path, self.issue, accepted)
        receipt = original.path
        observed = self.c.observe_owner_candidate(self.path, self.issue, head, original)
        self.assertEqual(observed.raw, receipt.read_bytes())
        self.assertFalse(observed.raw.endswith(b'\n'))
        self.assertEqual(observed.handoff_sha256, sha256(observed.raw).hexdigest())
        self.assertEqual(observed.fence, claim.lease.fence)
        self.assertEqual([path for path, _, _ in self.worker.calls], ['/v1/status', '/v1/claim/read'])
        self.worker.claim = replace(claim, lease=replace(claim.lease,
            fence=replace(claim.lease.fence, generation=2)))
        with self.assertRaisesRegex(Hold, 'original_lease_changed'):
            self.c.observe_owner_candidate(self.path, self.issue, head, original)
        self.worker.claim = claim
        receipt.write_bytes(observed.raw + b' ')
        with self.assertRaisesRegex(Hold, 'receipt_bytes_changed'):
            self.c.observe_owner_candidate(self.path, self.issue, head, original)
        receipt.write_bytes(observed.raw)
        import json
        data=json.loads(receipt.read_text())
        self.assertEqual((data['parent'],data['tree']),(self.base,tree))
        bundle=receipt.parent / data['bundle']
        self.assertEqual(sha256(bundle.read_bytes()).hexdigest(),data['bundle_sha256'])
        self.assertIn(head,self.git('bundle','list-heads',str(bundle)))
        self.assertEqual(self.git('branch','--show-current'),'review-fixture')

    def test_real_git_handoff_uses_one_bounded_digest_for_note_and_outcome(self):
        self.git('switch', '-c', 'digest-fixture')
        (self.path/'guide.md').write_text('reviewed candidate\n')
        self.git('add', 'guide.md')
        self.git('commit', '-m', 'retained candidate')
        head = self.git('rev-parse', 'HEAD')
        claim = NativeClaim('OffMenu', 'review',
            Lease(replace(FENCE, source=self.grant.source), RECORD.lease.expires_at))
        self.c.current = lambda _: claim
        self.c._running.set((self.grant, claim))
        accepted = {'binding': {'repo': 'maldous/offmenu', 'base': 'develop', 'kind': 'git',
                    'scope_sha256': self.grant.scope_sha256, 'issue_id': ISSUE,
                    'candidate': head, 'branch': 'digest-fixture'},
                    'accepted_review': {'original': 'accepted fixture'}}
        note = Mock(return_value=True)
        self.c.linear = note  # Existing receipt/fence pathway tested separately.
        result = asyncio.run(self.c.send_handoff(self.path, self.issue, accepted))
        receipt = self.path/'.git/uif-owner-handoffs'/(head + '.json')
        self.assertEqual(result, sha256(receipt.read_bytes()).hexdigest())
        self.assertIn('SHA-256 ' + result, note.call_args.args[2]['body'])
        self.assertRegex(result, '^[a-f0-9]{64}$')
        receipt.chmod(0o644)
        note.reset_mock()
        with self.assertRaisesRegex(Hold, 'receipt_custody'):
            asyncio.run(self.c.send_handoff(self.path, self.issue, accepted))
        note.assert_not_called()
        receipt.chmod(0o600)
        producer = self.c.publisher_handoff

        def replace_original(*args):
            original = producer(*args)
            alternate = receipt.with_suffix('.replacement')
            alternate.write_bytes(b'different same-owner regular bytes')
            alternate.chmod(0o600)
            alternate.replace(receipt)
            return original
        self.c.publisher_handoff = replace_original
        with self.assertRaisesRegex(Hold, 'handoff_bytes_changed'):
            asyncio.run(self.c.send_handoff(self.path, self.issue, accepted))
        note.assert_not_called()

        self.c.publisher_handoff = producer
        receipt.write_bytes(b'x' * (2 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(Hold, 'receipt_custody'):
            asyncio.run(self.c.send_handoff(self.path, self.issue, accepted))
        note.assert_not_called()

        self.c.publisher_handoff = lambda *args: receipt
        with self.assertRaisesRegex(Hold, 'receipt_target'):
            asyncio.run(self.c.send_handoff(self.path, self.issue, accepted))
        note.assert_not_called()

    def test_cold_original_review_settlement_uses_verified_git_child(self):
        self.git('switch', '-c', 'review-recovery')
        (self.path / 'guide.md').write_text('previously reviewed candidate\n')
        self.git('add', 'guide.md')
        self.git('commit', '-m', 'original review candidate')
        reviewer = 'review'
        receipt = {'issue_id': ISSUE, 'kind': 'git', 'state': 'independent-review', 'run': 1,
                   'scope_sha256': self.grant.scope_sha256, 'candidate': self.git('rev-parse', 'HEAD'),
                   'branch': 'review-recovery'}
        (self.path / '.stokowski').mkdir()
        (self.path / '.stokowski/review-binding.json').write_text(json.dumps(receipt))
        self.item['recovered_tree_sha256'] = workspace_recovery_digest(self.path)
        self.item['review_of'] = {reviewer: 'investigate'}
        claim = NativeClaim('OffMenu', reviewer, Lease(replace(FENCE, source=self.grant.source),
                                                       RECORD.lease.expires_at))
        candidate = {'issue_id': ISSUE, 'source': asdict(self.grant.source),
                     'scope_sha256': self.grant.scope_sha256, 'candidate_tree': self.git('rev-parse', 'HEAD^{tree}')}
        self.c.assignment = lambda *args: self.grant
        self.r.read_claim = lambda *args: claim
        self.r.original_lease = lambda *args: claim.lease
        self.r.transport.request = Mock(return_value={'fence': asdict(claim.lease.fence),
                        'candidate': candidate, 'candidate_sha256': digest(candidate)})
        attempt = SimpleNamespace(session_id=reviewer, state_name='independent-review',
                    settlement_record=dict(receipt, session_id=reviewer))
        self.owner.running = {ISSUE: attempt}
        self.owner._issue_state_runs = {ISSUE: 1}
        with self.c.settlement_context(self.owner, self.issue, attempt) as binding:
            self.assertEqual(binding, (self.grant, claim))
        self.r.transport.request.assert_called_once_with('/v1/review/read', {
            'current': asdict(claim.lease), 'author_attempt_id': 'investigate', 'review_attempt_id': reviewer})
        (self.path / 'guide.md').write_text('unrecognized postimage\n')
        with self.assertRaisesRegex(Hold, 'dirty_workspace_needs_original_reconstruction'):
            with self.c.settlement_context(self.owner, self.issue, attempt):
                self.fail('A modified candidate is unavailable for original settlement')

    def test_marked_assess_settlement_keeps_original_claim_for_investigation(self):
        from uif.stokowski_cloudflare.intake import intake_stages

        issue = SimpleNamespace(**vars(self.issue), title='Example', description='Bound work')
        stages = intake_stages({}, 'OffMenu', issue, self.grant.scope_sha256, 1)
        previous = stages['assess']['attempt']
        successor = stages['investigate']['attempt']
        grant = replace(self.grant, attempts=(previous, successor))
        request = grant.claim(OWNER)
        self.c.assignment = lambda *args: grant
        self.item['workspace_binding']['original_claim_id'] = request.request_id
        self.item['fresh_assessment'] = {'attempt_id': previous, 'first_intent_sha256': 'e' * 64}
        lease = replace(RECORD.lease, fence=replace(FENCE, source=grant.source))
        claim = NativeClaim('OffMenu', previous, lease)
        self.worker.claim = claim
        self.worker.original = {'request_id': request.request_id, 'request_kind': request.kind,
                                'request_sha256': transition_request_sha256(request), 'lease': asdict(lease)}

        class Native:
            async def _resume_settlement(owner, issue, attempt):
                attempt.settlement_record['phase'] = 'complete'
                return True

            def _settlement_path(owner, issue):
                return self.path

        for name in (*_COMMENT_SLOTS, '_reconcile'):
            setattr(Native, name, AsyncMock())
        install_sinks(SimpleNamespace(publication_mod=SimpleNamespace(), Orchestrator=Native, LinearClient=object, logger=Mock()), self.c)
        native = Native()
        native.project_name, native.cfg = self.owner.project_name, self.owner.cfg
        native._issue_state_runs = {ISSUE: 1}
        record = {'issue_id': ISSUE, 'run': 1, 'state': 'assess', 'session_id': previous,
                  'scope_sha256': grant.scope_sha256, 'report_posted': True, 'event': 'complete',
                  'target': 'investigate', 'phase': 'transition'}
        attempt = SimpleNamespace(state_name='assess', session_id=previous, settlement_record=record)
        native.running = {ISSUE: attempt}
        self.c._seen_fences[ISSUE] = lease.fence
        self.c._running.set((grant, claim))
        before = record.copy()
        self.assertFalse(asyncio.run(native._resume_settlement(issue, attempt)))
        self.assertEqual(record, before)
        record.update(phase='report-unknown', expected_report_body='exact original body')
        before = record.copy()
        with patch.object(self.c, 'observe_stage_report', return_value=('comment', object())) as observe:
            self.assertFalse(asyncio.run(native._resume_settlement(issue, attempt)))
        observe.assert_called_once_with(lease.fence, previous, 'exact original body')
        self.assertEqual(record, before)
        record['phase'] = 'complete'  # Previously settled native original.
        self.assertTrue(asyncio.run(native._resume_settlement(issue, attempt)))
        self.c._running.set(None)

        with self.assertRaisesRegex(Hold, 'marked_successor_first_entry_required'):
            with self.c.bind_dispatch(native, issue, grant.scope_sha256, stages['investigate'], stage='investigate'):
                self.fail('The generic binding must not consume a marked successor')
        paths = [path for path, _, _ in self.worker.calls]
        self.assertFalse(set(paths) & {'/v1/claim/attempt', '/v1/claim', '/v1/completion/read', '/v1/release'})

    def test_completed_native_callback_preserves_success_after_receiving_failure(self):
        class Native:
            async def _reconcile(self):
                order.append('native')
                return None

            async def _resume_settlement(self, issue, attempt):
                attempt.settlement_record['phase'] = 'complete'
                return True

            def _settlement_path(self, issue):
                return self.path

            def _states_for(self, issue):
                return {'publish': SimpleNamespace(publication='target')}

            def _delivery_authority(self, destination):
                return {'role': 'publish'}

            async def _accepted_publication(self, *args):
                return {'binding': {'kind': 'git'}}

        for name in _COMMENT_SLOTS:
            setattr(Native, name, AsyncMock())
        native = Native()
        native.path = self.path
        @contextmanager
        def current(*args):
            yield self.grant, RECORD
        self.c.settlement_context = current
        self.c.requires_publisher = Mock(return_value=True)
        self.c.send_handoff = AsyncMock(side_effect=Hold('receipt_not_yet_available'))
        self.c.record_settled = Mock()
        module = SimpleNamespace(publication_mod=SimpleNamespace(), Orchestrator=Native, LinearClient=object, logger=Mock())
        install_sinks(module, self.c)
        order = []
        async def receive(_):
            order.append('handoff')
        def late(_):
            order.append('release')
        self.c.receive_pending = receive
        self.c.receive_late_completions = late
        self.assertIsNone(asyncio.run(native._reconcile()))
        self.assertEqual(order, ['handoff', 'release', 'native'])
        order.clear()
        async def failed_receive(_):
            order.append('handoff')
            raise Hold('held handoff channel')
        self.c.receive_pending = failed_receive
        self.assertIsNone(asyncio.run(native._reconcile()))
        self.assertEqual(order, ['handoff', 'release', 'native'])
        module.logger.warning.assert_called_once_with('Native shared handoff observation unavailable')
        attempt = SimpleNamespace(state_name='independent-review',
                                  settlement_record={'phase': 'original', 'target': 'publish', 'run': 1})
        self.assertIs(asyncio.run(native._resume_settlement(self.issue, attempt)), True)
        self.assertEqual(attempt.settlement_record['phase'], 'complete')
        self.c.send_handoff.assert_awaited_once()
        self.c.record_settled.assert_not_called()

    def test_retained_completions_isolate_each_issues_custody_and_grant(self):
        candidate = self.path.resolve()
        first, second = 'earlier', 'later'
        assignment = {'scope_sha256': 'fixture', 'workspace_binding': {'path': str(candidate)}}
        config = {'workspace_root': str(candidate.parent), 'assignments': {
            first: assignment, second: assignment}}
        native = SimpleNamespace(project_name='OffMenu', running={})
        with patch.object(self.c, 'installation', return_value=config), \
                patch.object(self.c, 'assignment', side_effect=[Hold('held grant'), self.grant]), \
                patch.object(self.c, 'try_release') as release:
            self.c.receive_late_completions(native)
            release.assert_called_once_with(self.grant, candidate)
        config['assignments'][first] = dict(assignment, workspace_binding={
            'path': str(candidate.parent.parent / 'foreign')})
        with patch.object(self.c, 'installation', return_value=config), \
                patch.object(self.c, 'assignment', return_value=self.grant), \
                patch.object(self.c, 'try_release') as release:
            self.c.receive_late_completions(native)
            release.assert_called_once_with(self.grant, candidate)

    def test_cold_receiving_rejoins_original_and_requires_real_publisher_outcome(self):
        grant = self.grant
        claim = NativeClaim('OffMenu', 'review', Lease(replace(FENCE, source=grant.source), RECORD.lease.expires_at))
        self.item['review_of'] = {'review':'investigate'}
        self.item['scope_sha256'] = grant.scope_sha256
        self.c.assignment = lambda *args: grant
        self.c._running.set(None)
        self.r.read_claim = lambda *args: claim
        self.r.original_lease = lambda *args: claim.lease
        candidate = {'source':asdict(grant.source), 'issue_id':ISSUE, 'scope_sha256':grant.scope_sha256}
        fake = {'candidate':candidate,'candidate_sha256':digest(candidate),'fence':asdict(claim.lease.fence)}
        outcome = {}
        def receiver(path, data, **kwargs):
            if path == '/v1/review/read':
                return fake
            if path == '/v1/completion/read':
                return asdict(Completion(claim.lease.fence, True, digest(outcome))) if outcome else None
            raise AssertionError(path)
        self.r.transport.request = receiver
        native = self.owner
        native._issue_state_runs = {ISSUE:1}
        native.cfg.tracker = SimpleNamespace(project_slug='offmenu')
        native._ensure_linear_client = lambda: SimpleNamespace(fetch_issue=AsyncMock(return_value=self.issue))
        native._accepted_publication = AsyncMock(return_value={'binding':{'kind':'git'}})
        native._delivery_authority = lambda name: {'role':'publish'}
        exported = self.path / '.git/owner.fixture'
        exported.write_bytes(b'exact accepted candidate fixture')
        self.c.send_handoff = AsyncMock(side_effect=[Hold('receiver_unavailable'),sha256(exported.read_bytes()).hexdigest(), sha256(exported.read_bytes()).hexdigest()])
        self.c.record_settled = Mock()
        self.c.prepare_handoff(self.path, grant, claim, {'run':1}, 'publish')
        original = self.path / '.git/uif-original-effects' / (grant.claim(OWNER).request_id + '.receiving')
        self.assertTrue(original.is_file())
        asyncio.run(self.c.receive_pending(native))
        self.c.record_settled.assert_not_called()
        self.c._receiving_after.clear()
        asyncio.run(self.c.receive_pending(native))
        # A successful export still lacks the actual sole publisher's receipt.
        self.c.record_settled.assert_not_called()
        h = sha256(exported.read_bytes()).hexdigest()
        outcome.update(schema='uif.offmenu-publisher-outcome/1', publisher='offmenu-cloud',
                       handoff_sha256=h, fence=asdict(claim.lease.fence), publication_original_id='publisher-fixture',
                       repository=grant.source.repository, base=grant.source.branch, publication_receipt_sha256='e'*64)
        self.item['publisher_outcomes'] = {h:outcome}
        self.c._receiving_after.clear()
        asyncio.run(self.c.receive_pending(native))
        self.c.record_settled.assert_called_once_with(grant,claim,self.path)
        self.assertTrue(original.with_suffix('.received').is_file())
        self.assertIsNone(self.c._running.get())

        # Crash window: .received is durable but the original callback never
        # reaches the .settled write. A fresh composition must not re-present.
        received = original.with_suffix('.received')
        before = received.read_bytes()
        restarted = NativeComposition(self.r, '/unread-fixture')
        restarted.installation = self.c.installation
        restarted.assignment = lambda *a: grant
        restarted.send_handoff = AsyncMock(side_effect=AssertionError('must not re-present'))
        self.r.release_verified = Mock(return_value=None)
        received.write_bytes(before + b' ')
        asyncio.run(restarted.receive_pending(native))
        self.assertFalse(original.with_suffix('.settled').exists())
        self.r.release_verified.assert_not_called()
        received.write_bytes(before)
        restarted._receiving_after.clear()
        stale = replace(claim, lease=replace(claim.lease, fence=replace(claim.lease.fence,
                                                                      generation=claim.lease.fence.generation + 1)))
        self.r.read_claim = lambda *a: stale
        intent_before = original.read_bytes()
        asyncio.run(restarted.receive_pending(native))
        self.assertFalse(original.with_suffix('.settled').exists())
        self.assertEqual((original.read_bytes(), received.read_bytes()), (intent_before, before))
        self.r.release_verified.assert_not_called()
        self.r.read_claim = lambda *a: claim
        restarted._receiving_after.clear()
        asyncio.run(restarted.receive_pending(native))
        self.assertEqual((original.read_bytes(), received.read_bytes()), (intent_before, before))
        settled = original.with_suffix('.settled')
        retained_settlement = settled.read_bytes()
        restarted.send_handoff.assert_not_called()
        reconstructed = NativeComposition(self.r, '/unread-fixture')
        reconstructed.installation = self.c.installation
        reconstructed.assignment = lambda *a: grant
        reconstructed.send_handoff = restarted.send_handoff
        asyncio.run(reconstructed.reconcile_originals(native, Mock()))
        self.assertEqual(settled.read_bytes(), retained_settlement)
        reconstructed.send_handoff.assert_not_called()
        # Neither observation found a terminal release receipt; the later
        # tick may only reconcile the same original lease, never re-export.
        from unittest.mock import call
        self.assertEqual(self.r.release_verified.call_args_list, [call(claim.lease)] * 2)

    def test_cold_late_release_rejects_untrusted_publisher_receipts(self):
        from uif.handoff_store import wire

        request = self.grant.claim(OWNER)
        lease = replace(RECORD.lease, fence=replace(FENCE, source=self.grant.source))
        self.worker.original = dict(request_id=request.request_id, request_kind=request.kind,
            request_sha256=transition_request_sha256(request), lease=asdict(lease))
        self.worker.completion = Completion(lease.fence, True, 'a'*64)
        self.item.update(source_overlays={'fixture': True}, scope_sha256=self.grant.scope_sha256)
        self.c.assignment = lambda *args: self.grant
        self.c.prepare_handoff(self.path, self.grant,
            NativeClaim('OffMenu', self.grant.attempts[0], lease), {'run':1}, 'publish')
        journal = self.path / '.git/uif-original-effects'
        pending = journal / (request.request_id + '.receiving')
        received, settled = pending.with_suffix('.received'), pending.with_suffix('.settled')
        settled.write_bytes(wire(asdict(lease)))
        settled.chmod(0o600)
        original = pending.read_bytes()
        foreign = json.loads(original)
        cases = {'malformed': b'{', 'noncanonical': original + b' ', 'oversized': b'x'*8193,
                 'different_receipt': wire(dict(foreign, run=2))}
        for field, value in (('issue_id', 'foreign'), ('scope_sha256', 'f'*64),
                             ('attempt_id', 'foreign'), ('fence', asdict(replace(lease.fence, generation=2)))):
            changed = dict(foreign, **{field: value})
            cases[field] = wire(changed)
        for case in (*cases, 'symlink', 'hardlink', 'public', 'missing_intent'):
            with self.subTest(case=case):
                pending.write_bytes(original)
                pending.chmod(0o600)
                raw = cases.get(case, original)
                # Matching foreign intent and receipt must still fail their binding.
                if case in ('issue_id', 'scope_sha256', 'attempt_id', 'fence'):
                    pending.write_bytes(raw)
                if case == 'symlink':
                    received.symlink_to(pending)
                elif case == 'hardlink':
                    received.hardlink_to(pending)
                else:
                    received.write_bytes(raw)
                    received.chmod(0o644 if case == 'public' else 0o600)
                if case == 'missing_intent':
                    pending.unlink()
                restarted = NativeComposition(self.r, '/unused')
                restarted.installation = self.c.installation
                restarted.assignment = self.c.assignment
                with patch.object(self.r, 'release_verified', return_value=None) as release:
                    asyncio.run(restarted.reconcile_originals(self.owner, Mock()))
                received.unlink()
                release.assert_not_called()
                self.assertFalse(pending.with_suffix('.released').exists())
                self.assertEqual(settled.read_bytes(), wire(asdict(lease)))

    def test_release_ack_loss_recovers_same_authenticated_original_and_keeps_exact_receipt(self):
        from uif.handoff_store import wire
        from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable

        claim = self.grant.claim(OWNER)
        lease = replace(RECORD.lease, fence=replace(FENCE, source=self.grant.source))
        self.worker.original = dict(request_id=claim.request_id, request_kind=claim.kind,
            request_sha256=transition_request_sha256(claim), lease=asdict(lease))
        self.worker.completion = Completion(lease.fence, True, 'a'*64)
        journal = self.path / '.git/uif-original-effects'
        journal.mkdir(mode=0o700)
        original = journal / (claim.request_id + '.settled')
        original.write_bytes(wire(asdict(lease)))
        original.chmod(0o600)
        released = original.with_suffix('.released')
        self.item['source_overlays'] = {'fixture': True}
        orig_bytes = original.read_bytes()
        history, mutations = {}, []
        transport = self.worker.request

        immediate_lookup_failed = False
        def request(path, body=None, **kwargs):
            nonlocal immediate_lookup_failed
            if path == '/v1/transition/original' and history and not immediate_lookup_failed:
                immediate_lookup_failed = True
                raise AuthorityUnavailable('fixture original lookup temporarily unavailable')
            if path != '/v1/release':
                return transport(path, body, **kwargs)
            mutations.append(body)
            key = body['request_id']
            if key not in history:
                history[key] = (body, transport(path, body, **kwargs))
                raise AuthorityUnavailable('fixture-lost-release-ack')
            prior, reply = history[key]
            self.assertEqual(body, prior)
            return reply

        self.worker.request = request
        self.c.try_release(self.grant, self.path)
        self.assertFalse(mutations)  # Source publication is still held.
        self.c.prepare_handoff(self.path, self.grant,
            NativeClaim('OffMenu', self.grant.attempts[0], lease), {'run':1}, 'publish')
        received = original.with_suffix('.received')
        received.write_bytes(original.with_suffix('.receiving').read_bytes())
        received.chmod(0o600)
        with self.assertRaises(AuthorityUnavailable):
            self.c.try_release(self.grant, self.path)
        self.assertFalse(released.exists())
        received_before = received.read_bytes()
        reboot = NativeComposition(self.r, '/unused')
        reboot.installation = self.c.installation
        self.item['scope_sha256'] = self.grant.scope_sha256
        reboot.assignment = lambda project, issue, scope: self.grant
        native = SimpleNamespace(project_name='OffMenu', running={})
        asyncio.run(reboot.reconcile_originals(native, Mock()))
        self.assertEqual(len(history), 1)
        self.assertEqual(len(mutations), 1)
        self.assertEqual(released.read_bytes(), wire(next(iter(history.values()))[1]))
        self.assertEqual(released.stat().st_mode & 0o777, 0o600)
        self.assertEqual(released.stat().st_nlink, 1)
        reboot.try_release(self.grant, self.path)
        self.assertEqual(len(mutations), 1)
        self.assertEqual((original.read_bytes(), received.read_bytes()), (orig_bytes, received_before))

    def test_release_receipt_collision_is_bounded_and_retains_original(self):
        from uif.handoff_store import wire

        claim = self.grant.claim(OWNER)
        lease = replace(RECORD.lease, fence=replace(FENCE, source=self.grant.source))
        self.worker.original = dict(request_id=claim.request_id, request_kind=claim.kind,
            request_sha256=transition_request_sha256(claim), lease=asdict(lease))
        self.worker.completion = Completion(lease.fence, True, 'a'*64)
        journal = self.path / '.git/uif-original-effects'
        journal.mkdir(mode=0o700)
        original = journal / (claim.request_id + '.settled')
        original.write_bytes(wire(asdict(lease)))
        released = original.with_suffix('.released')
        transport = self.worker.request
        oversized = b'x'*8193

        def request(path, body=None, **kwargs):
            reply = transport(path, body, **kwargs)
            if path == '/v1/release':
                released.write_bytes(oversized)
                released.chmod(0o600)
            return reply

        original_read = Path.read_bytes
        def refuse_unbounded(path):
            if path == released:
                raise AssertionError('must not use unbounded Path.read_bytes on release collision')
            return original_read(path)

        self.worker.request = request
        with patch.object(Path, 'read_bytes', refuse_unbounded):
            with self.assertRaisesRegex(Hold, 'authority_handoff_receipt_custody'):
                self.c.try_release(self.grant, self.path)
        self.assertEqual(released.read_bytes(), oversized)
        self.assertEqual(original.read_bytes(), wire(asdict(lease)))

    def test_original_provider_bytes_recovered_without_second_send(self):
        from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable, ProviderReply
        from uif.stokowski_cloudflare.shared_admission import SendIntent
        from uif.effect_authority import Operation
        op=Operation(FENCE,'d'*64,'e'*64)
        intent=SendIntent(op,ROUTE,'assess','1'*64,'2'*64,int(NOW.timestamp())+80,100)
        self.c._running.set((self.grant, RECORD))
        calls=[]
        def receiver(path,data,**kwargs):
            calls.append(path)
            if path=='/v1/send': raise AuthorityUnavailable('lost_ack')
            if path=='/v1/provider/receipt': return ProviderReply(b'result','original','f'*64)
            if path=='/v1/original':
                return asdict(OriginalEffect(op,'terminal',TerminalEffect(op,'verified','f'*64)))
            raise AssertionError(path)
        self.r.transport.request=receiver
        self.assertEqual(self.r.send(intent,b'body').read(),b'result')
        self.assertEqual(calls,['/v1/send','/v1/provider/receipt','/v1/original'])
        self.assertTrue((self.path/'.git/uif-original-effects'/(op.original_id+'.json')).is_file())

    def test_openrouter_original_is_retained_before_submit_and_replay_only_reads(self):
        import shutil
        import subprocess
        from uif.handoff_store import wire
        from uif.stokowski_cloudflare.openrouter import prepare_openrouter_call
        from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable, ProviderReply

        route = {'provider': 'openrouter', 'model': 'baidu/ernie-5.5-flash-preview:free',
                 'upstream': 'baidu', 'account': 'fixture', 'credentialEpoch': '3'*64}
        op, prepared = prepare_openrouter_call(RECORD, route=route, original_id='d'*64,
            deadline=int(NOW.timestamp()) + 40, max_output_tokens=128,
            messages=[{'role': 'user', 'content': 'Fixture 🧪'}],
            tools=[{'name': 'lookup', 'description': 'Fixture lookup'}])
        node = shutil.which('node')
        if node:
            authority = Path(__file__).resolve().parents[2] / 'services/shared-authority'
            program = """import fs from 'node:fs';
import {prepareChatToolCall} from './chat-tool-envelope.mjs';
const prepared = await prepareChatToolCall(JSON.parse(fs.readFileSync(0, 'utf8')));
console.log(prepared.payloadSHA256);"""
            actual = subprocess.check_output([node, '--input-type=module', '-e', program],
                cwd=authority, input=wire(prepared), timeout=10).decode().strip()
            self.assertEqual(actual, op.payload_sha256)
        self.c._running.set((self.grant, RECORD))
        self.c.current = lambda issue_id: RECORD
        original = self.path/'.git/uif-original-effects'/(op.original_id + '.json')
        calls = []

        def receiver(path, data, **kwargs):
            calls.append(path)
            if path == '/v1/provider/openrouter':
                self.assertEqual(data, {'operation': asdict(op), 'input': prepared})
                self.assertTrue(original.is_file())
                self.assertNotIn(b'Fixture lookup', original.read_bytes())
                raise AuthorityUnavailable('lost_ack')
            if path == '/v1/provider/receipt':
                return ProviderReply(b'fixture', None, 'f'*64)
            if path == '/v1/original':
                return asdict(OriginalEffect(op, 'terminal', TerminalEffect(op, 'verified', 'f'*64)))
            raise AssertionError(path)

        self.r.transport.request = receiver
        self.assertEqual(self.c.send_openrouter(op, prepared).read(), b'fixture')
        self.assertEqual(self.c.send_openrouter(op, prepared).read(), b'fixture')
        self.assertEqual(calls, ['/v1/provider/openrouter', '/v1/provider/receipt', '/v1/original',
                                 '/v1/provider/receipt', '/v1/original'])
        with self.assertRaisesRegex(Hold, 'authority_original_handoff_bytes_changed'):
            self.c.send_openrouter(op, {**prepared, 'maxOutputTokens': 129})
        self.item['fresh_assessment'] = {'attempt_id': RECORD.attempt_id}
        with self.assertRaisesRegex(Hold, 'authority_openrouter_original_context'):
            self.c.send_openrouter(op, prepared)
        self.assertEqual(calls.count('/v1/provider/openrouter'), 1)

    def test_openrouter_text_turn_is_read_only_and_reuses_its_retained_deadline(self):
        from uif.effect_authority import Operation
        from uif.provider_discovery import Adapter
        from uif.provider_pool import ProviderRoute
        from uif.handoff_store import digest
        from uif.stokowski_cloudflare.remote_authority import ProviderReply

        self.c._running.set((self.grant, RECORD))
        self.c.current = lambda issue_id: RECORD
        route = {'provider': 'openrouter', 'model': 'baidu/ernie-5.5-flash-preview:free',
                 'upstream': 'baidu', 'account': 'fixture', 'credentialEpoch': '3'*64}
        sent = []
        pin = ProviderRoute('fixture-openrouter', 'openrouter', 'opencode', route['model'],
            '1'*64, digest({'provider': 'openrouter', 'account': route['account']}),
            route['credentialEpoch'], digest(route), self.grant.scope.key.workspace_id,
            self.grant.scope.key.project_id, 'maldous/offmenu', frozenset({'author'}))
        adapter = Adapter(pin, Mock(), Mock())
        self.c._openrouter_text = (route, adapter)
        self.c.assignment = Mock(return_value=self.grant)
        self.c._provider_discovery = Mock()
        self.c._provider_discovery.select.return_value = SimpleNamespace(route=None)
        record = {'attempt': RECORD.attempt_id, 'scope_sha256': self.grant.scope_sha256}
        self.assertIsNone(self.c.select_openrouter_text(ISSUE, record))
        self.c._provider_discovery.select.return_value = SimpleNamespace(route=pin)
        self.assertEqual(self.c.select_openrouter_text(ISSUE, record), route)
        self.assertEqual(self.c._provider_discovery.select.call_args.args[0].key, self.grant.scope.key)

        def initial(operation, payload, continuation):
            self.assertEqual(payload['tools'], [])
            self.assertEqual(payload['messages'], [{'role': 'user', 'content': 'Exact source-free prompt'}])
            self.assertIsNone(continuation)
            sent.append(operation)
            return ProviderReply(b'fixture', None, 'f'*64)

        self.r.send_openrouter = initial
        with patch.object(self.r, 'provider_result', return_value=ProviderReply(b'fixture', None, 'f'*64)) as read:
            turn = self.c.openrouter_text_turn
            self.assertEqual(turn(ISSUE, route=route, prompt='Exact source-free prompt').read(), b'fixture')
            self.c._provider_discovery.select.return_value = SimpleNamespace(route=None)
            self.assertEqual(self.c.select_openrouter_text(ISSUE, record), route)
            self.r.clock = lambda: NOW + timedelta(seconds=50)
            self.assertEqual(turn(ISSUE, route=route, prompt='Exact source-free prompt').read(), b'fixture')
            self.assertEqual(len(sent), 1)
            self.assertIsInstance(sent[0], Operation)
            read.assert_called_once_with(sent[0])
            with self.assertRaisesRegex(Hold, 'authority_openrouter_text_original_changed'):
                turn(ISSUE, route=route, prompt='Changed source-free prompt')
            self.c._openrouter_text = None
            with self.assertRaisesRegex(Hold, 'authority_openrouter_original_route_unmounted'):
                self.c.select_openrouter_text(ISSUE, record)
            self.item['write_roots'] = ['docs']
            with self.assertRaisesRegex(Hold, 'authority_openrouter_text_scope'):
                turn(ISSUE, route=route, prompt='Exact source-free prompt')

    def test_fresh_assessment_finisher_retains_only_original_provider_evidence(self):
        from uif.stokowski_cloudflare.intake import intake_stages
        from uif.stokowski_cloudflare.remote_authority import ProviderReply
        from uif.handoff_store import decode, wire
        record = {'scope_sha256': self.grant.scope_sha256}
        self.issue.title, self.issue.description = 'Fixture assessment', 'Bounded fixture scope'
        attempt = intake_stages({}, 'OffMenu', self.issue, self.grant.scope_sha256, 1)['assess']['attempt']
        record['attempt'] = attempt
        grant = replace(self.grant, attempts=(attempt, *self.grant.attempts[1:]))
        fence = replace(RECORD.lease.fence, source=grant.source)
        claim = replace(RECORD, attempt_id=attempt, lease=replace(RECORD.lease, fence=fence))
        self.c._running.set((grant, claim))
        self.c.assignment = lambda *args: grant
        self.item['workspace_binding']['original_claim_id'] = grant.claim(self.r.identity).request_id
        self.r.read_claim = Mock(return_value=claim)
        request_id = 'provider-original'
        directory = self.path / '.git/uif-original-effects'
        directory.mkdir(mode=0o700)
        operation = {'fence':asdict(fence),'original_id':request_id,'payload_sha256':'a'*64}
        original = directory / (request_id + '.json')
        original.write_bytes(wire({'operation':operation,'attempt_id':attempt,
                                    'route':asdict(self.r.routes['OffMenu'])}))
        original.chmod(0o600)
        from uif.stokowski_cloudflare.native_composition import digest
        evidence = directory/(digest({'assess':attempt})+'.assessment')
        raw = wire({'summary':'private fixture','verdict':'blocked',
                    'routing':{'issue':self.issue.identifier,'state':'assess','run':1}})
        body = wire({'choices':[{'message':{'content':raw.decode()}}]})
        self.r.provider_result = Mock(side_effect=lambda op: ProviderReply(body,None,'b'*64))
        callback = self.c.retain_assessment_result(self.issue, record, 1)
        with self.assertRaisesRegex(Hold,'provider_content'):
            callback(request_id, 'substituted')
        self.assertFalse(evidence.exists())
        stale = replace(claim, lease=replace(claim.lease, fence=replace(fence,generation=fence.generation+1)))
        self.r.read_claim.side_effect = [claim, stale]
        with self.assertRaisesRegex(Hold,'assessment_claim_changed'):
            callback(request_id, raw.decode())
        self.assertFalse(evidence.exists())
        self.r.read_claim.side_effect = None
        binding = self.item['workspace_binding'].copy()
        def replace_workspace_selection(op):
            self.item['workspace_binding'] = {**binding, 'path':str(self.path.parent/'substitute')}
            return ProviderReply(body,None,'b'*64)
        self.r.provider_result.side_effect = replace_workspace_selection
        with self.assertRaisesRegex(Hold,'assessment_workspace_binding'):
            callback(request_id, raw.decode())
        self.assertFalse(evidence.exists())
        self.item['workspace_binding'] = binding
        moved = directory.with_name('old-uif-original-effects')
        def replace_journal(op):
            directory.rename(moved)
            directory.mkdir(mode=0o700)
            original.write_bytes((moved/original.name).read_bytes())
            original.chmod(0o600)
            return ProviderReply(body,None,'b'*64)
        self.r.provider_result.side_effect = replace_journal
        with self.assertRaisesRegex(Hold,'assessment_provider_intent_changed'):
            callback(request_id, raw.decode())
        self.assertFalse(evidence.exists())
        self.assertFalse((moved/evidence.name).exists())
        original.unlink()
        directory.rmdir()
        moved.rename(directory)
        self.r.provider_result.side_effect = lambda op: ProviderReply(body,None,'b'*64)
        callback(request_id, raw.decode())
        before = evidence.stat().st_ino
        callback(request_id, raw.decode())
        receipt = decode(evidence.read_bytes())
        self.assertEqual(receipt['operation'], operation)
        self.assertEqual(receipt['receipt_sha256'], 'b'*64)
        self.assertEqual(receipt['report_sha256'],sha256(raw).hexdigest())
        self.assertEqual(receipt['provider_body_sha256'],sha256(body).hexdigest())
        self.assertEqual(evidence.stat().st_ino,before)
        self.assertNotIn(raw,evidence.read_bytes())
        self.assertEqual(self.worker.calls,[])

        # Fresh runtime handoff uses the ordinal-1 native provider original,
        # then existing comment and terminal receipt, not Attempt.result_text.
        from types import SimpleNamespace
        from uif.stokowski_cloudflare.fresh_assessment_render import render_fresh_assessment
        from uif.stokowski_cloudflare.native_composition import _FreshAssessmentExecution
        from uif.stokowski_cloudflare.remote_authority import AuthorityUnavailable
        execution = _FreshAssessmentExecution(claim, self.path)
        self.c._fresh_assessment.set(execution)
        self.c._slot.set('_publish_run_report')
        with self.assertRaisesRegex(Hold, 'fresh_provider_original'):
            callback(request_id, raw.decode())
        evidence.unlink()  # isolate this second, independently bound fixture
        first = sha256(f'{attempt}:1'.encode()).hexdigest()
        first_intent = directory / (first + '.json')
        first_intent.write_bytes(wire({'operation': operation | {'original_id': first},
                                      'attempt_id': attempt, 'route': asdict(self.r.routes['OffMenu'])}))
        first_intent.chmod(0o600)
        finish = self.c.fresh_assessment_finisher(self.issue, record, 1)
        state = SimpleNamespace(status='succeeded', session_id=attempt, state_name='assess',
                                result_text='untrusted fallback not used')
        with self.assertRaisesRegex(Hold, 'assessment_report_original'):
            self.c.verified_fresh_assessment_report(self.issue, state, self.path, 'assess')
        self.assertEqual(self.worker.calls, [])
        finish(first, raw.decode())
        expected = render_fresh_assessment(raw, issue=self.issue, run=1,
            scope_sha256=record['scope_sha256'], attempt_id=attempt)
        expected_op = self.c._linear_operation(fence, attempt, '_publish_run_report', 'comment',
                                              {'body': expected})
        proof = self.c.verified_fresh_assessment_report(self.issue, state, self.path, 'assess')
        from uif.stokowski_cloudflare.native import _native_report
        self.assertEqual(proof(self.issue.id, attempt, 1), (_native_report(raw.decode()), decode(raw), expected))
        with self.assertRaisesRegex(Hold, 'assessment_report_binding'):
            proof(self.issue.id, attempt, 2)
        with self.assertRaisesRegex(Hold, 'assessment_report_only_effect'):
            self.c.linear('comment', self.issue.id, {'body': 'substituted'})
        post = self.r.transport.request

        def lose_comment_ack(path, data=None, **opts):
            result = post(path, data, **opts)
            if path == '/v1/linear/comment':
                self.assertEqual(data, {'operation': asdict(expected_op), 'attempt_id': attempt,
                                        'body': expected})
                raise AuthorityUnavailable('fixture lost reply')
            return result

        self.r.transport.request = lose_comment_ack
        wrong = replace(claim, lease=replace(claim.lease, fence=replace(fence, generation=2)))
        self.r.read_claim.return_value = wrong
        with self.assertRaises(Hold):
            self.c.linear('comment', self.issue.id, {'body': expected})
        self.assertEqual(self.worker.calls, [])
        self.r.read_claim.return_value = claim
        self.assertTrue(self.c.linear('comment', self.issue.id, {'body': expected}))
        self.assertTrue(self.c.linear('comment', self.issue.id, {'body': expected}))
        self.assertEqual([call[0] for call in self.worker.calls].count('/v1/linear/comment'), 1)
        self.assertNotIn('/v1/linear/upload', [call[0] for call in self.worker.calls])
        self.assertNotIn('private fixture', expected)
