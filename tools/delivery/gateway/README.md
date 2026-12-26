# UIF-1633 gateway source custody (source only)

This directory records the existing installed gateway integration, not a new
service or scheduler. It contains the byte-exact UIF-1451 plan endpoint,
quota guard and payload mapper, and the UIF-1447 shared router callback at
its installed revision. `ORIGINAL-SHA256SUMS` records their independent
baseline. The current plan unit imports the endpoint through its existing
`serve.mjs`; digest comparison with both current sibling source files and the
retained concurrent release agrees. The current gateway callback agrees with
its retained original digest. No lease, account identity, secret, environment
file, authentication token, generated model inventory, process config, or
credential-bearing launcher is included.

The endpoint uses the existing DevKit SDK `openai` 7.21.0 under `./devkit`
(DevKit commit 0a36fefeb913055c8c7a1a29b63d82b96b2e841a), Node 24.24.0;
the callback uses LiteLLM 1.114.2. These are runtime dependencies, not
vendored in this repository. Materializing the reviewed runtime integration
with these exact sources remains with the existing owner. Do not execute
this source against live providers simply to qualify it.

No deployment, route activation, policy, scheduler, permission, or secret
change accompanies source custody. UIF-1633 acceptance additionally requires
an authenticated exact-account failure and original-attempt disposition
contract at the native runner boundary; recording the baseline does not
establish that end state.

## UIF-1632 trusted dynamic adapter migration

The gateway no longer embeds vendor or model allowlists for optional free
providers. An owner may make a reviewed OpenAI-compatible adapter discoverable
by creating `$HOME/.config/uif/provider-adapters/<id>.json` in an existing
owner-only mode-0700 directory. The record itself must be a single-link,
owner-owned mode-0400 regular file and contain exactly:

```json
{"schema":"uif-provider-adapter/1","id":"example","base_url":"https://example.invalid/v1/","catalog_path":"models","model_prefix":"openai/","zero_price_only":true}
```

Optional integer fields describe capacity. `qualification_parallelism` ranges
from 1 to 128 and `input_token_limit` caps the catalog window for a model.
Changing either field or the endpoint invalidates the last qualification.
Use a relative catalog path under the approved HTTPS base.

For a narrow reviewed grant, `allowed_models` may be a nonempty, duplicate-free
array of exact catalog model IDs. It is checked at catalog admission and again
when parsing or resolving a route; an absent field permits only the remaining
zero-price/tool/training checks, not a broader account grant.

The separately owner-bound credential remains
`$HOME/.config/uif/<id>-delivery`, mode 0400, and must be named by
`UIF_<ID>_KEY_FILE`; discovery never creates, imports or enrolls a key.
Each current catalog row must prove active function-tool support, no training,
zero input/output prices, and a positive context window. The existing linked
tool continuation must also report zero cost before registration. Any malformed
record, missing binding, positive/unknown cost, provider loss, or changed
binding is closed out without fallback or spending.

Adapter discovery is re-read for each selection. Loss removes only that
adapter's qualified routes. Reappearance does not resurrect a prior route: it
must pass the same fresh qualification. Existing already-qualified routes for
unaffected adapters remain available; no adapter is auto-enrolled by a catalog,
credential file, or source update.

## Boundary correction (not standalone rollout)

The successor filters narrowly recognized pre-observable subscription
terminal SSE into HTTP 429; after observable/unknown data the original SSE
is kept without a second request. Existing account eligibility exclusion
remains unchanged. `tests/delivery/gateway/test_plan_boundary.mjs` uses
only a synthetic loopback server and the exact SDK dependency;
`test_router_filter.py` uses synthetic metadata and a mocked catalog under
LiteLLM 1.114.2. These tests do not certify native runner failover.

## Existing native request correlation

Source-only owner receipt continuation uses the existing private gateway
folder, generated Caddy call UUID, native OpenCode session and routed worker
run/issue IDs. Native provider options may interpolate the already-exported
`ITERVOX_ROUTE_RUN_ID`/`ITERVOX_ROUTE_ISSUE_ID` into `X-UIF-Run-Id` and
`X-UIF-Issue-Id`; no key, permission or signer is added. LiteLLM's native
`include_call_id_in_error_body` returns its exact Caddy-generated call UUID.
The owner receipt writes only a SHA-256 of the canonical pre-call body plus
nonsecret account, call, run, native session, issue and error status. No raw
request body, credential, or provider output is retained. Final account
attribution is written only for exact known subscription deployment
quota observations with the typed provider code and matching final proxy failure;
other/mixed deployment failures write no receipt. Duplicate identical native
bridge callbacks are not proof of repeated provider requests or absent replay. Transport disposition
is conservatively unknown, which cannot authorize replay. Existing owner
Caddy access log's exact call/session/run/issue/status independently qualifies
the native readback. Missing, rotated, partial, ambiguous, or delayed metadata
leaves original custody held. This does not settle previously observed
GitHub/Linear/tool effects and never replays unknown operations.

