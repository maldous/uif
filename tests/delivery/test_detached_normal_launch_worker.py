"""Pinned Stokowski normal launch against disposable SQLite Worker authority."""

import asyncio
from contextlib import ExitStack
from contextvars import copy_context
from dataclasses import asdict, replace
from datetime import datetime, timezone
from hashlib import sha256
from inspect import signature
from io import BytesIO
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
from types import SimpleNamespace
from threading import Lock, Thread
import unittest
from unittest.mock import AsyncMock, Mock, patch

import test_native_remote_authority as fixture
from uif.handoff_store import Hold, decode, digest, wire
from uif.stokowski_cloudflare import launcher
from uif.stokowski_cloudflare.intake import intake_identity
from uif.stokowski_cloudflare.native_assignment_projection import project_unstarted_assignment
from uif.stokowski_cloudflare.native_composition import NativeComposition, install_sinks, observe_clean_assignment_workspace
from uif.stokowski_cloudflare.remote_authority import AccessTransport, RemoteAuthority


ROOT = Path(__file__).resolve().parents[2]
RECIPIENT_NATIVE_POSTIMAGE = '59b063610dea19c18b736d3949607712f4c3ad0d8187c9956e5d6019b29d0352'
PINNED_SOURCE = {
    'orchestrator.py': {'610cbf97a5f36c9dd305cfe456245a9efc29625287b44211adbd5cea77c3511f',
                        '228523e5a9e78ed5ad3ea78c8fe8f37093e5ce2cf5460068215ffb655028fa96',
                        '3b8a3bfd6291bb96560b5ff2b3f9b2af5ef7aa61eb3bcb81f75b1e89fef3ba38',
                        'afdc9c589570edfb24d62ecb0e8caf8a3e5fe045230dc93e6225b33a2ccfe431',
                        RECIPIENT_NATIVE_POSTIMAGE},
    'runner.py': {'2492210a8d43cae9b2e0ebae256f8d37298fc75c0f2c65c3fdbd66a925c6b351'},
}
WORKER = r'''
import { createInterface } from 'node:readline';
import { DatabaseSync } from 'node:sqlite';
import { Authority } from './authority.mjs';
import { day } from './protocol.mjs';

globalThis.fetch = () => { throw Error('network prohibited in detached fixture'); };
const lines = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const seed = JSON.parse((await lines.next()).value);
const { scope, source, route, attempt, now, recovered } = seed;
const roles = ['native', 'morgan', 'control', 'quota'];
const peers = Object.fromEntries(roles.map(role => [role, { role, session_id: role + '-session', expires_at: now + 600 }]));
const DB = new DatabaseSync(':memory:');
const storage = {
  sql: { exec: (sql, ...args) => DB.prepare(sql).all(...args.map(x => x instanceof ArrayBuffer ? new Uint8Array(x) : x)) },
  transactionSync(fn) {
    DB.exec('BEGIN');
    try { const result = fn(); DB.exec('COMMIT'); return result; }
    catch (e) { DB.exec('ROLLBACK'); throw e; }
  },
  sync: async () => {},
};
const h = digit => digit.repeat(64);
const projection = { route, utc_day: day(now), covered_through: now, valid_until: now + 250,
  upper: 0, gap_upper: 0, free_standard_no_fallback: true, completeness_verified: true };
const reviewProjection = seed.reviewer_route && {...projection, route:seed.reviewer_route};
const out = [];
const report = recovered || seed.marked ? JSON.stringify({ summary: 'Synthetic bounded report.', verdict: 'approve',
  data_sources: [{name: 'Detached issue assignment', how_verified: 'Pinned fixture original and task scope.'}],
  routing: { issue: seed.identifier, state: 'assess', run: 1, actionable: true, ownership_clear: true,
    deferred: false, owner_pause: false, uncertain_effects: false, missing_inputs: [] } }) : 'Synthetic bounded report.';
let authority, fixtureClock = now;
const startAuthority = () => new Authority(storage, { ...scope.key, repository_id: scope.repository_id,
  peers, route, authority_id: 'realm', quota_authority_id: 'quota', quota_verification_sha256: h('d'),
  deployment_sha256: h('a'), policy_sha256: h('b'), lease_seconds: 300, upload_hosts: [],
  ...(seed.reviewer_route ? {reviewer_route:seed.reviewer_route,
    reviewer_opening_liability:{original_id:'review-opening',receipt_sha256:h('8'),millineurons:2489344}} : {}),
}, {
  clock: () => fixtureClock, providerToken: 'fixture-only', linearAuthorization: 'fixture-only',
  reviewerProviderToken: seed.reviewer_route ? 'reviewer-fixture-only' : undefined,
  quotaVerifier: async (source_receipt_sha256, selected) => ({
    projection: selected.account_id === route.account_id ? projection : reviewProjection,
    binding_sha256: h('d'), source_receipt_sha256,
    coverage: 'entire-account-all-routes-from-utc-midnight', gap_evidence_sha256: h('f'),
    checkpoint: { sha256: h('3'), opening_sha256: h('4'), unresolved_upper: 0, opening_upper: 0 } }),
  provider: async (req) => {
    if (req.url === `https://api.cloudflare.com/client/v4/accounts/${route.account_id}/ai/v1/chat/completions`) {
      const body = await req.json();
      if (body.model !== route.model || body.stream !== false) throw Error('unbound fixture request');
      const acceptedMarker = '\nAccepted source-free native report: ';
      const prompt = body.messages[0].content;
      if (seed.publisher && prompt.includes(acceptedMarker)) {
        const reviewed = JSON.parse(prompt.slice(prompt.lastIndexOf(acceptedMarker) + acceptedMarker.length));
        out.push('publisher-provider');
        return Response.json({model:route.model, choices:[{message:{content:JSON.stringify({
          summary:'The original fixture documentary result is published with its accepted review.',
          verdict:'approve',routing:reviewed.routing,
        })}}], usage:{neurons:0.001}}, {headers:{'cf-aig-log-id':'publish-fixture-only'}});
      }
      const investigation = seed.marked && out.includes('provider');
      if (investigation && seed.reviewer && !body.messages.some(m => typeof m.content === 'string'
          && m.content.includes('Use "approve" only when the original issue deliverable')))
        throw Error('investigation prompt did not request the supported positive verdict');
      const content = investigation
        ? JSON.stringify({summary:'Confirmed @review <input> with ``` and café evidence.',
          verdict:seed.reviewer ? 'approve' : 'blocked'}) : report;
      out.push('provider');
      return Response.json({ model: route.model, choices: [{ message: { content } }],
        usage: { neurons: 0.001 } }, { headers: { 'cf-aig-log-id': 'fixture-only' } });
    }
    if (seed.reviewer_route && req.url === `https://api.cloudflare.com/client/v4/accounts/${seed.reviewer_route.account_id}/ai/v1/chat/completions`) {
      if (req.headers.get('authorization') !== 'Bearer reviewer-fixture-only') throw Error('wrong reviewer account');
      const {messages} = await req.json();
      const marker = '\nNative review binding for the admitted candidate: ';
      const prompt = messages[0].content;
      if (!prompt.includes(marker)) throw Error('reviewer did not receive the original binding');
      const binding = JSON.parse(prompt.slice(prompt.lastIndexOf(marker) + marker.length));
      out.push('reviewer-provider');
      return Response.json({model:route.model, choices:[{message:{content:JSON.stringify({
        summary:'The fixture documentary evidence satisfies the original issue.',verdict:'approve',
        routing:{...binding,scope:'full-original-issue',scope_complete:true,
          unresolved_findings:[],remaining_human_decision:false},
      })}}], usage:{neurons:0.001}}, {headers:{'cf-aig-log-id':'review-fixture-only'}});
    }
    if (req.url === 'https://api.linear.app/graphql') {
      const { variables: { input } } = await req.json();
      if (input.issueId !== scope.key.issue_id) throw Error('unbound fixture issue');
      out.push('linear');
      return Response.json({ data: { commentCreate: { success: true,
        comment: { id: input.id, body: input.body, issue: { id: input.issueId } } } } });
    }
    throw Error('unexpected outbound fixture URL');
  },
});
authority = startAuthority();
const call = (role, path, body, permit) => authority.handle('/v1/' + path, body, peers[role], permit);
await call('control', 'control', { request_id: 'resume', expected_coordinator_epoch: 1, stopped: false });
const grant = { scope, source, sessions: seed.native_fresh ? ['native-session'] : ['native-session', 'morgan-session'], attempt_ids: [attempt],
  reconstruction_sha256: seed.reconstruction, valid_until: now + (seed.grant_validity ?? 600),
  allow_provider: true, allow_comments: !seed.no_write, allow_uploads: false, review_of: {},
  result_retention: { max_response_bytes: 65536, max_retained_results: 16,
    readers: ['native-session', 'morgan-session', 'control-session'], evidence_sha256: h('e') } };
if (seed.marked) {
  grant.attempt_ids.push(seed.successor);
  if (seed.reviewer) {
    grant.attempt_ids.push(seed.reviewer, seed.publisher);
    grant.review_of[seed.reviewer] = seed.successor;
  }
  grant.fresh_assessment = {attempt_id:attempt, first_intent_sha256:seed.marked,
    report_binding:{scope, issue_identifier:seed.identifier, run:1, scope_sha256:seed.scope_sha256}};
}
const grantReceipt = await call('control', 'grant', { request_id: 'grant', previous_sha256: null, grant });
const base = { scope, source, attempt_id: attempt, request_id: seed.claim_id,
  expected_coordinator_epoch: 2, reconstruction_sha256: seed.reconstruction };
let submitted = null, original;
original = seed.marked || seed.native_fresh ? null : await call(recovered ? 'morgan' : 'native', 'claim', base);
if (recovered) {
  const revocation_id = 'freeze';
  await call('control', 'revoke', { request_id: revocation_id, fence: original.lease.fence,
    unstarted_attempt_id: attempt });
  const handoff = { current: original.lease, successor_session: 'native-session', expected_coordinator_epoch: 2,
    quiesced_sha256: h('e'), reconstruction_sha256: seed.reconstruction,
    recovery: { attempt_id: attempt, revocation_id } };
  await call('control', 'attest', { request_id: 'attest', fact: { kind: 'handoff', ...handoff } });
  submitted = { ...handoff, request_id: 'take-original' };
  original = await call('native', 'handoff', submitted);
}
await call('quota', 'usage/write', { request_id: 'meter', projection, source_receipt_sha256: h('5') });
if (reviewProjection) await call('quota', 'usage/write', {
  request_id:'review-meter', projection:reviewProjection, source_receipt_sha256:h('6'),
});
console.log(JSON.stringify({ submitted, original, realm: authority.realm, grant_sha256: grantReceipt.grant_sha256 }));
for (;;) {
  const next = await lines.next();
  if (next.done) break;
  const input = JSON.parse(next.value);
  if (input.path === '@inspect') {
    console.log(JSON.stringify({ out, effects: authority.row('SELECT COUNT(*) AS n FROM effects').n }));
    continue;
  }
  if (input.path === '@grant-next') {
    console.log(JSON.stringify(await call('control', 'grant', input.body)));
    continue;
  }
  if (input.path === '@inspect-review') {
    console.log(JSON.stringify({ bindings: authority.row('SELECT COUNT(*) AS n FROM review_bindings').n,
      attempt: authority.row('SELECT attempt FROM claims').attempt }));
    continue;
  }
  if (seed.marked && input.path === '@approve-marked-assessment') {
    console.log(JSON.stringify(await call('control', 'attempt/attest', input.body)));
    continue;
  }
  if (input.path === '@bind-review') {
    console.log(JSON.stringify(await call('control', 'review/bind', input.body)));
    continue;
  }
  if (input.path === '@attest-publish') {
    console.log(JSON.stringify(await call('control', 'attempt/attest', input.body)));
    continue;
  }
  if (input.path === '@attest-completion') {
    console.log(JSON.stringify(await call('control', 'attest', input.body)));
    continue;
  }
  if (input.path === '@restart') {
    authority = startAuthority();
    console.log('{}');
    continue;
  }
  if (input.path === '@stop') {
    await call('control', 'control', { request_id: 'stop', expected_coordinator_epoch: 2, stopped: true });
    console.log('{}');
    continue;
  }
  if (input.path === '@drop-quota') {
    authority.put('DELETE FROM usage_checkpoints WHERE account=?', route.account_id);
    console.log('{}');
    continue;
  }
  if (input.path === '@advance-fixture-clock') {
    fixtureClock += input.body.seconds;
    console.log('{}');
    continue;
  }
  if (input.path === '@restore-quota') {
    await call('quota', 'usage/write', { request_id: 'meter-restored', projection, source_receipt_sha256: h('5') });
    console.log('{}');
    continue;
  }
  try {
    const result = await call('native', input.path.slice(4), input.body ?? {}, input.permit);
    const headers = { 'content-type': 'application/json' };
    if (!(result instanceof Response)) console.log(JSON.stringify({ status: 200, headers, body: result }));
    else console.log(JSON.stringify({ status: result.status, headers: { ...headers,
      ...Object.fromEntries(result.headers) }, body: JSON.parse(await result.text()) }));
  } catch (error) {
    console.log(JSON.stringify({ status: error.status ?? 500, headers: { 'content-type': 'application/json' },
      body: { error: error.message } }));
  }
}
'''


