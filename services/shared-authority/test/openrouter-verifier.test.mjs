import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { Miniflare } from 'miniflare';
import { resolveOpenRouterEvidence } from '../openrouter-verifier.mjs';
import { canonical, digest, digestBytes } from '../protocol.mjs';

const endpoint = 'https://openrouter-verifier.internal/v1/';
const evidenceEndpoint = 'https://openrouter-evidence.internal/v1/original/';
const route = { provider: 'openrouter', model: 'baidu/ernie-5.5-flash-preview:free', upstream: 'baidu',
  account: 'fixture', credentialEpoch: '1'.repeat(64) };
const operation = { fence: {}, original_id: '2'.repeat(64), payload_sha256: '3'.repeat(64) };
const quoteSubject = { operation, route };
const settlementSubject = { operation, route, responseId: 'gen-fixture', bodySHA: '4'.repeat(64) };
const time = Date.UTC(2026, 10, 29, 3) / 1000;
const quote = { route, payloadSHA256: operation.payload_sha256, observedAt: time, validUntil: time + 30,
  keyCapZeroIncludingBYOK: true, publicDataOnly: true, exactEndpointZeroCost: true, coverageComplete: true,
  windows: [{ kind: 'day', limit: 1000, resetsAt: time + 21 * 3600, coveredThrough: time,
    usedUpper: 0, outsideUnsettled: 0 }], minuteBound: 'whole-utc-day', minuteLimit: 20 };
const settlement = { consumedRequests: 1, zeroChargeIncludingBYOK: true };
const encoder = new TextEncoder();
const b64 = (value) => Buffer.from(value).toString('base64');