## Optional offline catalogue discovery (UIF-1658)

The independent `catalog_discovery.py` report reads retained anonymous public
monthly catalogue bytes and their raw Ed25519 signature. It uses the existing
runtime's cryptography package with the pinned upstream public key. It has no
network, credential, configuration, router, account or eligibility write
path. Run `python catalog_discovery.py catalog.raw catalog.sig` offline;
optionally supply `--observed identities.json` containing only exact separate
nonsecret provider/model pairs, not credentials or requests. It reports
tool-capable text metadata and provenance; claims and existing mechanism
labels must never be treated as current free pricing, account scope, health,
or admission. Unsupported and remote models remain discovery only. The
current native gateway still independently qualifies each exact account and
model; missing/invalid/older catalogue reports never disable or enroll routes.

### Optional independent xKiro and Requesty free accounts (source-only)

The existing stock `uif-tools` pool supports dormant independent account
bindings. No account is enrolled by the signed discovery catalogue or merely
by a credential file appearing on disk. The existing owner-controlled
service configuration must bind the respective reviewed account using
`UIF_XKIRO_KEY_FILE` or `UIF_REQUESTY_KEY_FILE` to its exact existing
owner directory `/home/user/.config/uif/{xkiro,requesty}-delivery`.
Only the daemon reads owner-owned regular mode0400 single-link files in its
existing private mode0700 directory. The manual `owner_key_entry.py` reads
hidden input directly from the Foo owner's terminal, never through a tool,
command argument, shell history, site, or chat. It refuses overwriting and
does not activate a provider. The operator must already have established
the correct owner, zero-charge entitlement and public-source/data scope.

