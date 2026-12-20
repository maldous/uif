import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { Miniflare } from 'miniflare';
import { canonical, digest, digestBytes, wire, models, day, identity } from '../protocol.mjs';
import { prepareChatToolCall } from '../chat-tool-envelope.mjs';

import { createInterface } from 'node:readline';
const lines=createInterface({input:process.stdin})[Symbol.asyncIterator]();
const seed=JSON.parse((await lines.next()).value);
const fresh=false;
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
  const peers = Object.fromEntries(roles.map((r, i) => [clients[i], { role: r, session_id: r + '-session' }]));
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
  const {scope,source,attempt} = seed;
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
    authority_id: 'realm',
    quota_authority_id: 'quota',
    deployment_sha256: 'a'.repeat(64),
    policy_sha256: 'b'.repeat(64),
    repository_id: seed.scope.repository_id,
    workspace_id: seed.scope.key.workspace_id,
    project_id: seed.scope.key.project_id,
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

    const requireOK=async (reply)=>{const r=await reply; const body=await r.json(); assert.equal(r.status,200,JSON.stringify(body)); return body;};
    await requireOK(call(tokens.control,'control',{request_id:'resume',expected_coordinator_epoch:1,stopped:false}));
    const grant = { scope, source, sessions:['native-session','morgan-session'], attempt_ids:[attempt],
      reconstruction_sha256:seed.reconstruction, valid_until:t+(seed.expired?3:500), allow_provider:true, allow_comments:false,
      allow_uploads:false,review_of:{},result_retention:{max_response_bytes:65536,max_retained_results:16,
      readers:['native-session','morgan-session','control-session'],evidence_sha256:'e'.repeat(64)} };
    await requireOK(call(tokens.control,'grant',{request_id:'grant',previous_sha256:null,grant}));
    const original = await requireOK(call(tokens.native,'claim',{ scope, source, attempt_id:attempt,
      request_id:seed.claim_id, expected_coordinator_epoch:2,reconstruction_sha256:seed.reconstruction }));
    const {no_write}=await requireOK(call(tokens.native,'claim/no-write',{fence:original.lease.fence,attempt_id:attempt}));
    assert.equal(no_write,true);
    if(seed.expired) await new Promise(resolve=>setTimeout(resolve,Math.max(0,(t+3)*1000-Date.now()+100)));
    else await requireOK(call(tokens.control,'revoke',{request_id:'revoke', fence:original.lease.fence}));
    console.log(JSON.stringify({ original, grantSha:await digest(grant) }));
    for(;;) {
      const next=await lines.next(); if(next.done) break;
      const {role,path,body}=JSON.parse(next.value);
      if(path==='@restart') {await instance.dispose(); instance=make(); console.log('{}'); continue;}
      if(path==='@inspect') {console.log(JSON.stringify({physical, openRouterSends})); continue;}
      const r=await call(tokens[role],path.slice(4),body);
      console.log(JSON.stringify({status:r.status,headers:Object.fromEntries(r.headers),body:await r.json()}));
    }
  } finally {await instance.dispose(); await rm(dir,{recursive:true,force:true});}