test('private OpenRouter verifier accepts only signed evidence for the exact original', async () => {
  const quotaKey = await crypto.subtle.generateKey('Ed25519', true, ['sign', 'verify']);
  const settlementKey = await crypto.subtle.generateKey('Ed25519', true, ['sign', 'verify']);
  const publicKey = async (key) => b64(await crypto.subtle.exportKey('raw', key.publicKey));
  const records = new Map();
  const lookups = [];
  async function resolveOriginal(request) {
    assert.equal(request.method, 'POST');
    assert.equal(request.headers.has('Authorization'), false);
    assert.equal(request.url.split('/').at(-1), await digest(await request.json()));
    lookups.push(request.url);
    return records.get(request.url)?.() ?? new Response(null, { status: 404 });
  }
  const env = {
    OPENROUTER_EVIDENCE_CONFIG: JSON.stringify({ route, quotaPublicKey: await publicKey(quotaKey),
      settlementPublicKey: await publicKey(settlementKey) }),
    OPENROUTER_EVIDENCE: { fetch: (request) => {
      assert.equal(request.redirect, 'manual');
      return resolveOriginal(request);
    } },
  };
  async function retain(kind, subject, proof, key, lookup = subject) {
    const statement = { schema: `uif.openrouter-free-${kind}-evidence/1`, statementHash: await digest(subject),
      sourceReceiptSha256: '5'.repeat(64), proof };
    const signature = b64(await crypto.subtle.sign('Ed25519', key.privateKey, encoder.encode(canonical(statement))));
    const original = encoder.encode(canonical({ statement, signature }));
    records.set(evidenceEndpoint + kind + '/' + await digest(lookup),
      () => new Response(original, { headers: { 'content-type': 'application/octet-stream' } }));
    return original;
  }
  const request = (kind, subject) => new Request(endpoint + kind + '/read', { method: 'POST',
    headers: { 'content-type': 'application/json', Authorization: 'fixture-caller' }, body: JSON.stringify(subject) });
  const read = (kind, subject, at = time) => resolveOpenRouterEvidence(request(kind, subject), env, () => at);

  assert.equal((await read('quote', quoteSubject)).status, 503);
  await retain('quote', quoteSubject, quote, quotaKey);
  assert.deepEqual(await (await read('quote', quoteSubject)).json(), { statementHash: await digest(quoteSubject), quote });
  assert.equal((await read('quote', quoteSubject, time + 30)).status, 503);
  const otherOriginal = { ...quoteSubject, operation: { ...operation, original_id: '6'.repeat(64) } };
  await retain('quote', quoteSubject, quote, quotaKey, otherOriginal);
  assert.equal((await read('quote', otherOriginal)).status, 503);
  const lookupsBeforeWrongRoute = lookups.length;
  assert.equal((await read('quote', { ...quoteSubject, route: { ...route, credentialEpoch: '9'.repeat(64) } })).status, 503);
  assert.equal(lookups.length, lookupsBeforeWrongRoute);

  await retain('settlement', settlementSubject, settlement, quotaKey);
  assert.equal((await read('settlement', settlementSubject)).status, 503);
  await retain('settlement', settlementSubject, { ...settlement, zeroChargeIncludingBYOK: false }, settlementKey);
  assert.equal((await read('settlement', settlementSubject)).status, 503);
  const original = await retain('settlement', settlementSubject, settlement, settlementKey);
  assert.deepEqual(await (await read('settlement', settlementSubject)).json(), {
    statementHash: await digest(settlementSubject), receiptSha256: await digestBytes(original), ...settlement,
  });
  const settlementURL = evidenceEndpoint + 'settlement/' + await digest(settlementSubject);
  const signedSettlement = records.get(settlementURL);
  let settlementReads = 0;
  records.set(settlementURL, () => ++settlementReads === 1
    ? new Response(null, { status: 404 })
    : signedSettlement());
  assert.equal((await read('settlement', settlementSubject)).status, 200);
  assert.equal(settlementReads, 2);
  assert.deepEqual(lookups.slice(-2), [settlementURL, settlementURL]);
  records.set(settlementURL, () => new Response(' ' + new TextDecoder().decode(original), {
    headers: { 'content-type': 'application/octet-stream' },
  }));
  assert.equal((await read('settlement', settlementSubject)).status, 503);
  await retain('settlement', settlementSubject, settlement, settlementKey);
  assert.equal((await resolveOpenRouterEvidence(request('quote', quoteSubject), {}, () => time)).status, 503);
  assert.equal((await resolveOpenRouterEvidence(request('other', quoteSubject), env)).status, 404);

  let canceled = false;
  records.set(settlementURL, () => new Response(new ReadableStream({
    pull: () => new Promise(() => {}),
    cancel: () => { canceled = true; },
  }), { headers: { 'content-type': 'application/octet-stream' } }));
  const timeout = await resolveOpenRouterEvidence(request('settlement', settlementSubject), env, () => time, 100);
  assert.deepEqual(await timeout.json(), { error: 'evidence_deadline' });
  assert.equal(canceled, true);
  await retain('settlement', settlementSubject, settlement, settlementKey);

  let publicRequests = 0;
  const root = new URL('../', import.meta.url);
  const instance = new Miniflare({
    modules: true,
    scriptPath: fileURLToPath(new URL('openrouter-verifier.mjs', root)),
    modulesRoot: fileURLToPath(root),
    compatibilityDate: '2026-07-30',
    bindings: { OPENROUTER_EVIDENCE_CONFIG: env.OPENROUTER_EVIDENCE_CONFIG },
    serviceBindings: { OPENROUTER_EVIDENCE: resolveOriginal },
    outboundService: async () => {
      publicRequests++;
      return new Response(null, { status: 500 });
    },
  });
  try {
    const response = await instance.dispatchFetch(endpoint + 'settlement/read', {
      method: 'POST', headers: { 'content-type': 'application/json', 'authorization': 'fixture-caller' },
      body: JSON.stringify(settlementSubject),
    });
    const result = await response.json();
    assert.equal(response.status, 200, JSON.stringify(result));
    assert.deepEqual(result, {
      statementHash: await digest(settlementSubject), receiptSha256: await digestBytes(original), ...settlement,
    });
    assert.equal(publicRequests, 0);
  } finally {
    await instance.dispose();
  }
});

test('OpenRouter Worker package is binding-only', async () => {
  const profile = JSON.parse(await readFile(new URL('../wrangler.openrouter-verifier.json', import.meta.url), 'utf8'));
  assert.equal(profile.main, 'openrouter-verifier.mjs');
  assert.equal(profile.workers_dev, false);
  assert.equal(profile.preview_urls, false);
  assert.equal(profile.route, undefined);
  assert.equal(profile.routes, undefined);
  assert.equal(profile.services, undefined);
});
