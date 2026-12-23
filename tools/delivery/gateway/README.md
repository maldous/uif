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

### Optional protected public-exchange ingress (source only; not enrolled)

The ordinary shared socket strips host provenance, nonce, role and ordinal
headers. The separate `Caddyfile.public-disclosure.example` is **not** part of
the ordinary listener template: only the protected owner may append it after
verifying its canonical daemon-only directory (0700), socket ownership, exact
source manifests and unchanged stock backend. Never mount that socket or its
proof/manifest directory into a worker. Do not create data designations as
part of installation or credential discovery.

The optional native owner declaration is distinct from source authority. The
trusted host attestation relay can supply a bounded, one-time nonce record for
an explicitly designated complete request, exact run/issue/session/role and
canonical ingress digest, plus a per-deployment expected final wire digest.
The gateway consumes the private receipt once; independently verifies the
current owner manifest digest and exact approved body/deployment mapping;
rechecks current manifest and complete post-transform wire bytes immediately
before transport using the stock AsyncOpenAI client request hook; and claims
that proof once before a possible send. No original transport is replayed or
silently remapped after a wire claim.

Unknown scope excludes only the exact public-only provider classes; ordinary
eligible routes and the existing roster, cost, quota and source acceptance
rules remain unchanged. A positive data proof is neither account qualification
nor availability: only already-ready exact public chat deployments may compete
with normal routes. It does not authorize a different qualification prompt.
Native SDK types/protocol variants that do not have a verified final wire
observer cannot become public candidates. No provider key enrollment, data
grant or active private ingress is included in this source revision.

### Optional owner-declared public read closure v2 (source-only draft)

The existing exact-body v1 proof remains supported. A v2 class is only for a
fresh native read/evidence original, exact current owner/title/description,
clean public Git revision/tree, reviewed prompt/tool schema/launcher/config,
regular enumerated source blob hashes, exact initial full body digest, and
owner-approved structured public protocol IDs. The separate native issuer
and reviewed host launcher assets must be enrolled together. There is no
default class, no real designation, no registry enrollment, and no public
candidate for unknown/private data.

Only a single strictly structured read function call in the complete prior
stock streaming response may extend the chain. The host reads the pinned Git
object independently, reconstructs the exact observed stock read formatting
for a bounded plain-text subset, and compares the entire next body. Freeform
assistant content, arbitrary tools/results/arguments, opaque history, unknown
schema/dialect, changed data or unsupported format remain ordinary-only.
The gateway independently checks each protected host response receipt, prior
gateway wire-claim receipt, reconstructed source bytes/hash, exact bound
original and current owner declaration, and full candidate wire digest. The
only current stock OpenAI-compatible transform qualified is named model
substitution plus omission of assistant null content in a read call.

Persistent exclusive per-run/body attempt prevents duplicate public transport
even after a relay restart. Lost/unknown response is not re-issued to any
provider. A complete witnessed prior public wire and response is required for
a new derived public request. Positive continuation is intentionally not
rehydrated after abrupt host restart; existing native original custody must
hold unknown effects. The v2 pre-connect attempt is conservatively retained
unless a later exact no-effect reconciliation is separately qualified; v1's
exact known pre-connect release remains unchanged. Revocation is rechecked
before any public provider wire. Already-transmitted data cannot be retracted.

Before any deployment, separately verify current free/no-spend entitlement,
actual named linked-tool qualification and current stock registry readiness.
This class does not authorize discovery/qualification prompts or dormant
accounts. Only protected owner-approved data can leave the existing pool on a
public-only route; all other eligible ordinary routes remain available.