* [xKiro usage](https://docs.xkiro.com/api/usage/) and
  [pricing](https://docs.xkiro.com/guides/pricing/): current metadata must
  confirm no paid plan, no spendable wallet and a positive daily free
  allowance. Exact live tool-capable zero-price free chat models qualify
  through the existing streamed tool continuation. Typed daily exhaustion
  holds just the account until UTC midnight. Missing evidence excludes
  only this account from fresh work.
* [Requesty free models](https://docs.requesty.ai/features/free-models):
  before binding, the owner must establish a no-payment, zero-balance,
  no-BYOK account and use the existing approved-models allowlist to
  exclude non-free routes. Standard inference key only; no additional
  admin credential. Live catalog price and no-training declarations must
  match exact named tool-capable models, never `policy/` or automatic
  routes. [Streaming qualification](https://docs.requesty.ai/features/cost-tracking)
  requires explicit zero request cost on both linked tool calls.
  Account-shared HTTP429 honors Retry-After or conservative retry cooldown.

Both remain within the existing stock router and current native shared pool;
no external fallback policy, automatic account signup, paid trial, premium
catalogue or model ranking. These source fixtures provide no live account
or delivery evidence. The existing original effect/custody behavior is
unchanged; provider errors are not evidence that an original was unsent.

The offline catalogue report retains all main model rows (including
non-tool text, image and audio) as typed discovery entries, plus the six
specialist arrays for embedding, transcription, video, search, decision and
specialist text. Each entry preserves exact provider/model identity, original
signed array provenance, enabled/capability/limit claims, and only an
existing catalogue mechanism label match. Duplicate identities within an
array, malformed typed fields, missing arrays or inconsistent signed counts
refuse the report. The same model identity in a distinct capability array
is retained separately. The existing tool-candidate report and separate
observations are unchanged; observations do not qualify additional modes.
No output field is an account entitlement, route admission, authorization,
zero-cost receipt or instruction to enable endpoint exposure. The report
records the SHA-256 of the exact verified public response.

### Dormant direct Groq and Z.ai free API candidates

The same owner-metadata binding supports `groq-delivery` or `zai-delivery`
through the existing private file workflow after the operator has verified
the exact no-payment, no-auto-topup, free-only account and public-source
terms. Standard inference key only; no management key, paid plan, or trial.
An authenticated model list alone does not prove account-level cost or plan.
Do not set `UIF_GROQ_KEY_FILE` or `UIF_ZAI_KEY_FILE` until that owner
verification, real cost evidence and existing admission qualification.

* Groq: the [Free limit table](https://console.groq.com/docs/rate-limits)
  intersected with the [production models](https://console.groq.com/docs/models)
  currently identifies GPT-OSS-20B and 120B as production tool-chat candidates.
  Query the exact authenticated live models endpoint; preview Qwen and
  safeguard and enterprise-only/other modalities are not this capability.
  The existing LiteLLM `groq/` provider dialect routes named models only.
  Stock usage pricing is nominal standard tariff, not actual Free account
  spend; verify actual billing/usage with the owner. Free and paid
  [account plans differ](https://console.groq.com/docs/billing-faqs).
* Z.ai: the [official prices](https://docs.z.ai/guides/overview/pricing)
  identify GLM-4.7-Flash, GLM-4.5-Flash and GLM-4.6V-Flash as free.
  Their [text](https://docs.z.ai/guides/llm/glm-4.7) and
  [vision](https://docs.z.ai/guides/vlm/glm-4.6v) documentation describes
  native function calling. Intersect exact current authenticated catalogue
  and documented free models; never infer from model-name substrings.
  Existing LiteLLM `zai/` dialect uses the standard
  [general API](https://docs.z.ai/api-reference/introduction), not the
  subscription/Coding Plan. Bundle exhaustion may spill into PAYG, so
  exact zero-spend account verification is essential. A positive reported
  cost on these zero-price candidates refuses qualification.

These dormant direct integrations accept the existing host-local function
tool calls, not provider-hosted search or remote MCP tools, explicit paid
service tiers or provider option overrides. Generic vendor 429 does not
prove account-wide quota exhaustion: the existing native deployment
cooldown remains independent, without suppressing healthy sibling models
or treating an unknown original as unsent. Existing provider route
behavior and shared pool selection are unchanged. Tests use synthetic
transport only and cannot establish real owner account entitlement.

### BazaarLink dormant named-free provider; Septor remains discovery-only

BazaarLink source uses the standard inference key, exact owner-file
`bazaarlink-delivery`, and the existing service environment binding
`UIF_BAZAARLINK_KEY_FILE` only after the owner verifies the actual personal
free-only account (no payment/auto-top-up, no BYOK, paid fallback OFF),
authorized public-source use, and current upstream terms. Do not register
an account or create a key until the one-time owner key/claim value can
enter the existing secure custody directly. No management key.

The documented [key info](https://bazaarlink.ai/en/docs/api/reference/keys/get-current-api-key)
and [credit balance](https://bazaarlink.ai/en/docs/api/reference/account/get-credits)
are read via the ordinary key: explicit free tier, non-management and
non-provisioning key, key usage scope, no per-key invoice/credit exposure
and zero available balance required. Unknown/malformed evidence excludes
only the account. The [live named catalogue](https://bazaarlink.ai/en/docs/api/reference/models/list-available-models)
must list an exact :free text variant and zero prompt/completion prices.
No auto:free, paid alias, model fallback chain, remote tools or add-ons.

The provider documents [X-Free-Fallback: false](https://bazaarlink.ai/en/docs)
returning 429 instead of paid fallback. Keep it in the stock deployment
binding and replace any conflicting case-insensitive header before a
selected request. Qualifying two linked streamed local tools must retain
the exact named model (or its same canonical base) and match the original
provider response ID with the [generation usage readback](https://bazaarlink.ai/en/docs/api/reference/account/get-a-generation):
successful status, actual known host, exact model, explicit zero billed
customer cost. Retrying delayed readback never re-sends the model request.
An unknown or paid receipt is not an admission or an unsent original.
Provider host-specific 429 does not establish shared account exhaustion;
only independently scoped rate metadata holds all of this account's
routes. No extra runner-wide hold or altered existing receipt semantics.

BazaarLink's [terms](https://bazaarlink.ai/en/terms) and [acceptable use](https://bazaarlink.ai/en/aup)
require authorized own use, no credential sharing/resale or quota evasion,
and upstream model-specific data terms. General free tier documentation
describes development/testing; no production SLA or blanket scope is
claimed. Actual owner public-source use and data terms remain prerequisite
to selection. This is source-only synthetic wire evidence, not live
entitlement, registration, real cost or deployed capacity.

Septor [pricing](https://septorlabs.com/docs/pricing) documents recurring
50 free-model requests and 250K tokens/day, distinct from the $1 expiring
signup grant, and optional auto-top-up. Its [authenticated model list](https://septorlabs.com/docs/models)
does not promise zero-price availability or remaining free allowance,
and the strict per-request budget examples use a positive amount. Do not
assume that an exact zero budget is accepted, enforced, or that quota
exhaustion cannot consume credits. Septor remains report-only discovery
until an authoritative native hard zero-cost cutoff and actual no-pay
owner account can be established. No synthetic test implies such an
undocumented provider guarantee.

### Explicit owner copy from a collected shell export (no activation)

The optional `owner_key_migrate.py` is an owner-side transfer, not a gateway
loader. It copies exactly one canonical literal export previously saved in the
owner's private `.bashrc` without executing shell code, exporting its contents,
printing a secret, or replacing an existing owner credential. The original
export is retained; it is never silently removed, and the key is not supplied
as an argument. Run only when the owner explicitly requests migration and the
protected source is reviewed. The expected existing source is UID1000, mode
0600, regular, nonlinked, and the target directory is UID1000 mode0700. Existing
custody's mode0400 exclusive writer remains authoritative.

| Collected export | Reviewed provider argument | Existing owner destination | Explicit daemon binding (future only) |
|---|---|---|---|
| `XKIRO_KEY` | `xkiro` | `xkiro-delivery` | `UIF_XKIRO_KEY_FILE` |
| `REQUESTY_KEY` | `requesty` | `requesty-delivery` | `UIF_REQUESTY_KEY_FILE` |
| `GROQ_FREE_KEY` | `groq` | `groq-delivery` | `UIF_GROQ_KEY_FILE` |
| `ZAI_FREE_KEY` | `zai` | `zai-delivery` | `UIF_ZAI_KEY_FILE` |
| `BAZAAR_KEY` | `bazaarlink` | `bazaarlink-delivery` | `UIF_BAZAARLINK_KEY_FILE` |

All destination paths are relative to `/home/user/.config/uif/`. Do not source
`.bashrc`, pass its values through a command or remote job, reuse a different
account's credential, or put these exports in the shared service environment.
Other collected variables are intentionally outside this reviewed helper. The
optional daemon binding remains separate and is not installed/enabled by this
copy. Current verified Free owner entitlement, exact named tools model and
existing public-source data scope are still required before ordinary use.

The signed catalogue is discovery only. DreamPrompting's current documented
named-mode contract refuses an unavailable exact model unless fallback is
explicitly enabled, and its free quota is rolling (500k tokens/5k requests per
24 hours). Its 5k-token *input* cap is not the model context size; ordinary
agent prompt plus tool schemas may not fit. Its published API does not establish
an exact inference-key billing/plan/BYOK readback schema. It remains discovery
only until actual owner no-purchase/no-BYOK evidence and bounded compatible
request sizing exist; do not infer an account grant from the metadata catalogue
or use the provider's paid tools/alternate router.
Sources: <https://dreamprompting.com/api-docs> and
<https://dreamprompting.com/pricing>.

The exact collected name for BazaarLink is `BAZAAR_KEY` (not
`BAZAARLINK_KEY`); the service binding retains its established `UIF_BAZAARLINK_KEY_FILE`
name. `JAMAIBASE_KEY`, `POWERTOKENS_KEY`, `UNOROUTER_KEY`, and other collected
provider variables are discovery/owner evidence only, not admission into the
shared tool-model pool. JamAI Base's recurring free allocation does not prove
a named tool model or hard no-pay cutoff; PowerTokens' published free rate does
not establish a no-charge account boundary; UnoRouter has named free routes
but a mix of official upstream tiers and free web-chat adapters with differing
data consent. Qualify only genuine official upstream identities, exact scope
and hard free account boundary before implementing any further dormant loader.
Sources: <https://www.jamaibase.com/pricing>, <https://www.powertokens.ai/models/glm-4.7-flash>,
<https://unorouter.com/en/blog/free-models-aggregated>.

### xKiro cold catalogue qualification

The stock gateway discovers all exact newly available free tool candidates.
Synthetic qualification alone observes the documented xKiro Free/no-plan
concurrency of one GLM request and two named Qwen `:free` requests. No overall
chat concurrency ceiling is published; the general request rate is account
specific. Stagger synthetic test starts by ten seconds to avoid a cold catalogue
burst. A typed upstream 401/402/403/429 pauses pending synthetic checks using
Retry-After when available, not ordinary dispatch or another provider. The
existing account quota classifier still determines actual account hold. Ordinary
requests continue to use the stock dynamic registry and native provider limits.
When no route is ready, discovery returns when the first healthy route becomes
ready rather than waiting for all remaining model checks. Those background
checks remain in the same registry. No model is dropped or ranked by pacing.

### Existing client retry account diversity

After a stock vendor-origin HTTP 429 and matching final Caddy HTTP 429, the
existing native call/run/issue/session correlation and canonical request
digest may select another currently eligible account on the next existing
client retry of that exact body. The previous request's final HTTP status
excludes a partially emitted 200 stream. A bounded in-memory record is
consumed once; absence, ambiguity, changed body or no fit alternative leaves
ordinary stock selection unchanged. This sends no additional request and
creates no persistent account hold, provider order, data scope or quota
exception. The existing stock input-fit check remains authoritative.

For the existing direct billing hold, the same previously recognized
structured code set can also be recovered from the original authenticated
OpenAI HTTP response when the mapped exception body is missing. Message-only
errors, other providers and mapped non-429 upstream statuses do not establish
this hard billing classification.

### Bounded Groq Free oversize fallback (one shared proxy)

The proposed stock ASGI entrypoint `stock_app:app` wraps the existing LiteLLM
proxy in the same process. Ordinary requests retain existing stock selection
and retry behavior. Only a complete terminal HTTP 429 before downstream
output, with an authenticated named Groq Free deployment's original provider
response explicitly identifying a per-request TPM overflow (requested >
verified 8000 limit), can authorize at most one alternate request-local
attempt. The exact original request bytes, generated call/issue/session/run
binding and canonical transport digest must agree. The existing stock
healthy/eligible and pre-call fit checks must accept an independent Free
account not already attempted. The additional pass disables its own stock
retries/fallbacks; no provider call if the fit set is empty. No body, account
record or retry intent is persisted; success streaming is not buffered.
Unknown or unsupported conditions preserve the original response.

This feature requires actual stock network-isolated transport qualification
before activation; the ASGI unit fixture is not an admission proof. Existing
gateway service, one shared alias, provider credentials and no-paid policy
remain unchanged. The protected installer must carry the exact same owner
bindings and local service identity; only the reviewed gateway source files
and ASGI target change. No additional client request or original issue replay.

For the narrow overflow recovery, the alternate must also retain exact
Free-only entitlement from that call's authenticated account discovery
(OpenRouter zero-spend key and zero-price route, or Workers Free grant),
still pass current stock readiness/fit and expiry checks, and reserve the
single physical deployment invocation before entering the adapter. An
ambiguous earlier failure, prior exact client retry whose account history is
not fully known, changed binding, or observed disconnect cannot authorize
the extra attempt. No new provider metadata call is made. Caddy observes
one final HTTP exchange; it cannot separately attribute an internal first
refusal and alternate. Stock synthetic transport qualification must verify
both physical outcomes before release.

When the optional physical alternate is reserved, one metadata-only
uvicorn event correlates both deployment observations by the existing exact
call/run/session/issue binding and transport SHA. It records the first typed
Groq refusal, reserved alternate account and observed stock deployment
outcome, plus client final status/completion. Reservation or absent/ambiguous
callback is never a successful provider receipt. No raw error, request,
response, credential, new sidecar or response mutation is involved.

Stock LiteLLM sanitizes the mapped exception request URL, and the terminal
wrapper can be a distinct exception instance. The exact authenticated
refusal therefore requires the original unmodified httpx HTTPStatusError
from its bounded unique exception chain, with the same original object at
deployment and terminal hooks, exact HTTPS Groq path/status/body type/code,
and stock Groq vendor-rate-limit category. No guessed or synthesized URL
qualifies.

## Independent discovery and recovery

Every fresh selection probes the enrolled accounts concurrently. A failed,
cancelled or timed-out metadata read excludes that account for the selection.
Only affirmative quota evidence counts as exhaustion. The metadata deadlines
do not cancel a model invocation. Concurrent callers share only an in-flight
probe for the same binding. Cancelling a caller still cancels its own request.

External file bindings are rechecked before selection and filtering.
Replacing a binding requires fresh qualification. Registered routes alone
cannot supply entitlement. Model availability can change without a restart
within the installed adapters. New protocols still require an adapter and
verified cost and data boundaries. No catalogue entry enables an account.

Run the gateway unit suite and `tests/delivery/gateway/test_router_filter.py`
with synthetic accounts. Check the separate service startup configuration
before claiming cold-start independence. These checks do not prove live
delivery, account eligibility or recovery of an uncertain original.
