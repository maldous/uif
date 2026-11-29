import { DurableObject } from 'cloudflare:workers';
import { Authority } from './authority.mjs';
import { accessVerifier } from './access.mjs';
import { config, json, readBytes, need, Refusal, digest, equal, sha, token, uuid } from './protocol.mjs';

const verify = accessVerifier();
const SINGLETON = 'uif.shared-effect-authority/1';
const reply = (value, status = 200) =>
  Response.json(value, { status, headers: { 'cache-control': 'no-store' } });
function error(e) {
  return e instanceof Refusal
    ? reply({ error: e.message }, e.status)
    : reply({ error: 'authority_unavailable' }, 503);
}

export default {
  async fetch(request, env) {
    try {
      const url = new URL(request.url);
      need(
        url.protocol === 'https:' && !url.search && url.pathname.startsWith('/v1/'),
        'unknown_route',
        404,
      );
      // Forward the Access-signed assertion and any scoped dispatch permit to one private object.
      // Never forward the Access client secret, cookie or caller-chosen principal.
      const headers = new Headers();
      const forwarded = ['cf-access-jwt-assertion', 'content-type'];
      if (['/v1/send', '/v1/linear/comment', '/v1/linear/upload', '/v1/source/write', '/v1/source/checkpoint',
        '/v1/claim/attempt', '/v1/handoff'].includes(url.pathname))
        forwarded.push('uif-dispatch-permit');
      for (const name of forwarded) {
        if (request.headers.has(name)) headers.set(name, request.headers.get(name));
      }
      need(headers.has('cf-access-jwt-assertion'), 'access_assertion_required', 401);
      const stub = env.AUTHORITY.get(env.AUTHORITY.idFromName(SINGLETON));
      return await stub.fetch(
        new Request('https://authority.internal' + url.pathname, {
          method: request.method,
          headers,
          body: request.body,
          redirect: 'manual',
        }),
      );
    } catch (e) {
      return error(e);
    }
  },
};

function openRouterMount(env, configuration) {
  if (!env.OPENROUTER_ROUTE || !env.OPENROUTER_TOKEN) return undefined;
  let route;
  try {
    route = JSON.parse(env.OPENROUTER_ROUTE);
  } catch {
    return undefined;
  }
  if (!route || Object.keys(route).length !== 5 || route.provider !== 'openrouter' ||
      route.model !== 'baidu/ernie-5.5-flash-preview:free' || route.upstream !== 'baidu' ||
      !token(route.account) || !sha(route.credentialEpoch)) return undefined;

  const admission = configuration.openrouter_provider_admission;
  if (admission !== undefined) {
    if (!admission || !uuid(admission.workspace_id) || !admission.route || !equal(admission.route, route) ||
        !env.OPENROUTER_BILLING_READ_TOKEN ||
        env.OPENROUTER_BILLING_READ_TOKEN === env.OPENROUTER_TOKEN) return undefined;
    return { route, credential: env.OPENROUTER_TOKEN, providerAdmission: {
      workspace: admission.workspace_id, billingReadToken: env.OPENROUTER_BILLING_READ_TOKEN,
    } };
  }
  if (typeof env.OPENROUTER_VERIFIER?.fetch !== 'function') return undefined;

  async function read(path, subject) {
    const result = await env.OPENROUTER_VERIFIER.fetch('https://openrouter-verifier.internal' + path, {
      method: 'POST',
      redirect: 'manual',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(subject),
      signal: AbortSignal.timeout(5000),
    });
    if (result.status !== 200 || result.redirected ||
        !/^application\/json(?:\s*;|$)/i.test(result.headers.get('Content-Type') ?? '')) {
      await result.body?.cancel();
      throw new Refusal('openrouter_independent_evidence_unavailable', 503);
    }
    return json(await readBytes(result.body, 32768));
  }
  return { route, credential: env.OPENROUTER_TOKEN,
    loadQuote: async (subject) => {
      const proof = await read('/v1/quote/read', subject);
      need(proof?.statementHash === await digest(subject), 'openrouter_quote_original_unbound', 503);
      return proof.quote;
    },
    verifySettlement: (subject) => read('/v1/settlement/read', subject) };
}

export class SharedAuthority extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.ctx = ctx;
    this.env = env;
    this.config = config(env);
    const quotaVerifier =
      env.QUOTA_VERIFIER &&
      (async (source_receipt_sha256, route) => {
        const response = await env.QUOTA_VERIFIER.fetch('https://quota.internal/v1/observation/read', {
          method: 'POST',
          redirect: 'manual',
          headers: { 'content-type': 'application/json' },
          body: JSON.stringify({ source_receipt_sha256, route }),
          signal: AbortSignal.timeout(5000),
        });
        need(response.status === 200, 'independent_account_observation_unavailable', 503);
        return json(await readBytes(response.body, 32768));
      });
    this.authority = new Authority(ctx.storage, this.config, {
      providerToken: env.WORKERS_AI_TOKEN,
      reviewerProviderToken: env.REVIEW_WORKERS_AI_TOKEN,
      linearAuthorization: env.LINEAR_TOKEN,
      quotaVerifier,
      openRouter: openRouterMount(env, this.config),
      trust: { issuer: env.ACCESS_ISSUER, audience: env.ACCESS_AUD },
    });
  }
  async fetch(request) {
    try {
      need(
        this.ctx.id.equals(this.env.AUTHORITY.idFromName(SINGLETON)),
        'wrong_authority_instance',
        403,
      );
      const peer = await verify(request, this.env, this.config),
        path = new URL(request.url).pathname;
      let body = {};
      if (path === '/v1/status') need(request.method === 'GET', 'method_not_allowed', 405);
      else {
        need(
          request.method === 'POST' &&
            /^application\/json(?:\s*;|$)/i.test(request.headers.get('content-type') || ''),
          'json_post_required',
          415,
        );
        body = json(
          await readBytes(
            request.body,
            path === '/v1/linear/upload'
              ? 12 * 1024 * 1024
              : ['/v1/source/bind', '/v1/source/write'].includes(path)
                ? 768 * 1024
                : 256 * 1024,
          ),
        );
      }
      const value = await this.authority.handle(path, body, peer,
        request.headers.get('uif-dispatch-permit'));
      return value instanceof Response ? value : reply(value);
    } catch (e) {
      return error(e);
    }
  }
}
