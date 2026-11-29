import { boundedEvidenceReader, boundedRead, trackCancel } from './bounded-evidence-read.mjs';
import { openRouterQuoteWindows } from './openrouter-metadata.mjs';
import { bytes64, canonical, digest, digestBytes, equal, fields, json, need, now,
  sha, token, uint } from './protocol.mjs';

const verifier = 'https://openrouter-verifier.internal';
const store = 'https://openrouter-evidence.internal/v1/original/';
const quotePath = '/v1/quote/read';
const settlementPath = '/v1/settlement/read';
const encoder = new TextEncoder();
const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
const maximumDeadlineMs = 2500;
const readEvidence = boundedEvidenceReader(maximumDeadlineMs);
const settlementReadPauseMs = 150;

function routeShape(route) {
  fields(route, 'provider', 'model', 'upstream', 'account', 'credentialEpoch');
  need(route.provider === 'openrouter' && route.model === 'baidu/ernie-5.5-flash-preview:free' &&
    route.upstream === 'baidu' && token(route.account) && sha(route.credentialEpoch), 'unbound_route');
}

function exactBase64(value, length) {
  const bytes = bytes64(value, length);
  need(bytes.length === length, 'invalid_evidence_encoding');
  return bytes;
}

function reply(status, body) {
  return Response.json(body, { status, headers: { 'cache-control': 'private, no-store' } });
}

export async function resolveOpenRouterEvidence(request, env, clock = now, deadlineMs = maximumDeadlineMs, ctx) {
  const isQuote = request.url === verifier + quotePath;
  if (!isQuote && request.url !== verifier + settlementPath) return reply(404, { error: 'not_found' });
  if (request.method !== 'POST') return reply(405, { error: 'method_not_allowed' });
  if (!/^application\/json(?:\s*;|$)/i.test(request.headers.get('content-type') ?? ''))
    return reply(415, { error: 'json_required' });

  return readEvidence(request, ctx, deadlineMs, {
    saturated: () => reply(503, { error: 'verifier_saturated' }),
    unbound: () => reply(503, { error: 'evidence_unbound' }),
    deadline: () => reply(503, { error: 'evidence_deadline' }),
    unavailable: () => reply(503, { error: 'evidence_unverified' }),
  }, (signal, cleanups) => resolveBounded(request, env, clock, isQuote, signal, cleanups));
}

async function resolveBounded(request, env, clock, isQuote, signal, cleanups) {
  const binding = JSON.parse(env.OPENROUTER_EVIDENCE_CONFIG);
  fields(binding, 'route', 'quotaPublicKey', 'settlementPublicKey');
  routeShape(binding.route);
  need(binding.quotaPublicKey !== binding.settlementPublicKey &&
    typeof env.OPENROUTER_EVIDENCE?.fetch === 'function', 'evidence_unbound');
  const quotaKey = exactBase64(binding.quotaPublicKey, 32);
  const settlementKey = exactBase64(binding.settlementPublicKey, 32);
  const subject = json(await boundedRead(request.body, 4096, signal, cleanups));
  if (isQuote) fields(subject, 'operation', 'route');
  else fields(subject, 'operation', 'route', 'responseId', 'bodySHA');
  fields(subject.operation, 'fence', 'original_id', 'payload_sha256');
  routeShape(subject.route);
  need(equal(binding.route, subject.route) && sha(subject.operation.original_id) &&
    sha(subject.operation.payload_sha256) && (isQuote ||
    (typeof subject.responseId === 'string' && /^gen-[0-9A-Za-z-]{1,124}$/.test(subject.responseId) &&
      sha(subject.bodySHA))), 'subject_unbound');

  const kind = isQuote ? 'quote' : 'settlement';
  const statementHash = await digest(subject);
  const subjectBody = canonical(subject);
  function lookup() {
    signal.throwIfAborted();
    return env.OPENROUTER_EVIDENCE.fetch(new Request(store + kind + '/' + statementHash, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: subjectBody,
      redirect: 'manual',
      signal,
    }));
  }
  let response = await lookup();
  if (!isQuote && !signal.aborted && response.status === 404 && !response.redirected) {
    // A just-completed provider response can reach the verifier before its
    // independent settlement. Retry only the exact evidence lookup.
    if (response.body) trackCancel(() => response.body.cancel(), cleanups);
    await new Promise((resolve) => setTimeout(resolve, settlementReadPauseMs));
    response = await lookup();
  }
  if (signal.aborted || response.status !== 200 || response.redirected ||
      response.headers.get('content-type') !== 'application/octet-stream') {
    if (response.body) trackCancel(() => response.body.cancel(), cleanups);
    return reply(503, { error: 'evidence_unavailable' });
  }
  const original = await boundedRead(response.body, 8192, signal, cleanups);
  const envelope = json(original);
  need(canonical(envelope) === decoder.decode(original), 'noncanonical_original');
  fields(envelope, 'statement', 'signature');
  const { statement, signature } = envelope;
  fields(statement, 'schema', 'statementHash', 'sourceReceiptSha256', 'proof');
  need(statement.schema === `uif.openrouter-free-${kind}-evidence/1` &&
    statement.statementHash === statementHash && sha(statement.sourceReceiptSha256), 'original_unbound');
  const key = await crypto.subtle.importKey('raw', isQuote ? quotaKey : settlementKey,
    'Ed25519', false, ['verify']);
  need(await crypto.subtle.verify('Ed25519', key, exactBase64(signature, 64),
    encoder.encode(canonical(statement))), 'invalid_signature');
  signal.throwIfAborted();

  const proof = statement.proof;
  if (isQuote) {
    const time = clock();
    need(equal(proof.route, subject.route) && proof.payloadSHA256 === subject.operation.payload_sha256 &&
      proof.keyCapZeroIncludingBYOK === true && proof.exactEndpointZeroCost === true &&
      proof.publicDataOnly === true && proof.coverageComplete === true &&
      uint(proof.observedAt) && time - 90 <= proof.observedAt && proof.observedAt <= time &&
      uint(proof.validUntil) && time < proof.validUntil && openRouterQuoteWindows(proof, time), 'quote_unbound');
    return reply(200, { statementHash, quote: proof });
  }
  fields(proof, 'consumedRequests', 'zeroChargeIncludingBYOK');
  need(proof.consumedRequests === 1 && proof.zeroChargeIncludingBYOK === true, 'settlement_unbound');
  return reply(200, { statementHash, receiptSha256: await digestBytes(original), ...proof });
}

export default { fetch: (request, env, ctx) => resolveOpenRouterEvidence(request, env, now, maximumDeadlineMs, ctx) };
