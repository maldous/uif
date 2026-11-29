import { digest, json, need, readBytes, uint } from './protocol.mjs';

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