class NormalLaunchAcceptance(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        path = (os.environ.get('UIF_PINNED_RECIPIENT_NATIVE')
                or os.environ.get('UIF_PINNED_STOKOWSKI_ASSESSMENT_SOURCE'))
        if path is None:
            self.skipTest('set UIF_PINNED_RECIPIENT_NATIVE to the reviewed native stage')
        self.shelf = Path(path).resolve(strict=True)
        for name, expected in PINNED_SOURCE.items():
            self.assertIn(sha256((self.shelf / name).read_bytes()).hexdigest(), expected)
        from stokowski import config, models, orchestrator, publication, runner
        for module in (orchestrator, runner):
            self.assertEqual(Path(module.__file__).resolve(), self.shelf / f'{module.__name__.split(".")[-1]}.py')
        self.orchestrator, self.publication, self.runner, self.config = orchestrator, publication, runner, config
        self.case = fixture.RealCheckoutTest()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.issue = models.Issue(fixture.ISSUE, self.case.path.name, 'Fixture', 'Bounded assessment', state='In Progress')
        self.owner = orchestrator.Orchestrator(self.case.path.parent / 'workflow.yaml', 'OffMenu',
            pool=SimpleNamespace(is_paused=lambda _: False, try_claim=lambda _: True, release=Mock()))
        self.owner.workflow = SimpleNamespace(config=config.ServiceConfig(
            workspace=config.WorkspaceConfig(root=str(self.case.path.parent)),
            tracker=config.TrackerConfig(project_slug='offmenu'),
            states={'assess': config.StateConfig(name='assess', runner='cloudflare', admission_review=True,
                permission_mode='plan', session='fresh', transitions={'complete': 'investigate'}),
                'investigate': config.StateConfig(name='investigate', runner='cloudflare')}))
        self.owner._issue_current_state[self.issue.id] = 'assess'
        self.owner._issue_state_runs[self.issue.id] = 1
        self.owner._announced_states.add((self.issue.id, 'assess', 1))
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.scope = publication.scope(self.issue)
        original = 'cf-intake-' + intake_identity('OffMenu', self.issue.id, self.scope, 1) + '-assess'
        self.grant = replace(self.case.grant, attempts=(original,), scope_sha256=self.scope, expected_coordinator_epoch=2)
        self.calls, self.effects, self.lost = [], {}, False
        self.comments = []
        self.wiring = self.enterContext(ExitStack())
        self.lose_investigation_report_reply = False
        self.investigation_report_reply_lost = False
        self.lose_review_tracking_reply = False
        self.review_tracking_reply_lost = False
        self.publish_tracking_reply_lost = False
        self._bridge_lock = Lock()

    def bridge_read(self):
        if not select.select([self.bridge.stdout], [], [], 4)[0]:
            self.fail('detached authority did not return an original result')
        line = self.bridge.stdout.readline()
        self.assertTrue(line, 'detached authority closed before its reply')
        return json.loads(line)

    def exchange(self, path, body=None, permit=None):
        with self._bridge_lock:
            self.bridge.stdin.write(json.dumps({'path': path, 'body': body, 'permit': permit}) + '\n')
            self.bridge.stdin.flush()
            return self.bridge_read()

    def start_worker(self, *, recovered, marked=False, with_review=False, no_write=False):
        self.recovered = recovered
        self.marked = marked
        self.successor_attempt = self.reviewer_attempt = self.publisher_attempt = None
        reviewer_route = (replace(fixture.ROUTE, account_id='a'*32, gateway_id='fixture-review')
                          if with_review else None)
        if marked:
            from uif.stokowski_cloudflare.fresh_assessment_dispatch import _first_dispatch_intent
            previous = self.grant.attempts[0]
            successor = previous.removesuffix('assess') + 'investigate'
            self.successor_attempt = successor
            attempts = (previous, successor)
            if with_review:
                self.reviewer_attempt = successor + '-auto-review'
                self.publisher_attempt = previous.removesuffix('assess') + 'publish'
                attempts += (self.reviewer_attempt, self.publisher_attempt)
            self.grant = replace(self.grant, attempts=attempts)
            request = self.grant.claim(fixture.OWNER)
            self.case.item['workspace_binding']['original_claim_id'] = request.request_id
            first = digest(_first_dispatch_intent(self.grant, request, self.issue, 1, previous, successor, self.case.item))
            self.grant = replace(self.grant, first_intent_sha256=first)
            self.case.item['fresh_assessment'] = {'attempt_id':previous, 'first_intent_sha256':first}
        node = shutil.which('node')
        self.assertIsNotNone(node, 'fixture requires the locked Node runtime')
        self.bridge = subprocess.Popen([node, '--input-type=module', '-e', WORKER], cwd=ROOT / 'services/shared-authority',
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={'LANG': 'C', 'PATH': '/usr/bin:/bin'})

        def close():
            self.bridge.stdin.close()
            try:
                self.bridge.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.bridge.kill()
                self.bridge.wait(timeout=5)
            self.bridge.stdout.close()
        self.addCleanup(close)
        self.bridge.stdin.write(json.dumps({'scope': asdict(self.grant.scope), 'source': asdict(self.grant.source),
            'attempt': self.grant.attempts[0], 'reconstruction': self.grant.reconstruction_sha256,
            'claim_id': self.grant.claim(fixture.OWNER).request_id,
            'now': int(self.now.timestamp()), 'route': asdict(fixture.ROUTE), 'recovered': recovered,
            'identifier': self.issue.identifier, 'scope_sha256':self.scope, 'no_write':no_write, 'native_fresh':no_write,
            'marked': self.grant.first_intent_sha256, 'successor': self.successor_attempt,
            'reviewer': self.reviewer_attempt, 'publisher': self.publisher_attempt,
            'reviewer_route': asdict(reviewer_route) if with_review else None}) + '\n')
        self.bridge.stdin.flush()
        original = self.bridge_read()
        self.expected_fence = original['original']['lease']['fence'] if original['original'] else None
        self.grant_sha256 = original['grant_sha256']

        class Reply(BytesIO):
            def __init__(self, value):
                super().__init__(wire(value['body']))
                self.status = value['status']
                self.headers = value['headers']

            def getheader(self, name, default=None):
                return self.headers.get(name.lower(), default)

        def connect(host, **_):
            self.assertEqual(host, 'fixture.example')
            connection = Mock()

            def request(method, path, *, body, headers):
                permit = headers.get('uif-dispatch-permit')
                self.calls.append((path, permit is not None))
                request = decode(body, limit=512_000) if body else None
                result = self.exchange(path, request, permit)
                if result['status'] == 200 and path in ('/v1/send', '/v1/linear/comment'):
                    self.effects[path] = request['intent' if path == '/v1/send' else 'operation']
                if self.marked and result['status'] == 200 and path == '/v1/linear/comment':
                    self.comments.append({'id':result['body']['id'], 'body':request['body'],
                                          'createdAt':self.now.isoformat(), 'updatedAt':self.now.isoformat()})
                    if (self.lose_investigation_report_reply and not self.investigation_report_reply_lost
                            and request['attempt_id'] == self.successor_attempt
                            and request['body'].startswith('<!-- stokowski:report -->')):
                        self.investigation_report_reply_lost = True
                        self.exchange('@restart')
                        raise OSError('fixture lost investigation report reply after SQLite commit')
                    if (self.lose_review_tracking_reply and not self.review_tracking_reply_lost
                            and request['attempt_id'] == self.successor_attempt
                            and request['body'].startswith('<!-- stokowski:state {"state": "independent-review"')):
                        self.review_tracking_reply_lost = True
                        self.exchange('@restart')
                        raise OSError('fixture lost review tracking reply after SQLite commit')
                    if (self.publisher_attempt and not self.publish_tracking_reply_lost
                            and request['attempt_id'] == self.reviewer_attempt
                            and request['body'].startswith('<!-- stokowski:state {"state": "publish"')):
                        self.publish_tracking_reply_lost = True
                        self.exchange('@restart')
                        raise OSError('fixture lost publish tracking reply after SQLite commit')
                if self.lost and path == '/v1/recovery/enter':
                    raise OSError('fixture lost entry acknowledgement after SQLite commit')
                connection.getresponse.return_value = Reply(result)
            connection.request.side_effect = request
            return connection

        self.enterContext(patch('uif.stokowski_cloudflare.remote_authority.HTTPSConnection', side_effect=connect))
        self.enterContext(patch('uif.stokowski_cloudflare.remote_authority.protected_record',
                               return_value={'client_id': 'fixture', 'client_secret': 'fixture'}))
        transport = AccessTransport('https://fixture.example', '/unused-fixture')
        remote = RemoteAuthority(transport, native=fixture.OWNER, quota_issuer=fixture.QUOTA,
            route=fixture.ROUTE, repository_id=self.grant.scope.repository_id,
            workspace_id=self.grant.scope.key.workspace_id, project_id=self.grant.scope.key.project_id,
            reviewer_route=reviewer_route, clock=lambda: self.now)
        self.composition = NativeComposition(remote, '/unused-fixture')
        item = {**self.case.item, 'source': asdict(self.grant.source), 'scope_sha256': self.scope,
                'reconstruction_sha256': self.grant.reconstruction_sha256, 'attempts': list(self.grant.attempts)}
        if self.reviewer_attempt is not None:
            item['review_of'] = {self.reviewer_attempt: self.successor_attempt}
        item['workspace_binding']['original_claim_id'] = self.grant.claim(fixture.OWNER).request_id
        if recovered:
            checked = observe_clean_assignment_workspace(self.case.path, self.grant.source, item['git_config_sha256'])
            self.entries = decode(project_unstarted_assignment(self.grant, fixture.OWNER,
                installation_sha256=original['realm'], submitted_handoff=wire(original['submitted']),
                review_of={}, workspace_root=self.case.path.parent, issue_identifier=self.issue.identifier,
                observation=checked), limit=8192)
        else:
            self.entries = {self.issue.id: item}
        self.composition.installation = lambda: {'assignments': self.entries, 'workspace_root': str(self.case.path.parent),
                                                 'coordinator_epoch': 2}

    def wire_normal(self, *, ordinary=False):
        auth = self.composition
        self.wiring.close()
        policy = {'provider_mode': 'cloudflare', 'projects': ['OffMenu'], 'credentials': '/unused-fixture',
            'accounts': {'OffMenu': fixture.ROUTE.account_id, 'UIF': 'a'*32, 'ANQR': 'b'*32, 'CIX': 'd'*32, 'CQ': 'e'*32},
            'gateways': {fixture.ROUTE.account_id: fixture.ROUTE.gateway_id}, 'model': fixture.ROUTE.model,
            'workers_ai_strict_free_routes': {'OffMenu': fixture.ROUTE.credential_epoch_sha256},
            'admissions': {self.issue.id: {'assess': {'project': 'OffMenu', 'scope_sha256': self.scope,
                'attempt': self.grant.attempts[0], 'read_paths': ['guide.md'], 'write_roots': [],
                'source_head': self.grant.source.head, 'branch': self.grant.source.branch,
                'prompt': 'Synthetic bounded assessment'}}}}
        if self.reviewer_attempt is not None:
            reviewer_route = auth.remote.routes['UIF']
            policy['gateways'][reviewer_route.account_id] = reviewer_route.gateway_id
            policy['workers_ai_strict_free_routes']['UIF'] = reviewer_route.credential_epoch_sha256
        if self.recovered or self.marked:
            policy['admissions'][self.issue.id]['assess'].update(read_paths=[],
                project_intake={'origin': 'https://github.com/maldous/offmenu.git'})
        if self.marked:
            from uif.stokowski_cloudflare.intake import intake_stages
            policy['admissions'][self.issue.id] = intake_stages(
                {'origin':'https://github.com/maldous/offmenu.git'}, 'OffMenu', self.issue, self.scope, 1)
        if ordinary:
            policy['provider_mode'] = 'codex'
            policy.pop('workers_ai_strict_free_routes')
            policy['admissions'] = {}
        self.wiring.enter_context(patch.object(launcher, '_protected_json', return_value=policy))
        for module, names in ((self.orchestrator, ('LinearClient', 'run_turn', 'ensure_workspace')),
                              (self.runner, ('run_turn',)),
                              (self.publication, ('source_free_checkpoint',)),
                              (self.orchestrator.MultiOrchestrator, ('start',)),
                              (self.orchestrator.Orchestrator, ('_dispatch', '_is_eligible', '_run_worker', '_reconcile', '_prepare_project_environment',
                                '_resume_settlement', '_publication_preflight', *fixture._COMMENT_SLOTS))):
            for name in set(names):
                self.wiring.enter_context(patch.object(module, name, getattr(module, name)))
        install_sinks(self.orchestrator, auth)
        comments = {'issue': {'comments': {'nodes': self.comments, 'pageInfo': {'hasNextPage': False}}}}
        self.owner._linear = fixture._LinearClient(SimpleNamespace(
            fetch_issue=AsyncMock(return_value=self.issue), fetch_comments=AsyncMock(return_value=self.comments),
            _graphql=AsyncMock(return_value=comments)), auth)
        launcher.configure(self.runner, self.orchestrator, self.publication, policy=Path('/unused-fixture'),
                           database=self.case.path.parent / 'budget.sqlite', **auth.options())
        self.wiring.enter_context(patch('socket.socket.connect', side_effect=AssertionError('fixture network prohibited')))
        self.wiring.enter_context(patch('asyncio.create_subprocess_exec', side_effect=AssertionError('fixture inference prohibited')))

    async def dispatch(self):
        self.assertTrue(self.owner._claim_slot(self.issue.id))
        self.owner._dispatch(self.issue)
        task = self.owner._tasks.get(self.issue.id)
        if task is not None:
            await asyncio.wait_for(task, 5)
        return task

    async def approve_marked_assessment(self):
        self.assertTrue(self.composition._successor_settlement_qualified)
        self.assertTrue(self.composition._successor_native_worker_qualified)
        await self.dispatch()
        previous, successor = self.grant.attempts[:2]
        self.assertEqual(self.exchange('@inspect')['out'], ['provider','linear'], self.calls)
        self.assertNotIn(('/v1/claim/attempt', False), self.calls)
        original = self.owner.running[self.issue.id]
        self.assertEqual(original.session_id, previous)
        report = self.effects['/v1/linear/comment']
        posted = self.exchange('/v1/linear/receipt', {'operation':report})['body']
        witness = json.loads(self.comments[0]['body'].split('```json\n',1)[1].split('\n```',1)[0])
        terminal = {'schema':'uif.fresh-offmenu-assessment-terminal/1', 'issue_id':self.issue.id,
            'issue_identifier':self.issue.identifier,'run':1,'state':'assess','successor_state':'investigate',
            'scope_sha256':self.scope,'previous':previous,'successor':successor,
            'report_sha256':witness['report_sha256'],'posted_comment_id':posted['id'],
            'posted_effect':{'operation':report,'status':'verified','receipt_sha256':posted['receipt_sha256']}}
        approval = {'request_id':'confirmed-fixture-assessment','fence':report['fence'],'previous':previous,
                    'successor':successor,'terminal_receipt_sha256':digest(terminal)}
        self.assertEqual(self.exchange('@approve-marked-assessment', approval),
                         {'terminal_receipt_sha256':digest(terminal)})
        return original

    async def test_marked_assessment_advances_only_after_control_and_starts_one_investigation(self):
        self.require_recipient_runtime()
        self.issue.state = 'Active'
        self.owner.pool.available_for = lambda project: 1
        self.owner.workflow.config.states['investigate'] = self.config.StateConfig(
            name='investigate', runner='cloudflare', permission_mode='plan', session='fresh')
        self.start_worker(recovered=False, marked=True)
        self.lose_investigation_report_reply = True
        self.wire_normal()
        original = await self.approve_marked_assessment()
        successor = self.successor_attempt
        from uif.stokowski_cloudflare import fresh_assessment_terminal as continuation
        retain = continuation._retain_first_request
        def interrupt_after_marker(directory, name, body, before_publish):
            result = retain(directory, name, body, before_publish)
            if name.endswith('.successor-settlement'):
                raise OSError('fixture restart before native transition')
            return result
        with patch.object(continuation, '_retain_first_request', side_effect=interrupt_after_marker):
            self.assertFalse(await self.owner._resume_settlement(self.issue, original))
        self.assertEqual(self.calls.count(('/v1/claim/attempt',False)),1)
        self.assertNotIn(('/v1/attempt/successor/enter',False),self.calls)
        self.assertFalse(original.settlement_record.get('attempted'))
        self.exchange('@restart')
        self.assertTrue(await self.owner._resume_settlement(self.issue, original), (original.error,self.calls))
        # The pinned native transition schedules its own original retry.
        async with asyncio.timeout(5):
            while not self.investigation_report_reply_lost:
                await asyncio.sleep(0.05)
        active = self.owner._tasks.get(self.issue.id)
        if active is not None:
            await asyncio.wait_for(asyncio.shield(active), 5)
        provider_summary = 'Confirmed @review <input> with ``` and café evidence.'
        author_reports = [comment for comment in self.comments if '## investigate —' in comment['body']]
        self.assertEqual(len(author_reports), 1)
        body = author_reports[0]['body']
        self.assertNotIn(provider_summary, body)
        for escaped in (r'\u0040', r'\u003c', r'\u003e', r'\u0060'):
            self.assertIn(escaped, body)
        evidence = json.loads(body.split('```json\n', 1)[1].split('\n```', 1)[0])
        self.assertEqual(evidence['summary'], provider_summary)
        self.assertEqual(evidence['verdict'], 'blocked')
        self.assertEqual(evidence['attempt_id'], successor)
        self.assertEqual(evidence['scope_sha256'], self.scope)
        self.assertIn('Independent review is required before a workflow transition.', body)
        operation = self.effects['/v1/linear/comment']
        retained = self.exchange('/v1/linear/receipt', {'operation': operation})
        self.assertEqual(retained['body']['id'], author_reports[0]['id'])
        self.assertEqual(self.exchange('@inspect')['out'], ['provider','linear','linear','provider','linear'])
        self.assertEqual(self.calls.count(('/v1/claim/attempt',False)),1)
        self.assertEqual(self.calls.count(('/v1/attempt/successor/enter',False)),1)
        self.assertEqual(self.calls.count(('/v1/send',True)),2)
        self.assertEqual(self.calls.count(('/v1/linear/comment',True)),3)

    async def _source_free_publication_at_terminal_hold(self, *, named_workflow=False):
        self.issue.state = 'Active'
        self.owner.pool.available_for = lambda project: 1
        self.case.git('update-ref', 'refs/remotes/origin/develop', self.case.base)
        states = self.owner.workflow.config.states
        states['investigate'] = self.config.StateConfig(name='investigate', runner='cloudflare',
            permission_mode='plan', session='fresh', transitions={'complete':'independent-review'})
        states['independent-review'] = self.config.StateConfig(name='independent-review', runner='cloudflare',
            permission_mode='plan', session='fresh', publication={'role':'review'},
            transitions={'full-accept':'publish'})
        states['publish'] = self.config.StateConfig(name='publish', runner='cloudflare', permission_mode='plan',
            session='fresh', publication={'role':'publish'}, transitions={'complete':'done'})
        states['done'] = self.config.StateConfig(name='done', type='terminal', linear_state='done')
        if named_workflow:
            self.issue.labels = ['documentary']
            self.owner.cfg.workflows['documentary'] = self.config.WorkflowSpec('documentary', states.copy())
            self.owner.cfg.routing.rules = [self.config.RoutingRule('documentary', 'documentary')]
        self.start_worker(recovered=False, marked=True, with_review=True)
        self.lose_investigation_report_reply = self.lose_review_tracking_reply = True
        self.wire_normal()
        assessment = await self.approve_marked_assessment()
        self.assertTrue(await self.owner._resume_settlement(self.issue, assessment), assessment.error)

        async with asyncio.timeout(5):
            while not self.review_tracking_reply_lost:
                await asyncio.sleep(0.05)
        task = self.owner._tasks.get(self.issue.id)
        if task is not None:
            await asyncio.wait_for(asyncio.shield(task), 5)
        self.assertTrue(self.investigation_report_reply_lost)
        self.assertEqual(self.owner._issue_current_state[self.issue.id], 'independent-review')
        settlement = (self.case.path / '.stokowski/settlement.json').read_bytes()
        record = json.loads(settlement)
        self.assertEqual((record['session_id'], record['phase'], record['report_posted'], record['target']),
                         (self.successor_attempt, 'complete', True, 'independent-review'))
        from uif.stokowski_cloudflare.review import prepare_review
        author = {'source_head':self.grant.source.head, 'branch':self.grant.source.branch,
                  'attempt':self.successor_attempt, 'read_paths':[], 'write_roots':[]}
        candidate = prepare_review(self.case.path, self.issue, 1, author, 'UIF', self.publication)
        self.assertEqual((candidate['attempt'], candidate['review_of']),
                         (self.reviewer_attempt, self.successor_attempt))
        self.assertIn(sha256(settlement).hexdigest(), candidate['prompt'])
        tracking = [c for c in self.comments if c['body'].startswith(
            '<!-- stokowski:state {"state": "independent-review"')]
        self.assertEqual(len(tracking), 1)
        operation = self.effects['/v1/linear/comment']
        self.assertEqual(self.exchange('/v1/linear/receipt', {'operation':operation})['body']['id'], tracking[0]['id'])
        self.assertEqual(self.exchange('@inspect-review'), {'bindings':0, 'attempt':self.successor_attempt})
        self.assertEqual(self.exchange('@inspect')['out'], ['provider','linear','linear','provider','linear','linear'])

        self.owner._last_issues[self.issue.id] = self.issue
        await self.owner._reconcile()
        journal = self.case.path / '.git/uif-original-effects'
        requests = list(journal.glob('*.review-bind'))
        self.assertEqual(len(requests), 1, self.calls)
        original = requests[0].read_bytes()
        request = decode(original)
        checkpoint = (journal / (request['request_id'] + '.review-checkpoint')).read_bytes()
        self.assertEqual(request['checkpoint_kind'], 'source-free-binding/1')
        self.assertEqual(request['checkpoint_receipt_sha256'], sha256(checkpoint).hexdigest())
        self.assertEqual(request['candidate']['review_attempt_id'], self.reviewer_attempt)
        self.assertFalse((self.case.path / self.publication.BINDING).exists())
        self.assertEqual(self.exchange('@inspect-review'), {'bindings':0, 'attempt':self.successor_attempt})
        bound = self.exchange('@bind-review', request)
        self.exchange('@restart')
        await self.owner._reconcile()
        self.assertEqual(requests[0].read_bytes(), original)
        readback = self.exchange('/v1/review/read', {'current':request['current'],
            'author_attempt_id':self.successor_attempt, 'review_attempt_id':self.reviewer_attempt})
        self.assertEqual((readback['status'], readback['body']), (200, bound))
        self.assertEqual(self.exchange('@inspect-review'), {'bindings':1, 'attempt':self.successor_attempt})
        self.assertEqual(self.exchange('@inspect')['out'], ['provider','linear','linear','provider','linear','linear'])
        await self.dispatch()
        self.assertEqual(self.exchange('@inspect-review'), {'bindings':1, 'attempt':self.reviewer_attempt})
        out = self.exchange('@inspect')['out']
        self.assertEqual(out.count('reviewer-provider'), 1, (self.calls, out))
        self.assertEqual((self.case.path / self.publication.BINDING).read_bytes(), checkpoint)
        disposition = self.publication.read(self.case.path, Path('.stokowski/settlement.json'))
        self.assertEqual((disposition['session_id'], disposition['phase'], disposition['event'],
                          disposition['target'], disposition['report_posted']),
                         (self.reviewer_attempt, 'complete', 'full-accept', 'publish', True),
                         disposition.get('error'))
        accepted = self.publication.read(self.case.path, self.publication.RECORD)
        self.assertTrue(self.publication.full_accept(accepted['accepted_review'], accepted['binding']))
        self.assertTrue(self.publish_tracking_reply_lost)
        announce = '<!-- stokowski:state {"state": "publish"'
        self.assertEqual(len([c for c in self.comments if c['body'].startswith(announce)]), 1)
        reports = [c for c in self.comments if '<!-- stokowski:acceptance -->' in c['body']]
        self.assertEqual(len(reports), 1)
        self.assertFalse((journal / (self.grant.claim(fixture.OWNER).request_id + '.settled')).exists(),
                         'An intermediate review outcome must keep the claim available to the original publisher')

        trusted = self.composition.remote.read_claim('OffMenu', self.reviewer_attempt, True)
        review_operation = self.composition._linear_operation(trusted.lease.fence, self.reviewer_attempt,
            '_publish_run_report', 'comment', {'body':reports[0]['body']})
        review_receipt = self.exchange('/v1/linear/receipt', {'operation':asdict(review_operation)})
        self.assertEqual((review_receipt['status'], review_receipt['body']['id']), (200, reports[0]['id']))
        verified = {'settlement_sha256':sha256((self.case.path / '.stokowski/settlement.json').read_bytes()).hexdigest(),
                    'operation':asdict(review_operation), 'receipt':review_receipt['body']}
        self.exchange('@attest-publish', {'request_id':'fixture-control-verified-review',
            'fence':asdict(trusted.lease.fence),'previous':self.reviewer_attempt,
            'successor':self.publisher_attempt,'terminal_receipt_sha256':digest(verified)})
        await self.dispatch()
        self.assertEqual(self.exchange('@inspect')['out'].count('publisher-provider'), 1, self.calls[-30:])
        delivered = self.publication.read(self.case.path, self.publication.RECORD)
        self.assertEqual(delivered['publication_receipt']['kind'], 'source-free')
        deliveries = [c for c in self.comments if c['body'] == delivered['source_free_report_body']]
        self.assertEqual(len(deliveries), 1)
        publisher = self.composition.remote.read_claim('OffMenu', self.publisher_attempt, True)
        publication_operation = self.composition._linear_operation(publisher.lease.fence, self.publisher_attempt,
            '_publish_run_report', 'comment', {'body':deliveries[0]['body']})
        self.exchange('@restart')
        published = self.exchange('/v1/linear/receipt', {'operation':asdict(publication_operation)})
        self.assertEqual((published['status'], published['body']['id']), (200, deliveries[0]['id']))
        self.assertEqual(self.issue.state, 'Active')
        terminal = self.publication.read(self.case.path, Path('.stokowski/settlement.json'))
        self.assertEqual((terminal['state'], terminal['phase'], terminal['target']),
                         ('publish', 'transition', 'done'))
        self.assertIsNone(terminal.get('terminal_readback'))
        self.assertNotIn(('/v1/release', False), self.calls)
        released = journal / (self.grant.claim(fixture.OWNER).request_id + '.released')
        self.assertFalse(released.exists())
        return publisher, released

    async def test_marked_investigation_reuses_original_for_authenticated_review_dispatch(self):
        self.require_recipient_runtime()
        await self._source_free_publication_at_terminal_hold()

    def _reopen_native_owner(self):
        old = self.composition.remote
        remote = RemoteAuthority(old.transport, native=old.identity, quota_issuer=old.quota_issuer,
            route=old.routes['OffMenu'], reviewer_route=old.routes['UIF'],
            repository_id=old.repository_id, workspace_id=old.workspace_id,
            project_id=old.project_id, clock=old.clock)
        self.composition = NativeComposition(remote, '/unused-fixture')
        self.composition.installation = lambda: {'assignments':self.entries,
            'workspace_root':str(self.case.path.parent), 'coordinator_epoch':2}
        previous = self.owner
        self.owner = self.orchestrator.Orchestrator(self.case.path.parent / 'workflow.yaml',
            'OffMenu', pool=previous.pool)
        self.owner.workflow = previous.workflow
        self.wire_normal()
        self.assertEqual((self.owner.running, self.owner._tasks, self.owner._last_issues), ({}, {}, {}))

    def _attest_fixture_completion(self, publisher, accepted):
        evidence = {'fence':asdict(publisher.lease.fence),
                    'accepted':accepted, 'receipt_sha256':digest({'fixture':accepted})}
        self.exchange('@attest-completion', {'request_id':'fixture-control-completion',
                      'fact':{'kind':'completion','completion':evidence}})
        return evidence

    async def _tick_recovery(self):
        for _ in range(3):
            await self.owner._reconcile()
            task = self.owner._tasks.get(self.issue.id)
            if task is not None:
                await asyncio.wait_for(asyncio.shield(task), 5)

    async def _test_late_terminal_outcome(self, *, cold, accepted):
        self.require_recipient_runtime()
        publisher, released = await self._source_free_publication_at_terminal_hold(named_workflow=cold)
        if cold:
            self.exchange('@restart')
            self._reopen_native_owner()
        state = 'Done' if accepted else 'Cancelled'
        self.assertIn(state.lower(), {s.lower() for s in self.owner.cfg.terminal_linear_states()})
        current = replace(self.issue, state=state, labels=[])
        self.owner._linear._reader.fetch_issue.return_value = current
        self.owner._linear._reader.fetch_candidate_issues = AsyncMock(return_value=[])
        self.owner._linear.update_issue_state = AsyncMock(side_effect=AssertionError('terminal recovery must be read only'))
        if cold:
            self.owner._linear._reader.fetch_issues_by_states = AsyncMock(
                return_value=[current])
            await self.owner._startup_cleanup()
            self.owner._linear._reader.fetch_issues_by_states.assert_awaited_once()
            self.assertTrue((self.case.path / '.stokowski/settlement.json').is_file())
        else:
            self.owner._last_issues[self.issue.id] = self.issue
        outward = self.exchange('@inspect')
        await self._tick_recovery()
        self.assertFalse(released.exists())
        self.assertNotIn(('/v1/release', False), self.calls)
        evidence = self._attest_fixture_completion(publisher, accepted)
        await self._tick_recovery()
        observed = self.publication.read(self.case.path, Path('.stokowski/settlement.json'))
        self.assertEqual(observed['session_id'], publisher.attempt_id)
        self.assertEqual(observed.get('terminal_readback'), {'id':self.issue.id, 'state':state})
        self.assertTrue(observed.get('terminal_retired'))
        self.assertEqual(self.exchange('@inspect'), outward)
        self.assertEqual(self.calls.count(('/v1/release', False)), 1)
        self.owner._linear.update_issue_state.assert_not_awaited()
        self.assertEqual(decode(released.read_bytes())['completion'], evidence)
        self.assertNotIn(self.issue.id, self.owner.running)
        self.assertNotIn(self.issue.id, self.owner.claimed)
        self.assertNotIn(self.issue.id, self.owner._slot_held)

    async def test_late_terminal_receipt_reconciles_warm_original(self):
        # Codex is unavailable in this protected free-route profile. Exercise
        # the installed native turn entry through author and independent review.
        calls = []
        install = launcher.install_native_runner

        def observe_install(runner, orchestrator, **options):
            self.assertEqual(options['mode'], 'cloudflare')
            self.assertIsNone(options['managed_codex'])
            install(runner, orchestrator, **options)
            self.assertIs(runner.run_turn, orchestrator.run_turn)
            selected = runner.run_turn

            async def observed(*, issue, **kwargs):
                self.assertFalse(options['codex_available'](issue))
                result = await selected(issue=issue, **kwargs)
                calls.append((issue.id, result.session_id, result.status))
                return result

            runner.run_turn = orchestrator.run_turn = observed

        with patch.object(launcher, 'install_native_runner', observe_install):
            await self._test_late_terminal_outcome(cold=False, accepted=True)
        for attempt_id in (self.successor_attempt, self.reviewer_attempt):
            self.assertEqual(calls.count((self.issue.id, attempt_id, 'succeeded')), 1)

        # Present a different protected assignment to the same owner and Worker.
        # Keep the second worker at entry so this assertion measures actual pickup.
        next_issue = replace(self.issue, id='00000000-0000-4000-8000-000000000098',
                             identifier='UIF-2', state='In Progress')
        scope = replace(self.grant.scope, key=replace(self.grant.scope.key, issue_id=next_issue.id))
        checkout = fixture.RealCheckoutTest()
        self.addCleanup(checkout.doCleanups)
        checkout.setUp()
        workspace = self.case.path.parent / next_issue.identifier
        shutil.copytree(checkout.path, workspace)
        grant = replace(checkout.grant, scope=scope, attempts=('next-investigate',),
                        scope_sha256=self.publication.scope(next_issue), expected_coordinator_epoch=2)
        response = self.exchange('@grant-next', {'request_id':'next-issue-grant', 'previous_sha256':None,
            'grant':{'scope':asdict(scope), 'source':asdict(grant.source), 'sessions':['native-session'],
                     'attempt_ids':list(grant.attempts), 'reconstruction_sha256':grant.reconstruction_sha256,
                     'valid_until':int(self.now.timestamp()) + 600, 'allow_provider':True,
                     'allow_comments':False, 'allow_uploads':False, 'review_of':{}}})
        self.assertIn('grant_sha256', response)
        st = workspace.stat()
        self.entries[next_issue.id] = {**checkout.item, 'workspace_binding': {
            'path':str(workspace), 'device':st.st_dev, 'inode':st.st_ino,
            'original_claim_id':grant.claim(fixture.OWNER).request_id},
            'source':asdict(grant.source), 'scope_sha256':grant.scope_sha256,
            'reconstruction_sha256':grant.reconstruction_sha256, 'attempts':list(grant.attempts)}
        policy = launcher._protected_json(Path('/unused-fixture'))
        policy['admissions'][next_issue.id] = {'investigate':{'project':'OffMenu',
            'scope_sha256':grant.scope_sha256, 'attempt':grant.attempts[0],
            'read_paths':['guide.md'], 'write_roots':[]}}
        self.owner._issue_current_state[next_issue.id] = 'investigate'
        self.owner._issue_state_runs[next_issue.id] = 1
        self.owner._announced_states.add((next_issue.id, 'investigate', 1))
        self.owner._linear._reader.fetch_candidate_issues = AsyncMock(return_value=[next_issue])
        self.owner._load_workflow = lambda: []
        self.owner._refresh_management_holds = AsyncMock()
        entered = []
        async def record_entry(owner, issue, attempt):
            entered.append(self.composition.current(issue.id))
        with patch.object(self.orchestrator.Orchestrator, '_run_worker', record_entry):
            await self.owner._tick()
            await asyncio.gather(*self.owner._tasks.values())
        self.assertEqual(len(entered), 1)
        self.assertEqual((entered[0].lease.fence.scope, entered[0].attempt_id), (scope, grant.attempts[0]))

    async def test_late_terminal_cancellation_reconciles_cold_original(self):
        await self._test_late_terminal_outcome(cold=True, accepted=False)

    async def test_late_terminal_scope_change_preserves_original(self):
        self.require_recipient_runtime()
        publisher, released = await self._source_free_publication_at_terminal_hold()
        self.owner._last_issues[self.issue.id] = self.issue
        self._attest_fixture_completion(publisher, True)
        outward = self.exchange('@inspect')
        await self._tick_recovery()
        self.assertFalse(released.exists())  # A completion cannot supply the tracker observation.
        self.owner._linear._reader.fetch_issue.return_value = replace(self.issue, state='Done', title='Changed scope')
        await self._tick_recovery()
        observed = self.publication.read(self.case.path, Path('.stokowski/settlement.json'))
        self.assertEqual(observed['session_id'], publisher.attempt_id)
        self.assertIsNone(observed.get('terminal_readback'))
        self.assertFalse(released.exists())
        self.assertNotIn(('/v1/release', False), self.calls)
        self.assertEqual(self.exchange('@inspect'), outward)

    async def test_late_terminal_does_not_accept_a_changed_local_publication(self):
        self.require_recipient_runtime()
        publisher, released = await self._source_free_publication_at_terminal_hold()
        self.owner._last_issues[self.issue.id] = self.issue
        self.owner._linear._reader.fetch_issue.return_value = replace(self.issue, state='Done')
        self._attest_fixture_completion(publisher, True)
        original = self.publication.read(self.case.path, self.publication.RECORD)
        changed = {**original, 'source_free_report_body': 'Different report bytes'}
        self.publication.save(self.case.path, self.publication.RECORD, changed)
        outward = self.exchange('@inspect')
        await self._tick_recovery()
        self.assertEqual(self.publication.read(self.case.path, self.publication.RECORD), changed)
        self.assertFalse(released.exists())
        self.assertNotIn(('/v1/release', False), self.calls)
        self.assertEqual(self.exchange('@inspect'), outward)

    async def test_late_terminal_recovers_after_native_retirement_is_saved(self):
        self.require_recipient_runtime()
        publisher, released = await self._source_free_publication_at_terminal_hold()
        self.owner._last_issues[self.issue.id] = self.issue
        terminal = replace(self.issue, state='Done')
        self.owner._linear._reader.fetch_issue.return_value = terminal
        evidence = self._attest_fixture_completion(publisher, True)
        outward = self.exchange('@inspect')
        with patch.object(self.composition, 'record_settled', side_effect=OSError('fixture receipt write interrupted')) as blocked:
            await self._tick_recovery()
            self.assertTrue(blocked.called)
        record_path = Path('.stokowski/settlement.json')
        settled = self.publication.read(self.case.path, record_path)
        self.assertTrue(settled['terminal_retired'])
        self.assertFalse(released.exists())
        self.exchange('@restart')
        self._reopen_native_owner()
        self.owner._linear._reader.fetch_issue.return_value = terminal
        await self._tick_recovery()
        self.assertEqual(self.publication.read(self.case.path, record_path), settled)
        self.assertEqual(self.exchange('@inspect'), outward)
        self.assertEqual(self.calls.count(('/v1/release', False)), 1)
        self.assertEqual(decode(released.read_bytes())['completion'], evidence)

    async def test_unregistered_issue_cannot_reach_any_native_worker_effect(self):
        self.start_worker(recovered=False)
        self.entries.clear()
        self.wire_normal()
        self.assertIsNone(await self.dispatch())
        self.assertFalse(self.owner.claimed or self.owner.running)
        self.assertFalse((self.case.path / '.stokowski').exists())
        self.assertEqual(self.calls, [])
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})

    async def test_ordinary_claim_uses_the_pinned_dispatch_and_worker(self):
        self.start_worker(recovered=False)
        self.wire_normal()
        self.assertIsNotNone(await self.dispatch(), self.calls)
        self.assertEqual(self.exchange('@inspect')['out'].count('provider'), 1)
        self.assertIn(('/v1/send', False), self.calls)
        self.assertFalse(any(path.startswith('/v1/recovery/') for path, _ in self.calls))

    async def test_fresh_protected_ordinary_turn_has_no_public_announcement(self):
        from uif.stokowski_cloudflare.native_provisioned_assignments import AssignmentView
        from uif.stokowski_cloudflare.stock_codex import StockCodexBinding, StockCodexRoute
        self.issue.state = 'Ready'
        for name, contents in {
            '.node-version': '24.10.0\n',
            'package.json': '{"name":"fixture","version":"1.0.0","packageManager":"npm@11.6.0"}\n',
            'package-lock.json': ('{"name":"fixture","version":"1.0.0","lockfileVersion":3,'
                                  '"packages":{"":{"name":"fixture","version":"1.0.0"}}}\n'),
        }.items():
            (self.case.path / name).write_text(contents)
        self.case.git('add', '.node-version', 'package.json', 'package-lock.json')
        self.case.git('commit', '-m', 'Real pinned Node toolchain fixture')
        head = self.case.git('rev-parse', 'HEAD')
        source = replace(self.grant.source, head=head, base=head, tree=self.case.git('rev-parse', 'HEAD^{tree}'))
        self.grant = replace(self.grant, source=source, attempts=('ordinary-fixture-investigate',))
        self.case.item['prepared_tree_sha256'] = fixture.workspace_recovery_digest(self.case.path)
        self.owner._announced_states.clear()
        self.owner._issue_current_state[self.issue.id] = 'investigate'
        self.owner.workflow.config.states = {'investigate': self.config.StateConfig(
            name='investigate', runner='codex', permission_mode='plan', session='fresh', model='fixture-model')}
        self.start_worker(recovered=False, no_write=True)
        stock = StockCodexBinding.__new__(StockCodexBinding)
        stock.auth_scope_id = 'fixture-native'
        stock.route = StockCodexRoute('fixture-model', 'fixture-user', 'pro')
        previous = self.composition.remote
        remote = RemoteAuthority(previous.transport, native=fixture.OWNER, quota_issuer=None, route=None,
            repository_id=self.grant.scope.repository_id, workspace_id=self.grant.scope.key.workspace_id,
            project_id=self.grant.scope.key.project_id, clock=lambda: self.now)
        self.composition.remote = remote
        self.composition.managed_codex = stock
        bound_grant = replace(self.grant, expected_grant_sha256=self.grant_sha256)
        assignment = self.entries[self.issue.id]
        admissions = {'investigate': {'project': 'OffMenu', 'scope_sha256': self.scope,
                                      'attempt': self.grant.attempts[0], 'read_paths': [], 'write_roots': []}}
        envelope = {'project': 'OffMenu', 'assignment': assignment, 'admissions': admissions,
                    'grant_sha256': self.grant_sha256}
        self.enterContext(patch.object(self.composition, '_provisioned_record', return_value=envelope))
        self.composition.installation = lambda: {
            'assignments': AssignmentView({}, lambda _: envelope, lambda: []),
            'coordinator_epoch': 2, 'workspace_id': self.grant.scope.key.workspace_id,
            'workspace_root': str(self.case.path.parent)}

        async def fake_stock_send(*, journal, attempt, attempt_id, prompt, **kwargs):
            self.assertIn('Bounded assessment', prompt)
            self.assertIn(bound_grant.source.head, prompt)
            async def invoke():
                self.assertEqual(attempt_id, bound_grant.attempts[0])
                original_id = bound_grant.claim(fixture.OWNER).request_id
                directory = self.case.path / '.git/uif-original-effects'
                evidence = decode((directory / (original_id + '.ordinary-start')).read_bytes())
                self.assertEqual(evidence['attempt_id'], attempt_id)
                self.assertEqual(evidence['state'], 'investigate')
                self.assertEqual(evidence['run'], 1)
                sends.append(attempt_id)
                attempt.session_id = attempt_id
                attempt.status = 'succeeded'
                attempt.result_text = 'Synthetic read-only investigation result.'
                return attempt
            return await journal(invoke=invoke, stock_thread_id='0f473a06-88e1-4d8e-9fd3-0c9f085e95cf')

        prepare = self.enterContext(patch.object(self.orchestrator.bootstrap_mod, 'prepare_pinned_node',
            side_effect=AssertionError('read-only plan entered native package bootstrap')))
        self.wire_normal(ordinary=True)
        sends = []
        self.enterContext(patch.object(StockCodexBinding, 'ready', return_value=object()))
        self.enterContext(patch.object(stock, 'dispatch', new=AsyncMock(side_effect=fake_stock_send)))
        self.assertIsNotNone(await self.dispatch(), self.calls)
        self.assertEqual(sends, list(bound_grant.attempts))
        prepare.assert_not_called()
        self.assertFalse((self.case.path / 'node_modules').exists())
        self.assertNotIn((self.issue.id, 'investigate', 1), self.owner._announced_states)
        evidence = self.case.path / '.git/uif-original-effects'
        self.assertEqual(len(list(evidence.glob('*.codex-result'))), 1)
        self.assertFalse(any(path.startswith('/v1/linear/') for path, _ in self.calls), self.calls)
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        # Unrelated owners/preparations retain exactly the stock call path.
        prepare.side_effect = None
        prepare.return_value = {'fixture': 'ordinary bootstrap path'}
        self.assertEqual(await self.owner._prepare_project_environment(self.case.path, {}),
                         prepare.return_value)
        prepare.assert_called_once_with(self.case.path, {})

    def require_recipient_runtime(self):
        from uif.stokowski_cloudflare.native import NativeTurnBinding
        if ('prepare_turn_thread' not in NativeTurnBinding.__dataclass_fields__
                or not hasattr(launcher, '_recipient_native_prologue')
                or not hasattr(NativeComposition, 'recipient_assignment')):
            self.skipTest('recipient launcher, composition and owner-thread bridge must all be wired')
        if sha256((self.shelf / 'orchestrator.py').read_bytes()).hexdigest() != RECIPIENT_NATIVE_POSTIMAGE:
            self.skipTest('select the pinned native postimage with retained recipient restart cleanup')
        self.assertIn('verified_assessment_report', signature(
            self.orchestrator.Orchestrator._publish_run_report).parameters)

    async def test_exact_recovered_winner_reaches_provider_and_report_and_refuses_copied_thread(self):
        self.require_recipient_runtime()
        self.start_worker(recovered=True)
        self.wire_normal()
        self.assertIsNotNone(self.composition._verified_assessment_report_sink)
        from uif.stokowski_cloudflare.client import WorkersAIClient

        complete = WorkersAIClient.complete
        failures = []

        def compete(client, **options):
            transport = self.composition.remote.transport

            def steal():
                try:
                    transport.request('/v1/send', {'intent': {}})
                except Hold as refused:
                    failures.append(str(refused))
            sibling = Thread(target=copy_context().run, args=(steal,))
            sibling.start()
            sibling.join(3)
            self.assertFalse(sibling.is_alive())
            return complete(client, **options)

        with patch.object(WorkersAIClient, 'complete', compete):
            self.assertIsNotNone(await self.dispatch(), self.calls)
        self.assertEqual(self.exchange('@inspect'), {'out': ['provider', 'linear'], 'effects': 2})
        self.assertRegex(failures.pop(), 'authority_recovery_.*thread|authority_recovery_selected_task')
        self.assertEqual(failures, [])
        self.assertEqual(self.calls.count(('/v1/recovery/enter', False)), 1)
        self.assertEqual(self.calls.count(('/v1/send', True)), 1)
        self.assertEqual(self.calls.count(('/v1/linear/comment', True)), 1)
        self.assertNotIn(('/v1/claim/attempt', False), self.calls)
        settlement = json.loads((self.case.path / '.stokowski/settlement.json').read_bytes())
        self.assertEqual(settlement['post_disposition']['target'], 'investigate')
        originals = (self.effects['/v1/send']['operation'], self.effects['/v1/linear/comment'])
        self.assertEqual([original['fence'] for original in originals], [self.expected_fence] * 2)
        self.exchange('@restart')
        for original in originals:
            observed = self.exchange('/v1/original', {'operation': original})
            self.assertEqual(observed['body']['terminal']['operation'], original)
            self.assertEqual(observed['body']['terminal']['status'], 'verified')
        self.assertEqual(self.exchange('@inspect'), {'out': ['provider', 'linear'], 'effects': 2})

    async def test_recovered_claim_cannot_reenter_after_uncertain_original(self):
        self.require_recipient_runtime()
        self.start_worker(recovered=True)
        self.wire_normal()
        self.lost = True
        await self.dispatch()
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertFalse((self.case.path / '.stokowski').exists())
        self.assertEqual(self.calls.count(('/v1/recovery/enter', False)), 1)
        self.exchange('@restart')
        self.owner._tasks.clear()
        self.owner.running.clear()
        self.owner.claimed.clear()
        self.lost = False
        await self.dispatch()
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertEqual(self.calls.count(('/v1/recovery/enter', False)), 1)

    async def test_paused_recovered_attempt_never_enters(self):
        self.require_recipient_runtime()
        self.start_worker(recovered=True)
        self.wire_normal()
        self.owner.pool.is_paused = lambda _: True
        self.assertIsNone(await self.dispatch())
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertNotIn(('/v1/recovery/enter', False), self.calls)

    async def test_stopped_recovered_epoch_never_enters(self):
        self.require_recipient_runtime()
        self.start_worker(recovered=True)
        self.wire_normal()
        self.exchange('@stop')
        self.assertIsNone(await self.dispatch())
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertNotIn(('/v1/recovery/enter', False), self.calls)

    async def test_unavailable_quota_leaves_recovered_original_unentered(self):
        self.require_recipient_runtime()
        self.start_worker(recovered=True)
        self.wire_normal()
        self.exchange('@drop-quota')
        self.assertIsNone(await self.dispatch())
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertNotIn(('/v1/recovery/enter', False), self.calls)

    async def test_running_normal_discovery_recovers_admission_without_restart(self):
        self.require_recipient_runtime()
        self.start_worker(recovered=True)
        self.wire_normal()
        self.exchange('@drop-quota')
        discovery = self.composition.options()['provider_discovery']
        discovery.interval = discovery.timeout = 0.15
        route_id = 'workers-ai-offmenu'

        async def wait_for(predicate):
            async with asyncio.timeout(4):
                while not predicate():
                    await asyncio.sleep(0.01)

        async def normal():
            self.assertTrue(discovery.active)
            await wait_for(lambda: discovery.status()[0][1] != 'not-observed')
            self.assertIsNone(discovery.observed(route_id))
            self.assertIsNone(await self.dispatch())
            self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
            self.assertNotIn(('/v1/recovery/enter', False), self.calls)

            self.exchange('@restore-quota')
            await wait_for(lambda: discovery.observed(route_id) is not None)
            self.assertTrue(discovery.active)
            self.assertIsNotNone(await self.dispatch(), self.calls)
            self.assertEqual(self.exchange('@inspect'), {'out': ['provider', 'linear'], 'effects': 2})
            self.assertEqual(self.calls.count(('/v1/recovery/enter', False)), 1)

        await discovery.run(normal)

    async def test_replaced_registered_task_cannot_enter_or_prepare_workspace(self):
        self.require_recipient_runtime()
        self.start_worker(recovered=True)
        self.wire_normal()
        self.assertTrue(self.owner._claim_slot(self.issue.id))
        self.owner._dispatch(self.issue)
        original = self.owner._tasks[self.issue.id]
        self.owner._tasks[self.issue.id] = asyncio.current_task()
        await asyncio.wait_for(original, 5)
        self.assertEqual(self.exchange('@inspect'), {'out': [], 'effects': 0})
        self.assertFalse((self.case.path / '.stokowski').exists())
        self.assertNotIn(('/v1/recovery/enter', False), self.calls)
