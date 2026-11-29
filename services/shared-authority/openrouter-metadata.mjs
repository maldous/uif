import { digest, digestBytes, json, need, readBytes, uint, uuid } from './protocol.mjs';

const api = 'https://openrouter.ai/api/v1/';
const generationId = /^gen-[0-9A-Za-z-]{1,124}$/;

async function getMetadata(transport, credential, path, retryNotFound = false) {
  const signal = AbortSignal.timeout(5000);
  const request = () => transport(new Request(api + path, {
    method: 'GET',
    redirect: 'manual',
    headers: { Accept: 'application/json', Authorization: 'Bearer ' + credential },
    signal,
  }));
  let response = await request();
  if (retryNotFound && response.status === 404 && !response.redirected) {
    await response.body?.cancel();
    await new Promise((resolve) => setTimeout(resolve, 150));
    signal.throwIfAborted();
    response = await request();
  }
  if (response.status !== 200 || response.redirected ||
      !/^application\/json(?:\s*;|$)/i.test(response.headers.get('Content-Type') ?? '')) {
    await response.body?.cancel();
    need(false, 'openrouter_metadata_unavailable', 503);
  }
  return json(await readBytes(response.body, 64 * 1024))?.data;
}

export async function readOpenRouterKey(transport, credential) {
  const data = await getMetadata(transport, credential, 'key');
  const daily = data?.free_model_daily_requests;
  need(data?.limit === 0 && data.limit_remaining === 0 && data.include_byok_in_limit === true &&
    daily && [daily.used, daily.limit, daily.remaining].every(uint) &&
    daily.limit > 0 && daily.remaining === Math.max(0, daily.limit - daily.used),
  'openrouter_key_zero_cap_or_daily_counter_unavailable', 503);
  return { used: daily.used, limit: daily.limit, remaining: daily.remaining };
}

export async function requireOpenRouterNoBYOK(transport, credential, workspace, route, sendingCredential) {
  need(uuid(workspace), 'openrouter_workspace_unbound', 503);
  const hash = await digestBytes(new TextEncoder().encode(sendingCredential));
  const bound = await getMetadata(transport, credential, 'keys/' + hash);
  need(bound?.hash === hash && bound.workspace_id === workspace && bound.disabled === false &&
    bound.limit === 0 && bound.include_byok_in_limit === true, 'openrouter_workspace_unbound', 503);
  const response = await transport(new Request(api + 'byok?' + new URLSearchParams({
    workspace_id: workspace, provider: route.upstream, limit: '1',
  }), {
    method: 'GET', redirect: 'manual',
    headers: { Accept: 'application/json', Authorization: 'Bearer ' + credential },
    signal: AbortSignal.timeout(5000),
  }));
  if (response.status !== 200 || response.redirected ||
      !/^application\/json(?:\s*;|$)/i.test(response.headers.get('Content-Type') ?? '')) {
    await response.body?.cancel();
    need(false, 'openrouter_byok_state_unavailable', 503);
  }
  const body = json(await readBytes(response.body, 16384));
  // Require the complete filtered collection to be empty, not just a page
  // without an enabled key. Never return any record or credential metadata.
  need(body?.total_count === 0 && Array.isArray(body.data) && body.data.length === 0,
    'openrouter_byok_state_unavailable', 503);
}

export async function readOpenRouterGeneration(transport, credential, subject, { retryNotFound = false } = {}) {
  const { responseId, route } = subject;
  need(typeof responseId === 'string' && generationId.test(responseId),
    'openrouter_generation_unbound', 502);
  const data = await getMetadata(transport, credential, 'generation?id=' + responseId, retryNotFound);
  need(data?.id === responseId && data.model === route.model &&
    typeof data.provider_name === 'string' && data.provider_name.toLowerCase() === route.upstream &&
    data.cancelled === false && data.streamed === false && data.is_byok === false &&
    data.total_cost === 0 && data.usage === 0 &&
    (data.upstream_inference_cost === null || data.upstream_inference_cost === 0),
  'openrouter_generation_unbound_or_nonzero', 502);
  // Keep the exact locally bound original and the verified provider fields.
  return digest({ subject, id: data.id, model: data.model, provider: data.provider_name,
    totalCost: data.total_cost, upstreamCost: data.upstream_inference_cost, byok: data.is_byok });
}

// The verified all-day count also bounds any rolling minute contained in
// that day. This is deliberately conservative and cannot infer missing use.
export function openRouterQuoteWindows(quote, now) {
  if (!Array.isArray(quote?.windows)) return null;
  const [first, second] = quote.windows;
  if (quote.windows.length === 2 && first?.kind === 'minute' && second?.kind === 'day')
    return quote.windows;
  const midnight = Math.floor(now / 86400) * 86400;
  if (quote.windows.length !== 1 || first?.kind !== 'day' ||
      quote.minuteBound !== 'whole-utc-day' || !uint(quote.minuteLimit) ||
      quote.minuteLimit < 1 || quote.minuteLimit > 20 || now < midnight + 60 ||
      !(first.resetsAt <= midnight + 86400)) return null;
  return [{ ...first, kind: 'minute', limit: quote.minuteLimit }, first];
}
