import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Miniflare } from 'miniflare';
import { canonical, digest, digestBytes, wire, models, day, identity } from '../protocol.mjs';
import { prepareChatToolCall } from '../chat-tool-envelope.mjs';

// Real local workerd + SQLite DO. JWKS, quota and physical provider routing use isolated fixtures. All
// network egress is intercepted; no provider, Access or production calls occur.
for (const fresh of [false, true]) test(fresh
  ? 'workerd permits one fresh native dispatch and exact provider send across restart'
  : 'workerd enforces signed Access app identity, issue claim CAS, and durable stop across restart', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'uif-authority-test-')),
    root = fileURLToPath(new URL('../', import.meta.url));
  const rsa = await crypto.subtle.generateKey(
    {
      name: 'RSASSA-PKCS1-v1_5',
      hash: 'SHA-256',
      modulusLength: 2048,
      publicExponent: new Uint8Array([1, 0, 1]),
    },
    false,
    ['sign', 'verify'],
  );
  const jwk = {
    ...(await crypto.subtle.exportKey('jwk', rsa.publicKey)),
    kid: 'test-key',
    alg: 'RS256',
    use: 'sig',
  };
  const issuer = 'https://test-fixture.cloudflareaccess.com',
    aud = '4'.repeat(64),
    t = Math.floor(Date.now() / 1000);
  const roles = ['native', 'morgan', 'control', 'quota'],
    clients = roles.map((_, i) => String(i + 1).repeat(32) + '.access');
  const peers = Object.fromEntries(roles.map((r, i) => [clients[i], { role: r, session_id: r + '-s' }]));
  const route = {
    account_id: 'a'.repeat(32),
    model: '@cf/zai-org/glm-4.7-flash',
    gateway_id: 'fixture',
    credential_epoch_sha256: 'e'.repeat(64),
  };
  const projection = {
    route,
    utc_day: day(t),
    covered_through: t,
    valid_until: t + 180,
    upper: 0,
    gap_upper: 0,
    free_standard_no_fallback: true,
    completeness_verified: true,
  };
  let physical = 0, openRouterSends = 0, quoteBound = false;
  const openRouterRoute = { provider: 'openrouter', model: 'baidu/ernie-5.5-flash-preview:free',
    upstream: 'baidu', account: 'fixture-openrouter', credentialEpoch: '7'.repeat(64) };

  const newPath = 'docs/public-fixture.md',
    contents = 'bounded public fixture\n',
    toolId = 'fixture-create';
  const tool = {
    id: toolId,
    type: 'function',
    function: { name: 'create_file', arguments: JSON.stringify({ path: newPath, content: contents }) },
  };
  const c = {
    authority_id: 'authority',
    quota_authority_id: 'quota',
    deployment_sha256: 'a'.repeat(64),
    policy_sha256: 'b'.repeat(64),
    repository_id: '1',
    workspace_id: crypto.randomUUID(),
    project_id: crypto.randomUUID(),
    peers,
    route,
    quota_verification_sha256: 'd'.repeat(64),
    lease_seconds: 300,
  };
  const make = () =>
    new Miniflare({
      modules: true,
      scriptPath: join(root, 'worker.mjs'),
      modulesRoot: root,
      compatibilityDate: '2026-07-30',
      durableObjects: { AUTHORITY: { className: 'SharedAuthority', useSQLite: true } },
      durableObjectsPersist: dir,
      bindings: {
        AUTHORITY_CONFIG: JSON.stringify(c),
        ACCESS_ISSUER: issuer,
        ACCESS_AUD: aud,
        WORKERS_AI_TOKEN: 'worker-test',
        OPENROUTER_ROUTE: JSON.stringify(openRouterRoute),
        OPENROUTER_TOKEN: 'openrouter-fixture',
      },
      serviceBindings: {
        OPENROUTER_VERIFIER: async (req) => {
          assert.equal(req.headers.get('Authorization'), null);
          const subject = await req.json();
          const statementHash = quoteBound ? await digest(subject) : '0'.repeat(64);
          if (req.url === 'https://openrouter-verifier.internal/v1/quote/read') {
            assert.deepEqual(Object.keys(subject).sort(), ['operation', 'route']);
            const window = (kind, limit, resetsAt) => ({
              kind, limit, resetsAt, coveredThrough: t, usedUpper: 0, outsideUnsettled: 0,
            });
            return Response.json({ statementHash, quote: { route: subject.route,
              payloadSHA256: subject.operation.payload_sha256, observedAt: t, validUntil: t + 60,
              keyCapZeroIncludingBYOK: true, exactEndpointZeroCost: true,
              publicDataOnly: true, coverageComplete: true,
              windows: [window('minute', 20, t + 60), window('day', 1000, t + 60)] } });
          }
          assert.equal(req.url, 'https://openrouter-verifier.internal/v1/settlement/read');
          assert.equal(subject.responseId, 'gen-workerd-fixture');
          return Response.json({ statementHash, receiptSha256: '6'.repeat(64),
            consumedRequests: 1, zeroChargeIncludingBYOK: true });
        },
        QUOTA_VERIFIER: async (req) => {
          assert.equal(req.url, 'https://quota.internal/v1/observation/read');
          const { source_receipt_sha256 } = await req.json();
          return Response.json({
            binding_sha256: c.quota_verification_sha256,
            source_receipt_sha256,
            projection,
            coverage: 'entire-account-all-routes-from-utc-midnight',
            gap_evidence_sha256: '9'.repeat(64),
            checkpoint: { sha256: '3'.repeat(64), opening_sha256: '4'.repeat(64),
              unresolved_upper: 0, opening_upper: 0 },
          });
        },
      },
      outboundService: async (req) => {
        if (req.url === 'https://api.cloudflare.com' + wire(route).path) {
          physical++;
          if (fresh) {
            assert.equal(req.headers.get('uif-dispatch-permit'), null);
            assert.equal(req.headers.get('CF-Access-Jwt-Assertion'), null);
          }
          assert.equal(req.headers.get('authorization'), 'Bearer worker-test');
          return Response.json(
            {
              model: route.model,
              choices: [{ message: { tool_calls: [tool] } }],
              usage: { neurons: 1 },
            },
            { headers: { 'cf-aig-log-id': 'local-workerd-fixture' } },
          );
        }
        if (new URL(req.url).origin === 'https://openrouter.ai') {
          assert.equal(req.headers.get('Authorization'), 'Bearer openrouter-fixture');
          assert.equal(req.headers.get('CF-Access-Jwt-Assertion'), null);
          if (req.url.endsWith('/key')) return Response.json({ data: { limit: 0, limit_remaining: 0,
            include_byok_in_limit: true, free_model_daily_requests: { used: 0, limit: 1000, remaining: 1000 } } });
          const id = 'gen-workerd-fixture', model = openRouterRoute.model;
          if (req.url.endsWith('/chat/completions')) {
            openRouterSends++;
            assert.equal(req.method, 'POST');
            const request = await req.json();
            assert.equal(request.model, model);
            assert.equal(request.provider.allow_fallbacks, false);
            assert.equal(Object.hasOwn(request, 'tools'), false);
            return Response.json({ id, model, choices: [{ finish_reason: 'stop',
              message: { role: 'assistant', content: 'Bounded fixture result' } }] });
          }
          assert.equal(req.url, 'https://openrouter.ai/api/v1/generation?id=' + id);
          return Response.json({ data: { id, model, provider_name: 'Baidu',
            cancelled: false, streamed: false, is_byok: false, total_cost: 0, usage: 0,
            upstream_inference_cost: null } });
        }
        assert.equal(req.url, issuer + '/cdn-cgi/access/certs');
        return Response.json({ keys: [jwk] });
      },
    });
  let instance = make();
  try {
    const sign = async (role, extra = {}, header = { alg: 'RS256', typ: 'JWT', kid: jwk.kid }) => {
      const payload = {
        type: 'app',
        aud: [aud],
        exp: t + 600,
        iat: t - 1,
        iss: issuer,
        common_name: clients[roles.indexOf(role)],
        sub: '',
        ...extra,
      };
      const bytes = [header, payload]
        .map((x) => Buffer.from(JSON.stringify(x)).toString('base64url'))
        .join('.');
      return (
        bytes +
        '.' +
        Buffer.from(
          await crypto.subtle.sign('RSASSA-PKCS1-v1_5', rsa.privateKey, new TextEncoder().encode(bytes)),
        ).toString('base64url')
      );
    };
    const tokens = Object.fromEntries(await Promise.all(roles.map(async (r) => [r, await sign(r)])));
    const call = (jwt, path, body, permit) =>
      instance.dispatchFetch('https://fixture.test/v1/' + path, {
        method: body ? 'POST' : 'GET',
        headers: { 'CF-Access-Jwt-Assertion': jwt, 'content-type': 'application/json',
          ...(permit === undefined ? {} : { 'uif-dispatch-permit': permit }) },
        body: body && JSON.stringify(body),
      });
    assert.equal(
      (
        await instance.dispatchFetch('https://fixture.test/v1/status', {
          headers: { 'x-role': 'control', 'cf-access-client-id': clients[2] },
        })
      ).status,
      401,
    );
    for (const audience of [aud, ['other-audience', aud]]) {
      const response = await call(await sign('native', { aud: audience }), 'status');
      assert.equal(response.status, 200);
      assert.equal((await response.json()).stopped, true);
    }
    for (const bad of [
      { sub: 'human' },
      { iss: 'https://elsewhere.test' },
      { type: 'org' },
      { iat: t + 10 },
      { aud: 'wrong' },
      { aud: aud + ' ' },
      { aud: ['wrong'] },
      { aud: [] },
      { aud: [aud, null] },
      { aud: undefined },
      { aud: { aud } },
      { exp: t - 1 },
      { nbf: t + 10 },
      { aud, common_name: 'unregistered.access' },
    ]) {
      const response = await call(await sign('native', bad), 'status');
      assert.equal(response.status, 403);
      assert.deepEqual(await response.json(), { error: 'access_service_identity_invalid' });
    }
    const badsig = tokens.native.split('.');
    badsig[2] = (badsig[2][0] === 'A' ? 'B' : 'A') + badsig[2].slice(1);
    assert.equal((await call(badsig.join('.'), 'status')).status, 401);
    assert.equal(
      (await call(await sign('native', {}, { alg: 'none', kid: jwk.kid, typ: 'JWT' }), 'status')).status,
      401,
    );
    let r = await call(tokens.native, 'status');
    assert.equal(r.status, 200);
    assert.equal((await r.json()).stopped, true);
    const stage = 'uif1313-normal-fixture';
    const ctl = { request_id: 'go', expected_coordinator_epoch: 1, stopped: false,
      startup: { stage, session_id: peers[clients[0]].session_id, evidence_sha256: '8'.repeat(64),
        coordinator_epoch: 2, previous_request_id: null } };
    const challenge = { unit: 'stokowski-foo.service', stage, nonce: 'fixture-restart' };
    assert.equal((await call(tokens.native, 'control', ctl)).status, 403);
    assert.equal((await call(tokens.control, 'control', ctl)).status, 200);
    const startup = await call(tokens.native, 'startup/read', challenge);
    assert.equal(startup.status, 200);
    assert.equal((await startup.json()).nonce, challenge.nonce);
    assert.equal((await call(tokens.morgan, 'startup/read', challenge)).status, 403);
    const scope = {
      repository_id: c.repository_id,
      key: { workspace_id: c.workspace_id, project_id: c.project_id, issue_id: crypto.randomUUID() },
    };
    const source = {
      repository: 'maldous/offmenu',
      branch: 'develop',
      base: '1'.repeat(40),
      head: '2'.repeat(40),
      tree: '3'.repeat(40),
    };
    const admissionStatus = await (await call(tokens.native, 'status')).json();
    const candidateRead = {
      installation_sha256: admissionStatus.installation_sha256,
      expected_coordinator_epoch: admissionStatus.coordinator_epoch,
      candidates: [{ project: 'OffMenu', issue_id: scope.key.issue_id, source }],
    };
    const candidateReply = await call(tokens.native, 'candidate/read', candidateRead);
    assert.equal(candidateReply.status, 200);
    assert.deepEqual(await candidateReply.json(), {
      installation_sha256: admissionStatus.installation_sha256,
      coordinator_epoch: admissionStatus.coordinator_epoch,
      stopped: false,
      candidates: [{ project: 'OffMenu', issue_id: scope.key.issue_id, source, scope,
        disposition: 'unclaimed' }],
    });
    assert.equal((await call(tokens.morgan, 'candidate/read', candidateRead)).status, 403);
    assert.equal((await call(tokens.native, 'candidate/read', {
      ...candidateRead, expected_coordinator_epoch: 1,
    })).status, 409);
    assert.equal((await call(tokens.native, 'candidate/read', {
      ...candidateRead,
      candidates: [candidateRead.candidates[0], {
        ...candidateRead.candidates[0], source: { ...source, head: '9'.repeat(40) },
      }],
    })).status, 400);
    const attempt = fresh ? 'cf-intake-' + 'c'.repeat(64) + '-assess' : 'one';
    const firstIntent = 'a'.repeat(64);
    const grant = {
      scope,
      source,
      reconstruction_sha256: 'c'.repeat(64),
      valid_until: t + 500,
      attempt_ids: [attempt],
      sessions: fresh ? ['native-s'] : ['native-s', 'morgan-s'],
      ...(fresh ? {fresh_assessment: {attempt_id: attempt, first_intent_sha256: firstIntent}} : {}),
      allow_provider: true,
      result_retention: {
        max_response_bytes: 65536,
        max_retained_results: 16,
        readers: ['native-s', 'morgan-s', 'control-s'],
        evidence_sha256: 'a'.repeat(64),
      },
      allow_comments: false,
      allow_uploads: false,
      review_of: {},
    };
    assert.equal(
      (await call(tokens.control, 'grant', { request_id: 'grant', previous_sha256: null, grant }))
        .status,
      200,
    );
    const claim = {
      request_id: 'claim',
      scope,
      source,
      expected_coordinator_epoch: 2,
      attempt_id: attempt,
      reconstruction_sha256: grant.reconstruction_sha256,
    };
    const lookup = {...claim};
    delete lookup.request_id;
    const inspect = (role, body = lookup) =>
      call(tokens[role], 'native/assignment/read', body);
    const refusal = async (role, error, body = lookup) =>
      assert.deepEqual(await (await inspect(role, body)).json(), {error});
    await refusal('morgan', 'peer_role_not_granted');
    await refusal('control', 'peer_role_not_granted');
    assert.equal((await call(badsig.join('.'), 'native/assignment/read', lookup)).status, 401);
    await refusal('native', 'scope_or_source_unbound',
      {...lookup, scope:{...scope, repository_id:'unbound'}});
    await refusal('native', 'issue_grant_missing',
      {...lookup, scope:{...scope, key:{...scope.key, issue_id:crypto.randomUUID()}}});
    await refusal('native', 'issue_grant_not_current',
      {...lookup, source:{...source, head:'9'.repeat(40)}});
    await refusal('native', 'admission_stopped_or_epoch_changed',
      {...lookup, expected_coordinator_epoch:1});
    const observedStatus = await (await call(tokens.native,'status')).json();
    if (fresh) {
      await refusal('native', 'native_assignment_original_unverified');
    } else {
      const observation = {authority:identity(c, peers[clients[0]]),
        installation_sha256:observedStatus.installation_sha256,
        coordinator_epoch:2, state:'unclaimed'};
      assert.deepEqual(await (await inspect('native')).json(), observation);
      assert.deepEqual(await (await call(tokens.native,'claim/read', {
        project:'OffMenu', identifier:scope.key.issue_id, by_attempt:false,
      })).json(), {error:'claim_absent'});
      await refusal('native', 'native_assignment_original_unverified',
        {...lookup, reconstruction_sha256:'9'.repeat(64)});
    }
    // Separate Linear issue; no native call after the initial claim.
    const recoveryScope = { ...scope, key: { ...scope.key, issue_id: crypto.randomUUID() } };
    const priorRole = fresh ? 'morgan' : 'native', recipient = fresh ? 'native' : 'morgan';
    const recoveryGrant = { ...grant, scope: recoveryScope, attempt_ids: ['unstarted','unstarted-next'],
      sessions: ['native-s', 'morgan-s'] };
    delete recoveryGrant.fresh_assessment;
    assert.equal((await call(tokens.control, 'grant', { request_id: 'grant-unstarted',
      previous_sha256: null, grant: recoveryGrant })).status, 200);
    const claimResponse = await call(tokens[priorRole], 'claim', { ...claim, request_id: 'claim-unstarted',
      scope: recoveryScope, attempt_id: 'unstarted' });
    assert.equal(claimResponse.status, 200);
    const { lease: current } = await claimResponse.json();
    const recoveryLookup = {...lookup, scope:recoveryScope, attempt_id:'unstarted'};
    if (priorRole === 'native')
      assert.equal((await (await inspect('native', recoveryLookup)).json()).state, 'owned');
    else
      await refusal('native', 'owner_not_current', recoveryLookup);

    const revoke = { request_id: 'revoke-unstarted', fence: current.fence, unstarted_attempt_id: 'unstarted' };
    assert.equal((await call(tokens.morgan, 'revoke', revoke)).status, 403);
    assert.equal((await call(tokens.control, 'revoke', revoke)).status, 200);
    const handoff = { current, successor_session: recipient + '-s', expected_coordinator_epoch: 2,
      quiesced_sha256: '8'.repeat(64), reconstruction_sha256: recoveryGrant.reconstruction_sha256,
      recovery: { revocation_id: revoke.request_id, attempt_id: 'unstarted' } };
    assert.equal((await call(tokens.control, 'attest', { request_id: 'witness-unstarted',
      fact: { kind: 'handoff', ...handoff } })).status, 200);
    const recoveryResponse = await call(tokens[recipient], 'handoff', { request_id: 'receive-unstarted', ...handoff });
    assert.equal(recoveryResponse.status, 200);
    const assignment = await recoveryResponse.json();
    assert.equal(assignment.attempt_id, 'unstarted');
    assert.equal(assignment.lease.fence.owner_session, recipient + '-s');
    assert.equal(assignment.lease.fence.generation, 2);
    assert.equal(physical, 0);

    if (recipient === 'native') {
      const status = await (await call(tokens.native,'status')).json();
      const entry = {current:assignment.lease, attempt_id:assignment.attempt_id, original:{
        installation_sha256:status.installation_sha256, session_id:'native-s',
        request_id:assignment.request_id, request_sha256:assignment.request_sha256}};
      assert.equal((await call(tokens.morgan,'recovery/enter',entry)).status,403);
      assert.deepEqual(await (await call(tokens.native,'recovery/observe',entry)).json(),{entered:false});
      const {permit} = await (await call(tokens.native,'recovery/enter',entry)).json();
      assert.match(permit,/^[0-9a-f]{64}$/);
      await instance.dispose();
      instance = make();
      assert.deepEqual(await (await call(tokens.native,'recovery/observe',entry)).json(),{entered:true});
      assert.deepEqual(await (await call(tokens.native,'recovery/enter',entry)).json(),{entered:false});
      const advance = {request_id:'recover-advance', current:assignment.lease,
        expected_attempt_id:assignment.attempt_id,attempt_id:'unstarted-next'};
      assert.equal((await call(tokens.control,'attempt/attest',{request_id:'approve-recovered-next',
        fence:assignment.lease.fence,previous:advance.expected_attempt_id,successor:advance.attempt_id,
        terminal_receipt_sha256:'a'.repeat(64)})).status,200);
      assert.equal((await call(tokens.native,'claim/attempt',advance)).status,403);
      assert.equal((await call(tokens.native,'claim/attempt',advance,permit)).status,200);
    }

    const freshId = (scope) => digest({claim:scope, recovery:grant.reconstruction_sha256,
      authority:identity(c, peers[clients[0]]), epoch:2});
    if (fresh) {
      assert.equal((await call(tokens.native, 'claim', claim)).status, 409);
      claim.request_id = await freshId(scope);
      claim.first_intent_sha256 = firstIntent;
      assert.equal((await call(tokens.morgan, 'claim', claim)).status, 403);
      assert.equal((await call(tokens.native, 'claim/observe', claim)).status, 404);
    }
    const race = await Promise.all(
      (fresh ? ['native'] : ['native', 'morgan']).map((role) => call(tokens[role], 'claim', claim)),
    );
    assert.deepEqual(race.map((x) => x.status).sort(), fresh ? [200] : [200, 409]);
    const i = race.findIndex((x) => x.status === 200),
      jwt = tokens[['native', 'morgan'][i]],
      original = await race[i].json();
    if (!fresh) {
      const routerScope = { ...scope, key: { ...scope.key, issue_id: crypto.randomUUID() } };
      const routerAttempt = 'openrouter-one';
      const routerGrant = { ...grant, scope: routerScope, sessions: ['native-s'], attempt_ids: [routerAttempt] };
      assert.equal((await call(tokens.control, 'grant', { request_id: 'router-grant',
        previous_sha256: null, grant: routerGrant })).status, 200);
      const claimed = await call(tokens.native, 'claim', { ...claim, request_id: 'router-claim',
        scope: routerScope, attempt_id: routerAttempt });
      assert.equal(claimed.status, 200);
      const { lease } = await claimed.json();
      const input = { route: openRouterRoute, attempt: routerAttempt, originalId: '4'.repeat(64),
        deadline: t + 45, maxOutputTokens: 256, messages: [{ role: 'user', content: 'Fixture' }],
        tools: [] };
      const sealed = await prepareChatToolCall(input);
      const op = { fence: lease.fence, original_id: sealed.originalId, payload_sha256: sealed.payloadSHA256 };
      const body = { operation: op, input };
      assert.equal((await call(tokens.morgan, 'provider/openrouter', body)).status, 403);
      assert.equal((await call(tokens.native, 'provider/openrouter', { ...body, credential: 'injected' })).status, 400);
      const unbound = await call(tokens.native, 'provider/openrouter', body);
      assert.deepEqual(await unbound.json(), { error: 'openrouter_quote_original_unbound' });
      assert.equal(openRouterSends, 0);
      quoteBound = true;
      const sent = await call(tokens.native, 'provider/openrouter', body);
      const result = await sent.text();
      assert.equal(sent.status, 200, result);
      const hash = sent.headers.get('uif-receipt-sha256');
      assert.match(hash, /^[a-f0-9]{64}$/);
      await instance.dispose();
      instance = make();
      const retained = await call(tokens.native, 'provider/receipt', { operation: op });
      assert.equal(retained.headers.get('uif-receipt-sha256'), hash);
      assert.equal(await retained.text(), result);
      assert.equal((await call(tokens.native, 'provider/openrouter', body)).status, 409);
      assert.equal(openRouterSends, 1);
    }
    const usage = await call(tokens.quota, 'usage/write', {
      request_id: 'telemetry',
      source_receipt_sha256: '1'.repeat(64),
      projection,
    });
    assert.equal(usage.status, 200);
    const quota = (await usage.json()).receipt_sha256,
      raw = Buffer.from(
        canonical({
          model: route.model,
          messages: [{ role: 'user', content: 'fixture' }],
          max_tokens: 2048,
          stream: false,
        }),
      );
    assert.equal((await call(tokens.control, 'usage/read', { route })).status, 403);
    const usageRead = await call(jwt, 'usage/read', { route });
    assert.equal(usageRead.status, 200);
    const { reservation_snapshot: snapshot } = await usageRead.json();
    assert.ok(Number.isInteger(snapshot.observed_at) && t <= snapshot.observed_at);
    assert.deepEqual(snapshot, { receipt_sha256: quota, observed_at: snapshot.observed_at,
      debt_millineurons: 0, ceiling_breached: false });
    assert.equal(physical, 0);
    const request_sha256 = await digestBytes(raw),
      maximum_millineurons = models.get(route.model),
      end = t + 60;
    const operation = {
      fence: original.lease.fence,
      original_id: '8'.repeat(64),
      payload_sha256: await digest({
        kind: 'uif.workers-ai-free-send/1',
        route,
        attempt,
        request_sha256,
        quota,
        not_after: end,
        maximum_millineurons,
        ...wire(route),
      }),
    };
    const send = {
      intent: {
        operation,
        route,
        attempt_id: attempt,
        request_sha256,
        quota_receipt_sha256: quota,
        request_not_after: end,
        maximum_millineurons,
      },
      body_base64: raw.toString('base64'),
    };
    if (fresh) {
      const entry = {current: original.lease, attempt_id: attempt, first_intent_sha256: firstIntent};
      const entrants = await Promise.all([call(jwt, 'dispatch/enter', entry), call(jwt, 'dispatch/enter', entry)]);
      assert.deepEqual(entrants.map((r) => r.status), [200, 200]);
      const decisions = await Promise.all(entrants.map((r) => r.json()));
      const winners = decisions.filter((x) => x.entered === true);
      assert.equal(winners.length, 1);
      assert.match(winners[0].permit, /^[0-9a-f]{64}$/);
      assert.deepEqual(decisions.find((x) => x.entered === false), {entered: false});
      assert.equal((await call(jwt, 'send', send)).status, 403);
      assert.equal((await call(jwt, 'send', send, '0'.repeat(64))).status, 403);
      assert.equal(physical, 0);
      const other = structuredClone(send);
      other.intent.operation.original_id = '9'.repeat(64);
      const competing = await Promise.all(
        [send, other].map((x) => call(jwt, 'send', x, winners[0].permit))
      );
      assert.equal(competing.filter((x) => x.status === 200).length, 1);
      const chosen = competing.findIndex((x) => x.status === 200);
      const receipt = competing[chosen].headers.get('uif-receipt-sha256');
      assert.match(receipt, /^[0-9a-f]{64}$/);
      assert.equal(physical, 1);
      // Do not read the winning provider reply. Also discard an independent
      // fresh issue's first dispatch reply: its permit must not survive as a read.
      const lostScope = {...scope, key: {...scope.key, issue_id: crypto.randomUUID()}};
      const lostAttempt = 'cf-intake-' + 'd'.repeat(64) + '-assess';
      const lostIntent = 'b'.repeat(64);
      const lostGrant = {...grant, scope: lostScope, attempt_ids: [lostAttempt],
        fresh_assessment: {attempt_id: lostAttempt, first_intent_sha256: lostIntent}};
      assert.equal((await call(tokens.control, 'grant', {request_id:'grant-uncertain', previous_sha256:null, grant:lostGrant})).status, 200);
      const lostOriginal = {...claim, request_id:await freshId(lostScope),
        scope:lostScope, attempt_id:lostAttempt, first_intent_sha256:lostIntent};
      const lostClaim = await call(jwt, 'claim', lostOriginal);
      assert.equal(lostClaim.status, 200);
      const lostEntry = {current: (await lostClaim.json()).lease, attempt_id: lostAttempt, first_intent_sha256: lostIntent};
      assert.equal((await call(jwt, 'dispatch/enter', lostEntry)).status, 200);
      await instance.dispose();
      instance = make();
      assert.deepEqual((await (await call(jwt, 'claim/observe', lostOriginal)).json()).lease, lostEntry.current);
      const {first_intent_sha256, ...plainOriginal} = lostOriginal;
      assert.equal((await call(jwt, 'claim/observe', plainOriginal)).status, 409);
      assert.equal((await call(tokens.morgan, 'dispatch/enter', lostEntry)).status, 403);
      assert.deepEqual(await (await call(jwt, 'dispatch/observe', entry)).json(), {entered: true});
      assert.deepEqual(await (await call(jwt, 'dispatch/enter', entry)).json(), {entered: false});
      assert.deepEqual(await (await call(jwt, 'dispatch/observe', lostEntry)).json(), {entered: true});
      assert.deepEqual(await (await call(jwt, 'dispatch/enter', lostEntry)).json(), {entered: false});
      const lostSend = structuredClone(send);
      lostSend.intent.attempt_id = lostAttempt;
      lostSend.intent.operation.fence = lostEntry.current.fence;
      lostSend.intent.operation.original_id = '7'.repeat(64);
      lostSend.intent.operation.payload_sha256 = await digest({
        kind:'uif.workers-ai-free-send/1', route, attempt:lostAttempt, request_sha256, quota,
        not_after:end, maximum_millineurons, ...wire(route),
      });
      assert.equal((await call(jwt, 'send', lostSend)).status, 403);
      const saved = [send, other][chosen];
      const recovered = await call(jwt, 'provider/receipt', {operation: saved.intent.operation});
      assert.equal(recovered.status, 200);
      assert.equal(recovered.headers.get('uif-receipt-sha256'), receipt);
      assert.equal(physical, 1);
      return;
    }
    const binding = {
      project: 'ThirdFixture', workspace_id: c.workspace_id, project_id: crypto.randomUUID(),
      repository_id: 'test-2', repository: 'example/third',
    };
    const enroll = { request_id: 'enroll-third-fixture', expected_coordinator_epoch: 2,
      binding, evidence_sha256: '2'.repeat(64) };
    assert.equal((await call(jwt, 'project/enroll', enroll)).status, 403);
    const enrolled = await call(tokens.control, 'project/enroll', enroll);
    assert.equal(enrolled.status, 200);
    assert.deepEqual(await enrolled.json(), { binding, evidence_sha256: enroll.evidence_sha256 });
    const noWrite = { fence: original.lease.fence, attempt_id: attempt };
    const permission = await call(jwt, 'claim/no-write', noWrite);
    assert.equal(permission.status, 200);
    assert.deepEqual(await permission.json(), { no_write: true });
    assert.equal((await call(tokens[roles[i === 0 ? 1 : 0]], 'claim/no-write', noWrite)).status, 409);
    const history = { ...noWrite, claim_request_id: claim.request_id, grant_sha256: await digest(grant) };
    const historicalProof = { no_write: true, historical_binding_sha256: await digest({
      schema: 'uif.historical-no-write-claim/1', ...history,
    }) };
    const historical = await call(tokens.control, 'claim/historical', history);
    assert.equal(historical.status, 200);
    assert.deepEqual(await historical.json(), historicalProof);
    assert.equal((await call(jwt, 'claim/historical', history)).status, 403);
    const wrongHistorical = await call(tokens.control, 'claim/historical',
      { ...history, grant_sha256: '0'.repeat(64) });
    assert.equal(wrongHistorical.status, 409);
    assert.deepEqual(await wrongHistorical.json(), { error: 'historical_claim_grant_changed' });
    assert.deepEqual(await (await call(jwt, 'claim/observe', claim)).json(), original);

    const first = await call(jwt, 'send', send);
    const sent = await first.text();
    assert.equal(first.status, 200, sent);
    assert.equal(physical, 1);
    const receipt = first.headers.get('uif-receipt-sha256');
    assert.match(receipt, /^[0-9a-f]{64}$/);
    assert.equal((await call(jwt, 'send', send)).status, 409);
    const open = { current: original.lease, attempt_id: 'one' };
    const bind = {
      ...open,
      request_id: 'public-source',
      public_source_receipt_sha256: '4'.repeat(64),
      recovery_readers: ['control-s'],
      paths: [
        {
          path: newPath,
          writable: true,
          mode: null,
          base_sha256: null,
          base_git_blob: null,
          base_base64: null,
        },
      ],
    };
    assert.equal((await call(tokens.control, 'source/bind', bind)).status, 200);
    const ref = {
      attempt_id: 'one',
      provider_request_id: operation.original_id,
      tool_call_index: 0,
      tool_call_id: toolId,
    };
    const mutation = {
      ...ref,
      path: newPath,
      expected_revision: 0,
      preimage_sha256: null,
      postimage_sha256: await digestBytes(Buffer.from(contents)),
    };
    const sourceOperation = {
      fence: original.lease.fence,
      original_id: await digest({ kind: 'uif.source-tool-original/1', ...ref }),
      payload_sha256: await digest({ kind: 'uif.native-source-write/1', ...mutation }),
    };
    const sourceInput = {
      operation: sourceOperation,
      ...mutation,
      body_base64: Buffer.from(contents).toString('base64'),
    };
    const edited = await call(jwt, 'source/write', sourceInput);
    const editReceipt = await edited.json();
    assert.equal(edited.status, 200, JSON.stringify(editReceipt));
    assert.deepEqual(await (await call(jwt, 'source/receipt', { ...open, ...ref })).json(), editReceipt);
    const candidate = await (await call(jwt, 'source/checkpoint', { ...open, revision: 1 })).json();
    assert.equal(candidate.candidate.files[0].body_base64, sourceInput.body_base64);

    // Use a separate non-writing claim to exercise the new routes through
    // signed Access ingress and durable Worker storage, without provider calls.
    const historicalScope = { ...scope, key: { ...scope.key, issue_id: crypto.randomUUID() } };
    const historicalAttempt = 'historical-settlement-fixture';
    const retainedGrant = { ...grant, scope: historicalScope, sessions: ['native-s'],
      attempt_ids: [historicalAttempt], allow_comments: false, allow_uploads: false };
    const admitted = await call(tokens.control, 'grant', {
      request_id: 'historical-settlement-grant', previous_sha256: null, grant: retainedGrant,
    });
    assert.equal(admitted.status, 200);
    const historicalClaim = { ...claim, request_id: 'historical-settlement-claim',
      scope: historicalScope, attempt_id: historicalAttempt };
    const historicalClaimed = await call(tokens.native, 'claim', historicalClaim);
    assert.equal(historicalClaimed.status, 200);
    const { lease: retainedLease } = await historicalClaimed.json(), oldFence = retainedLease.fence;
    const settleRead = { fence: oldFence, attempt_id: historicalAttempt,
      claim_request_id: historicalClaim.request_id };
    const settleAttest = { ...settleRead, grant_sha256: await digest(retainedGrant),
      request_id: 'historical-settlement-attest', run: 1, intent_sha256: '1'.repeat(64),
      result_sha256: '3'.repeat(64), report_operation: null };
    const physicalBeforeRecovery = physical;
    assert.equal((await call(tokens.control, 'completion/historical/attest', settleAttest)).status, 409);
    const ordinaryAttest = { ...settleAttest, request_id: 'ordinary-settlement-attest' };
    assert.equal((await call(tokens.native, 'completion/ordinary/attest', ordinaryAttest)).status, 403);
    assert.equal((await call(tokens.control, 'completion/ordinary/attest',
      { ...ordinaryAttest, grant_sha256: 'f'.repeat(64) })).status, 409);
    const currentAttestation = await call(tokens.control, 'completion/ordinary/attest', ordinaryAttest);
    assert.equal(currentAttestation.status, 200);
    const currentAccepted = await currentAttestation.json();
    const currentStatus = await (await call(tokens.control, 'status')).json();
    const currentOriginal = { installation_sha256: currentStatus.installation_sha256,
      session_id: peers[clients[2]].session_id, request_id: ordinaryAttest.request_id };
    assert.equal((await call(tokens.control,'revoke',{
      request_id:'historical-settlement-revoke', fence:oldFence,
    })).status,200);
    const missingCompletion = await call(tokens.native,'completion/historical/read',settleRead);
    assert.equal(missingCompletion.status,404);
    assert.deepEqual(await missingCompletion.json(),{error:'original_historical_completion_absent'});
    assert.equal((await call(tokens.native,'completion/historical/attest',settleAttest)).status,403);
    const attestedCompletion = await call(tokens.control,'completion/historical/attest',settleAttest);
    const acceptedCompletion = await attestedCompletion.json();
    assert.equal(attestedCompletion.status,200,JSON.stringify(acceptedCompletion));
    assert.equal((await call(tokens.morgan,'completion/historical/read',settleRead)).status,403);
    await instance.dispose();
    instance=make();
    assert.deepEqual(await (await call(tokens.control,'transition/original',currentOriginal)).json(),
      currentAccepted);
    assert.deepEqual(await (await call(tokens.native,'completion/historical/read',settleRead)).json(),
      {lease:retainedLease,completion:acceptedCompletion.completion,control_epoch:2});
    const exactRelease = {request_id:'historical-settlement-release',completion:acceptedCompletion.completion};
    const released = await call(tokens.native,'release',exactRelease);
    assert.equal(released.status,200);
    assert.deepEqual(await (await call(tokens.native,'release',exactRelease)).json(),await released.json());
    assert.equal(physical,physicalBeforeRecovery);

    assert.equal(
      (
        await call(tokens.control, 'control', {
          request_id: 'halt',
          expected_coordinator_epoch: 2,
          stopped: true,
        })
      ).status,
      200,
    );
    await instance.dispose();
    instance = make();
    assert.equal((await (await call(jwt, 'status')).json()).stopped, true);
    assert.equal((await call(tokens.native, 'startup/read', challenge)).status, 409);
    assert.equal((await (await call(tokens.control, 'status')).json()).normal_startup_request_id, ctl.request_id);
    const restoredBinding = await call(jwt, 'project/read', { project: binding.project });
    assert.equal(restoredBinding.status, 200);
    assert.deepEqual(await restoredBinding.json(), { binding, evidence_sha256: enroll.evidence_sha256 });
    assert.equal((await call(jwt, 'claim/no-write', noWrite)).status, 409);
    assert.deepEqual(await (await call(tokens.control, 'claim/historical', history)).json(), historicalProof);
    const read = {
      fence: original.lease.fence,
      attempt_id: 'one',
      revision: 1,
      expected_candidate_sha256: candidate.candidate_sha256,
    };
    assert.deepEqual(await (await call(tokens.control, 'source/original', read)).json(), {
      ...candidate,
      sealed: true,
    });
    assert.equal((await call(jwt, 'source/write', sourceInput)).status, 409);
    assert.deepEqual(await (await call(jwt, 'claim/observe', claim)).json(), original);
    const recovered = await call(jwt, 'provider/receipt', { operation });
    assert.equal(await recovered.text(), sent);
    assert.equal(recovered.headers.get('uif-receipt-sha256'), receipt);
    assert.equal(physical, 1);
    assert.equal(
      (await call(tokens[['morgan', 'native'][i]], 'provider/receipt', { operation })).status,
      403,
    );
    assert.equal(
      (await call(jwt, 'claim/read', { identifier: 'one', by_attempt: true, project: 'OffMenu' }))
        .status,
      409,
    );
  } finally {
    await instance.dispose();
    await rm(dir, { recursive: true, force: true });
  }
});

