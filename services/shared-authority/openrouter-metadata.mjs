import { canonical, digest, json, need, readBytes, uint } from './protocol.mjs';

const api = 'https://openrouter.ai/api/v1/';
const generationId = /^gen-[0-9A-Za-z-]{1,124}$/;

async function getMetadata(transport, credential, path) {
  const response = await transport(new Request(api + path, {
    method: 'GET',
    redirect: 'manual',
    headers: { Accept: 'application/json', Authorization: 'Bearer ' + credential },
    signal: AbortSignal.timeout(5000),
  }));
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

export async function readOpenRouterGeneration(transport, credential, subject) {
  const { responseId, route } = subject;
  need(typeof responseId === 'string' && generationId.test(responseId),
    'openrouter_generation_unbound', 502);
  const data = await getMetadata(transport, credential, 'generation?id=' + responseId);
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

const MAX_COOLDOWN_SECONDS = 300;

export function openRouterCooldownKeys(route) {
  return {
    account: 'openrouter-cooldown:account:' + route.account,
    route: 'openrouter-cooldown:route:' + canonical([route.account, route.model, route.upstream]),
  };
}

// Retry scheduling only. The original physical reservation and independently
// verified quote remain authoritative for send and settlement.
export async function openRouterCooldown(response, now) {
  if (response.status !== 429 || response.redirected ||
      !/^application\/json(?:\s*;|$)/i.test(response.headers.get('Content-Type') ?? '')) {
    await response.body?.cancel();
    return null;
  }
  try {
    const metadata = json(await readBytes(response.body, 8192))?.error?.metadata;
    const scope = metadata?.limit_source === 'openrouter_free_tier_per_minute' ? 'account' :
      metadata?.limit_source === 'upstream_provider_shared_pool' ? 'route' : null;
    if (!scope) return null;
    const retry = response.headers.get('Retry-After');
    const retryAt = /^[0-9]{1,10}$/.test(retry ?? '') ? now + Number(retry) :
      Math.ceil(Date.parse(retry ?? '') / 1000);
    const header = response.headers.get('X-RateLimit-Reset') ?? metadata.headers?.['X-RateLimit-Reset'];
    const reset = typeof header === 'string' && /^[0-9]{13}$/.test(header) ?
      Math.ceil(Number(header) / 1000) : NaN;
    const valid = [retryAt, reset].filter((value) => uint(value) && value > now);
    const until = valid.length ? Math.max(...valid) : now + (scope === 'account' ? 60 : 30);
    return { scope, until: Math.min(until, now + MAX_COOLDOWN_SECONDS) };
  } catch {
    return null;
  }
}