test('workerd private quota lookup refuses a redirect without following it', async () => {
  const root = fileURLToPath(new URL('../', import.meta.url));
  const route = { account_id: 'a'.repeat(32), model: '@cf/zai-org/glm-4.7-flash',
    gateway_id: 'fixture', credential_epoch_sha256: 'b'.repeat(64) };
  const originalSHA = '1'.repeat(64);
  const privateLookups = [];
  let unexpectedOutbound = 0;
  const instance = new Miniflare({
    modules: true,
    scriptPath: join(root, 'exclusive-quota-verifier.mjs'),
    modulesRoot: root,
    compatibilityDate: '2026-07-30',
    bindings: {
      EXCLUSIVE_QUOTA_OPENING_SHA256: '2'.repeat(64),
      EXCLUSIVE_QUOTA_BINDING: JSON.stringify({ route, topology_sha256: '3'.repeat(64),
        closure_public_key: Buffer.alloc(32, 1).toString('base64'),
        ledger_public_key: Buffer.alloc(32, 2).toString('base64') }),
    },
    serviceBindings: {
      QUOTA_EVIDENCE: async (request) => {
        privateLookups.push(request.url);
        return new Response(null, { status: 302, headers: { location: 'https://unbound.invalid/' } });
      },
    },
    outboundService: async () => {
      unexpectedOutbound++;
      return new Response(null, { status: 500 });
    },
  });
  try {
    const response = await instance.dispatchFetch('https://quota.internal/v1/observation/read', {
      method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ source_receipt_sha256: originalSHA, route }),
    });
    assert.equal(response.status, 503);
    assert.deepEqual(await response.json(), { error: 'original_unavailable' });
    assert.deepEqual(privateLookups, ['https://quota-evidence.internal/v1/original/' + originalSHA]);
    assert.equal(unexpectedOutbound, 0);
  } finally {
    await instance.dispose();
  }
});
