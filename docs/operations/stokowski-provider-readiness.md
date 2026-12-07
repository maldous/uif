# Stokowski provider readiness

Evidence snapshot for 4 December 2026 AEDT. Review the scope and acceptance criteria in [UIF-1313](https://linear.app/maldous/issue/UIF-1313).

## Evidence update for 4 December 2026 AEDT

Foo still runs the included Codex workflow for UIF and OffMenu. The native
runner draft rotates eligible routes for fresh allocations, including when
Codex is available. The focused suite on Foo also exercised quota exhaustion
scoped to the affected account and preserved the original route when the
result of a send was uncertain. Live author and reviewer sender registration,
protected publication, Linear closure, slot release and refill remain to be
demonstrated with hosted alternatives. [UIF-1359](https://linear.app/maldous/issue/UIF-1359) ·
[Mixed-provider draft](https://github.com/maldous/uif/pull/301)

- **OpenCode Console Free.** The stock v2.3.2 client listed the signed-out
  `opencode/deepseek-v4.1-flash-free` route with zero input, output and cache
  prices. A retained signed-out synthetic turn completed with reported cost
  zero. In a network-isolated loopback fixture, the supported retry hook
  limited the stock client to one HTTP Chat Completions request in each of ten
  cases across author and review prompts. HTTP 429, HTTP 503 and interrupted
  streams invoked the retry veto. A context-limit error terminated with
  compaction disabled. The receipt SHA-256 is
  `4b11245c93e2d34d8a3fe46fc12adaa14a21773fded387fbc494a58b2930740b`.
  The loopback cases do not establish hosted account capacity, saved candidate
  custody or reviewer independence. [Console models](https://opencode.ai/docs/console/models/) ·
  [Stock client hook](https://opencode.ai/docs/build/plugins/server/#retries)
- **DeepSeek continuity milestone.** At 08:11 AEDT the signed-out stock
  client sent one synthetic request to the exact DeepSeek Free route and
  received HTTP 429. The provider reported its free usage limit was reached.
  The retry hook vetoed the next request. The client reached its outer timeout
  without yielding a terminal result or saved artifact. Session
  `ses_dc240c218ffezLzSptuMJAy8NO` has receipt SHA-256
  `7d7f78e12da8bf543d16823d92d58ae1d205d7b4010b81bf90c51d7a685ae4cc`.
  The receipt has no verified reset time. Keep this proof on the exact route
  when it becomes available. Native UIF-1359 remains in delivery-exception
  run 12 while the historical claim disposition is unresolved.
- **OpenRouter through OpenCode.** At 08:17 AEDT the configured Foo key
  matched the existing OpenRouter workspace key by fingerprint. Its verified
  limit was $0 including BYOK, with 1,000 free requests remaining. BYOK-only
  routing was off, and the workspace had no Baidu provider key. The exact
  Baidu ERNIE offer reported zero input and completion prices and omitted its
  request price. OpenRouter documents provider-side zero price caps, including
  a request cap for per-request pricing. The catalogue's missing field stays
  unknown. [Authenticated readback](https://windmill.aldous.info/run/01a23dc5-54c1-0409-6404-84050b334550?workspace=foo) ·
  [OpenRouter routing](https://openrouter.ai/docs/guides/routing/provider-selection)
- **Hosted structured output and billing.** One bounded synthetic request
  used the exact `baidu/ernie-5.5-flash-preview:free` ID, Baidu only, no
  fallback and zero prompt, completion and request caps. It returned the
  intended structured artifact. The original generation readback confirmed
  `baidu/ernie-5.5-flash-preview-20261110:free`, `total_cost: 0` and
  `is_byok: false`. The completion used the public OpenRouter API from Foo
  Windmill. A separate request on the same exact route returned a typed
  tool call with the expected path and content. Its original billing record
  also confirmed the exact version, cost zero and no BYOK. Repository tool
  execution, independent review and the native lifecycle remain unverified.
  [Structured result](https://windmill.aldous.info/run/01a23dc9-77fd-9750-28e9-a08b90cc4d4f?workspace=foo) ·
  [Structured result billing](https://windmill.aldous.info/run/01a23dca-02ec-90e5-6a50-e8e8f7838938?workspace=foo) ·
  [Tool call result](https://windmill.aldous.info/run/01a23dcf-4642-bb77-0860-6b15900a33c2?workspace=foo) ·
  [Tool call billing](https://windmill.aldous.info/run/01a23dcf-7224-d4be-bc51-c4c69ecc6155?workspace=foo)
- **OpenRouter inventory.** The captured Models and per-model Endpoints
  snapshot contains 13 free-designated IDs, with 12 `:free` IDs and one
  free router. Eleven exact provider offers reported zero prompt and
  completion prices. All eleven omitted the per-request price. Two aliases
  returned empty endpoint lists, and ScaleDown returned raw endpoint status
  `-2`. The inventory records capability hints and these exclusions without
  granting stage eligibility. The all-modality read found 27 free-designated
  IDs in total. Its 14 additional entries produce transcription, speech,
  embeddings, reranking or decision outputs. They remain visible outside the
  current text runner, including `perplexity/pplx-decider-v1.3:free` on the
  Decisions API. The standard snapshot SHA-256 is
  `72c3378d1ce603a7817ec95a60974f65f3a9bef3f4235fc53c70d7fbba4f2f12`.
  The all-modality addendum SHA-256 is
  `eff4fc618e2743bab800043c54bee7e2aac971b5dc3cc2f9e8f9782c7de851ed`.
  [Official model catalogue](https://openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties)
- **Google Antigravity CLI.** The signed-in Foo account showed Antigravity
  Starter quota. Two no-inference reads pinned CLI v1.5.23 and listed
  `gemini-4-hydrogen-low`, `gemini-4-hydrogen-medium`,
  `gemini-4-hydrogen-high` and `gemini-4-hydrogen-xhigh`. These are effort
  levels in one Gemini weekly pool. `agy usage --json` reported 100% remaining
  and reset `2026-12-10T21:51:00Z` with zero turns and zero tokens. The CLI
  metadata receipt SHA-256 is
  `c568561cbe28d8a6538c628b727684c3f84166c45467182ea6993d9c2393d617`.
  With `useG1Credits: false`, a bounded public Hydrogen Low request returned
  the exact structured response. The client reported two turns and warned
  that `--mode plan` had no effect with slash-command expansion disabled.
  The run therefore supplies structured-output evidence only. Usable author
  or review scope, bounded helper and retry behavior, and native enrollment
  remain to be verified. The synthetic receipt SHA-256 is
  `2b8ee80cbfc084256c00a4e07434a1c94d7f75dae450312f1c823c3444b046c0`.
  [Plans](https://antigravity.google/docs/plans) · [CLI reference](https://antigravity.google/docs/cli-reference) ·
  [Credit settings](https://antigravity.google/docs/settings)

## Historical status: 26 November 2026 AEDT

The reviewed guarded-idle deployment ([UIF #130](https://github.com/maldous/uif/pull/130))
was observed running with `free_route_unavailable` and zero restarts. That is
an idle health snapshot, not inference, publication, or delivery acceptance.

Cloudflare is one candidate, not a prerequisite. Assess all permitted
zero-added-cost routes and select the first that qualifies under the existing
admission controls. The advisory pool selector is not installed dynamic
dispatch. No live inference route was qualified in this snapshot.

- Cloudflare Workers AI: the historical candidate record did not qualify safe
  inference or quota enforcement. The December update below supersedes its
  account-access assumption.
- Existing OpenRouter and Groq access paths each returned HTTP 401. This is
  not a general finding about either provider or its free tier.
- Native Antigravity is present but unqualified. Other free routes assessed
  remain unqualified. Local Codex calls and paid, prepaid, or fallback routes
  were outside this assessment.

Provider tiers, access and runtime health can change. Catalogue availability,
third-party funding or possible future credits are not current authority to run.

## Evidence update for 3 December 2026 AEDT

Foo currently dispatches model turns through included Codex. The
[mixed-provider draft](https://github.com/maldous/uif/pull/301) tracks sender,
role selection, and protected publisher qualification. The historical
[UIF-1359 claim](https://linear.app/maldous/issue/UIF-1359#comment-083dc322-f093-49b5-91af-2ee997b4ca88)
still needs reconciliation under its existing owner.

- **OpenRouter through OpenCode.** The configured key had 1,000 free requests
  remaining, with 12 free models in the catalogue. The key has a zero cap that
  includes bring-your-own-key charges. The exact Baidu ERNIE 5.5 offer reported
  zero prompt and completion prices and omitted the per-request price. Live
  use still depends on complete price evidence, exact route selection, bounded
  internal retries, and the required tool protocol.
  [Authenticated readback](https://windmill.aldous.info/run/01a23b3c-b253-e686-e363-b4ad89c69ffa?workspace=foo) ·
  [Provider limits](https://openrouter.ai/docs/api_reference/limits)
- **Groq through OpenCode.** The configured Groq credential returned HTTP 401.
  An authorized credential readback is the next prerequisite for this backend.
  [Foo receipt](https://windmill.aldous.info/run/01a23b37-d5be-ee48-e31d-11da604b91d7?workspace=foo)
- **Gemini.** The existing Foo credential returned HTTP 403 on a
  metadata-only read for `gemma-4-31b-it`. The credential custodian owns
  current Google AI Studio access and quota readback.
  [Foo receipt](https://windmill.aldous.info/run/01a23b41-3228-bc0f-54f5-b2368e9496be?workspace=foo) ·
  [Google rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)
- **Cloudflare Workers AI.** The configured connector returned HTTP 403 for
  the OffMenu Free account. The exact GLM reservation is 862.208 neurons
  against UIF's 7,500-neuron application budget. The existing Free-account
  custodian owns the current account, usage, liability, and direct sender
  readback.
  [UIF-1325](https://linear.app/maldous/issue/UIF-1325#comment-b17703a6-e2a7-4bf0-88d7-42a3047c3b4e) ·
  [Free-plan limits](https://developers.cloudflare.com/workers-ai/platform/pricing/)
- **OpenAI Responses.** The linked ChatGPT Pro grant has USD 175 available
  through 19 December. Unattended operation still needs a current account
  observation and a machine-enforced bound that excludes paid overage.
  [Grant program](https://developers.openai.com/api/docs/guides/chatgpt-api-credits) ·
  [Billing cutoff behavior](https://help.openai.com/en/articles/8264644-setting-up-and-managing-prepaid-api-billing)
- **Local Qwen.** In a no-egress run of pinned Core, a real Qwen3 author
  saved a sealed artifact and a separate Qwen3 reviewer approved its exact
  digest. Core closed the simulated issue and refilled the same one-slot
  pool with zero Codex calls. The fixture supplied the author tool harness
  and simulated the GitHub and Linear effects. Production still needs a
  mounted tool-capable sender and destination readback. The fixture receipt
  SHA-256 is `d8ab8184f5ef07aede322e53cbbeaa14a09c5e3031b4cbdc635c85af41050036`.

## Requested routes

| Route | Verified or supported | What must pass before any live use |
| --- | --- | --- |
| **Cloudflare Workers AI, OffMenu Free** | Optional zero-added-cost candidate; the observed guarded-idle service does not qualify live inference. The bound model is `@cf/zai-org/glm-4.7-flash`; previous readback on the named Gateway was Standard, not Unified Billing. The current connector cannot read the expected Free account (HTTP 403). [Free allocation](https://developers.cloudflare.com/workers-ai/platform/pricing/) is 10,000 neurons per UTC day; UIF's stricter limit is **projected below 7,500**, not a provider setting. [Adaptive GraphQL](https://developers.cloudflare.com/analytics/graphql-api/sampling/) is not an account-wide hard bound. | Read the approved account, exact gateway/model/no-fallback, cutoff window and receipt completeness without inference. Establish authenticated unsampled account-wide upper bound, or exclusively fenced and reconciled all-producer accounting. Include gaps, unresolved reservations and worst-case physical call. No personal Paid substitution or unapproved activation. |
| **Codex, included signed-in plan** | UIF-1321 allows one stock ChatGPT subscription account for ordinary turns. An explicit subscription exhaustion closes this route temporarily. | Verify the protected App Server uses the configured ChatGPT account and excludes API-key and paid-credit fallback. |
| **OpenAI Responses, existing promotional account** | Approved separate qualification path, not Codex API-key mode. Existing no-inference model-list readback and offline wire checks do not prove Responses grant eligibility or billable-path exclusion. [OpenAI spend limits](https://developers.openai.com/api/docs/guides/spend-limits) are a backstop, not an exact grant meter. | Read actual grant balance and expiry from the approved account, prove model/project eligibility and no purchased credits or auto-recharge fallback. Apply the 15%/10% grant rules on trusted fresh balances and bounded next attempts. |
| **OpenCode → Groq Free** | Separate client/provider binding. OpenCode v2.3.2 was seen on Foo, not proof of active auth, included quota, configured model or safe dispatch. [Groq limits](https://console.groq.com/docs/rate-limits), [OpenCode CLI](https://opencode.ai/docs/cli/commands). | Confirm Free org/project and exact installed client/provider/model supports the required tool protocol. Prove org-level counters/reset, no paid route, no unmetered subagents and no internal retry outside the sender fence. |
| **OpenCode → OpenRouter `:free`** | Another independent binding; a free suffix is not proof the client sends the intended model and routing header/body. [Limits](https://openrouter.ai/docs/api_reference/limits), [provider routing](https://openrouter.ai/docs/guides/routing/provider-selection). | Verify exact free model and permitted endpoint, disable alternate model/provider and paid balance draw; read back account quota and keep body/routing controls pinned. Fail closed if the route stops being Free or cannot be pinned. |

## Assessment lanes, disabled by default

| Route | Status and next no-spend check |
| --- | --- |
| **Google Antigravity CLI** | [Personal Free OAuth](https://antigravity.google/docs/cli/install/), [headless machine output](https://antigravity.google/docs/cli/headless/), and [explicit model selection](https://antigravity.google/docs/cli/reference/) are documented. [Interactive usage](https://antigravity.google/docs/cli/commands/usage) is not a verified atomic headless meter. Verify exact client and account, model availability, effective [`useG1Credits` off](https://antigravity.google/docs/cli-settings), observable quota windows and bounded internal retries/fallback. Do not run a prompt to test any of these prerequisites. |
| **Claude Code** | [Headless `claude -p`](https://code.claude.com/docs/en/headless) exists. `--bare` does not use subscription OAuth; documented retries can be quiet. Anthropic [plan/programmatic guidance](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) distinguishes signed-in subscription use from linked Console API credits for eligible plans. No Free headless entitlement established. Require exact entitled account, included allowance, no extras or paid fallback, and bounded physical sends. |
| **GitHub Copilot CLI** | [CLI supports all plans](https://docs.github.com/en/copilot/get-started/cli-quickstart), but [Free and Student are auto-model-only](https://docs.github.com/en/copilot/get-started/plans) and do not satisfy the fixed-model rule. Do not treat this as retired GitHub Models or add a subscription. |
| **Other free catalogues** | [OpenCode Console](https://opencode.ai/docs/console/models/), [Kilo](https://kilo.ai/docs/gateway/usage-and-billing), and [Vercel AI Gateway](https://vercel.com/docs/ai-gateway/pricing) are assessment-only. Recheck the exact model and account, supported client, trial expiry, data-use rules and included-only billing with public metadata before considering fixtures. A changing list, an available model or a promotional balance does not grant live use. |

## Interface crosswalk

These are evidence states, not a new allowlist. A public catalogue or a model
list proves discovery; an authenticated no-inference readback can establish
account access and only the limits it actually reports. Neither grants
dispatch authority. Existing route admission governs live use.

| Interface | Access and current evidence |
| --- | --- |
| **Native Codex App Server / Codex SDK** | Signed-in ChatGPT account; UIF has an abstract reader for `account/rateLimits/read`, but the normal installer has no mounted `TrustedMetadataPort` and reports `reader-unmounted`. This is the included Codex entitlement, not an OpenAI API grant. The RPC can refresh managed authentication; an abstract reader or existing native access does not establish a passive observer or qualify a Stokowski route. |
| **OpenAI Platform Responses / Agents API** | Separate API organization/project and scoped API credentials. The [ChatGPT API credits program](https://developers.openai.com/api/docs/guides/chatgpt-api-credits) distinguishes linked API credits from Codex API-key usage. UIF has a disabled Responses admission/settlement seam ([#137](https://github.com/maldous/uif/pull/137)); no live grant proof or mounted [hosted Agents API](https://developers.openai.com/api/docs/guides/agents-api/overview) route established. |
| **OpenAI-compatible Chat Completions** | OpenCode is a client, not an entitlement. Existing OpenRouter and Groq bindings returned 401. Public free-model/tool support does not qualify an exact provider endpoint or rule out automatic retries, alternate models, or auxiliary sends by the installed client. |
| **Cloudflare Workers AI native API** | The Free plan readback and model catalogue are confirmed evidence of plan and discovery only. Neither proves the complete account-wide usage bound required by the existing route. |
| **Gemini Developer API / Vertex AI / Antigravity** | Gemini offers [native and OpenAI-compatible](https://ai.google.dev/gemini-api/docs/openai) APIs with a Gemini key and project quota; the existing reference is disabled. Antigravity direct CLI is present but unqualified. Its [Python SDK](https://antigravity.google/docs/install/#programmatic-authentication) documents Gemini key, Vertex/ADC or offline local auth, not consumer IDE OAuth as SDK auth; [direct CLI/CI is distinct from consumer wrapping](https://antigravity.google/docs/faq). No verified Vertex route here. |
| **Anthropic Messages / Claude Code** | Messages uses Anthropic API credentials and billing; signed-in headless Claude Code has separate entitlement. No current eligible binding or included-only allowance established for either. |
| **Other typed candidates / local runtimes** | Legacy metadata-only tooling checks catalogues for Hugging Face and Nous, account state for Fireworks, and balance for DeepSeek; none is an inference receipt. Cerebras, Cohere, Mistral, NVIDIA, SambaNova, Together and Z.ai are disabled references, not usable routes. Codebuff/Ollama drafts do not establish a qualified relay or local daemon. GitHub Models is [retired](https://docs.github.com/en/github-models), not the Copilot CLI. |

### Refresh the provider catalogue

Use the existing Foo Windmill connection to list named provider references and
their resource, variable, or script metadata. If the owner supplies a Foo Bashrc
binding, use its named reference through that owner-approved interface. Keep
credential resolution and provider requests with the authorized runtime. A
missing or inaccessible reference holds that direct route independently of
other bindings.

The existing catalogue projector reads the `data[].id` shape for [OpenAI](https://developers.openai.com/api/reference/resources/models/methods/list),
[Mistral Studio](https://docs.mistral.ai/api/endpoint/models), and
[OpenRouter](https://openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties).
It also reads `models[].id` from the [xAI language catalogue](https://docs.x.ai/developers/rest-api-reference/inference/models#list-language-models).
The projector retains explicit model IDs only. Its observations establish
discovery and carry no pricing, quota, or dispatch permission.

An owner-mounted catalogue reader can use `catalogue_diagnostic` to join the
existing diagnostic pollers with its own freshness window. Each fresh response
replaces that reader's model list. Expiry clears the displayed candidates, and
failures back off only the affected reader. Use `openrouter-models` to project
explicit `vendor/model:free` variants and `openai-models` for an approved
OpenAI-compatible upstream used by OpenCode. These entries stay diagnostic.
The owner still supplies the scoped read-only client and verifies capabilities,
account entitlement, and the exact route before any send.

On refresh, a newly listed model can enter assessment under the existing owner.
An unavailable, stale, or incomplete read cannot renew an earlier availability
observation. Recheck an exact configured route before dispatch and reconcile any
outstanding original under its original account and model. Treat direct API and
router routes for the same model as separate bindings. A direct account, client,
supported protocol, and usage window must qualify on their own. On OpenRouter,
require the exact `vendor/model:free` model and a current no-cost route with the
required tool support, approved data handling, bounded retries, and no alternate
models or paid fallback. The first live scope remains the authorized OffMenu
rollout under the existing shared reservation and effect fence.

### Interpret the candidate roster

The [candidate descriptors](../../src/uif/provider_candidates.py) retain the
owner's [9 November 2026 inventory](../../config/windmill/observed-2026-11-09.json)
of 21 references across 18 provider families as diagnostics. A reference
identifies a candidate family; it does not establish
a current credential, model, capability, included allowance or sender. Unknown
model and capability fields remain unknown rather than excluding potential
routes or treating them as qualified. Credential references and account
observations are not copied into journal status.
An inventory record's `deployed` or `draft` state describes that resource,
not a mounted runtime adapter or dispatch permission.

The roster preserves Codex's separate signed-in metadata path and the exact
Workers AI `@cf/zai-org/glm-4.7-flash` path. The latter's documented reasoning
and function-calling capabilities do not qualify account quota or a sender.
An exact mounted GLM adapter retains its own evidence row; otherwise the GLM
descriptor is diagnostic-only. Existing qualified dynamically mounted adapters
remain available through their own evidence and admission rules.

Both commissioned idle and routed construction join these descriptors to the
existing discovery lifecycle. Structured journal status exposes only candidate
ID, reader status, metadata state and dispatch hold. `reader-unmounted`,
unavailable metadata and a sender/entitlement hold describe different missing
facts; none is an eligible sender. Fresh metadata alone cannot install or
promote a route. The existing conservative quota, entitlement, capability and
physical-send fences still govern every actual request. Source and fixture
coverage do not prove these descriptors are installed in a running service.

### Codex roster status

The normal launcher exposes `uif_provider_roster()` during the existing
discovery lifecycle. It reports each installed sender's reader state and lists
Codex App Server as a configured candidate. The current normal installer has
no `TrustedMetadataPort`, so it reports `reader-unmounted`. The task-host
usage tool calls the same `account/rateLimits/read` RPC. The exact Codex
0.171.0 source uses the refresh-capable auth manager for that RPC. Its
`ordinaryUsageAllowed` field is a nullable included-use observation checked
against the active account. The passive `account/rateLimits/updated` event
carries only a rate snapshot, without the account, login session, or auth epoch.
[Account handler](https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/app-server/src/request_processors/account_processor.rs#L1193)
[Auth manager](https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/login/src/auth/manager.rs#L2699)
[Account protocol](https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/app-server-protocol/src/protocol/v2/account.rs#L748)

For a no-inference version diagnostic, `codex app-server daemon version`
checks the managed daemon separately from `codex --version`, which identifies
the CLI. Do not infer either version from the other or treat a version readback
as account, quota or dispatch evidence.

With a qualified same-account, same-session port that prevents refresh and
inference mounted, the same discovery loop
publishes current windows and typed credit diagnostics from the exact metered
bucket. An explicitly null window leaves the other valid window visible.
The sender still needs independent proof of every applicable window.
Changed or stale evidence drops out of the current view. The credits
snapshot describes account state. Credit-backed dispatch requires its own
bounded and authorized spending controls. Included-allowance dispatch still
requires exact verified entitlement, capability, quota and sender fences.

### Stock Codex subscription turn

For ordinary read-only turns, the protected `build_binding(*, path, unit, stage)`
factory can return a `StockCodexBinding` instead of the passive-observation
adapter. Install the UIF `stock-codex` extra for this binding. Supply the
existing auth scope, configured model, ChatGPT user ID and plan type, and the
absolute Unix socket path of the owner-controlled stock Codex App Server
0.171.0, configured with `forced_login_method = "chatgpt"`. The owner supplies
`included_only=True` for the confirmed account. Matt confirmed that his Pro
account stops at the included allowance and has paid credit fallback disabled.
Foo's prior bounded diagnostic verified ChatGPT sign-in. The rollout owner
still needs to confirm that the protected socket serves the configured account.

UIF checks the account on the connection used to send the turn and retains the
intent under the existing shared claim. A preflight refusal leaves no original.
An uncertain send leaves an original held for reconciliation, including after
restart. UIF uses the assistant summary in `turn/completed` as the terminal
result. A model reroute or provider auth recovery on that turn holds its
original. A stock terminal `usageLimitExceeded` result is retained and pauses
new Codex turns for five minutes in the running service. The stock route uses the server's own rate
enforcement. Workers AI and OpenRouter retain their existing budget checks.
Marked assessments, independent review and publishing retain their existing
authority paths.

### Passive-observation Codex adapter

The regular native launcher can use an installed `ManagedCodexBinding` for an
owner-approved, read-only, ordinary Codex stage. It reads a passive observation
attributed to the exact account, CLI auth scope, authentication epoch and
model. The protected port supplies the verified subprocess environment and
invokes the existing native `run_turn` once. The effective workflow model must
match the evidence, and the native CLI timeout is limited to the duration
reserved for that turn. An App Server notification may only serve as evidence
when the owner can bind it to that CLI scope. The existing 15% new-turn floor
applies to every required window, including outstanding use and the next
bounded turn. The installed sender must hold the current native claim and
atomically enforce the same binding, included-only execution, and
original-receipt lookup for that managed session. Its verification covers the
effective CLI configuration in the admitted workspace, including any route
overrides, internal retries and cancellation behavior.
For a new ordinary turn, the managed subscription route precedes a fresh
OpenRouter alternate. A retained OpenRouter original remains on its route.
Switching to an alternate requires the managed Codex original to be clear.
The native composition persists a bounded intent in the existing private
original journal before invoking the CLI, and retains its terminal result
before returning to the scheduler. An interrupted or already retained
original holds the attempt for reconciliation, even if the port was unmounted.

The commissioned renderer accepts `--managed-codex-pin` for the SHA-256 of
the owner-reviewed `uif/stokowski_cloudflare/managed_codex_owner.py` archive
member. Its `build_binding(*, path, unit, stage)` returns the existing
`ManagedCodexBinding` for the protected selector record and installed service
identity. The member is optional. A route-null profile without it keeps the
supervised idle behavior.

A Codex-only stage uses `route: null` in the protected authority record and
`provider_mode: codex` in the existing native policy. **Route-null is not an
idle-record schema.** With the mounted stock sender, the launcher enters the
full [managed composition loader](../../src/uif/stokowski_cloudflare/native_composition.py).
Start from the approved authority and installed native identity. Bind the
exact `repository_id`, `workspace_id`, `project_id`, `workspace_root` and
`assignments` for that stage. Verify the shared authority's actual project
scope. Copying the shorter idle record and renaming its stage cannot start
managed composition.

For the intended first ordinary issue, bind the exact source, reconstruction,
attempt and private workspace to the owner assignment and the native policy's
matching admission record. Use the actual native workflow stage with runner
`codex`, explicit `permission_mode: plan`, and no write roots. Do not label an
unqualified stage as plan or substitute an assessment/review/publish sender
contract. An empty admissions map deliberately allows no work. It is not
evidence that the intended workload is eligible. The matching Control grant
and current claim are separate live observations.

The stock App Server path uses the same private installed socket, verified
signed-in account and effective model, server-enforced limits, and one
original reservation before send. Keep route readiness and terminal results
in existing readiness and original-operation reports. Recover uncertainty
by observing the same original; do not resend or use a different route by
guessing. Codex-only limits sender selection, not expected operation: still
report installation, route readiness, claim, result, independent disposition,
settlement, recovery and genuine refill separately. No Workers AI or
unbound CLI fallback is enabled by this mode.

Installation of the passive adapter needs the owner member backed by current rate availability
attributed to the exact signed-in CLI scope and epoch, with an atomic
`dispatch_fenced` implementation for that same scope. Foo's retained CLI
0.171.0 probe confirms ChatGPT sign-in and a successful bounded turn.
`codex exec --remote` can select an existing App Server, making it a candidate
for a protected same-server binding. The transport still needs a source that
attributes availability to the consuming auth epoch and reserves the bounded
turn. Neither is present in the retained Foo probe.
[Foo probe](https://windmill.aldous.info/run/01a228fd-9a44-29a7-969e-e8f471de7420?workspace=foo)
[Codex exec arguments](https://github.com/openai/codex/blob/ccf9be8cc458bd6b8336fe84d68d8893f2691a5e/codex-rs/exec/src/cli.rs#L20)

### Marked assessments in the mixed-route launcher

The existing mounted-authority path can prefer managed Codex for ordinary
turns while retaining Workers AI for marked assessments and the independent
review account. A fresh marked assessment obtains its one-use permission
through the authenticated authority. The authority's report check and
successor attestation both derive the structured report from the exact
verified provider original and response in authority custody. The publisher
uses that original. The local Codex intent and result journal does not supply
this authority record.

A Codex assessment needs a same-fence, one-use provider original and verified
structured result readable by that existing authority. Its result must reuse
the existing assessment schema, deterministic renderer and report
publication. Keep the independent reviewer and publisher roles, source
checks, and Workers AI quota controls on their current paths.
[Authority assessment original](../../services/shared-authority/authority.mjs)
[Native assessment report renderer](../../src/uif/stokowski_cloudflare/fresh_assessment_render.py)

### Reusable offline protocol fixtures from ANQR

[ANQR #217](https://github.com/maldous/anqr/issues/217) records the archived
LiteLLM alias returning Chat Completions but 404 on Responses; preserve that
distinction rather than treating an OpenAI-compatible model list as a protocol
test. [#1158](https://github.com/maldous/anqr/issues/1158) distinguishes the AI
SDK bridge from the historical Codebuff SSE relay. Reuse those patterns with
synthetic streaming, cancellation and tool-call round trips, not old URLs or
credentials. [#200](https://github.com/maldous/anqr/issues/200),
[#202](https://github.com/maldous/anqr/issues/202) and
[#212](https://github.com/maldous/anqr/issues/212) document catalogue/cooldown
separation, attempt caps and all-routes-exhausted behavior;
[#1074](https://github.com/maldous/anqr/issues/1074) and
[#759](https://github.com/maldous/anqr/issues/759) capture integration and
deterministic fixture patterns. These are historical source references, not
current bindings. [UIF-289](https://linear.app/maldous/issue/UIF-289) explicitly
separates the selected V3 path from revival of the archived harness.

## Admission proof

Use existing no-inference seams, not a new scheduler: pin sanitized client/model/route metadata and test only synthetic wire plus offline refusal paths (wrong identity, quota stale or missing, 402/429, amount at cutoff, fallback attempted and lost receipt). Independent shared account/issue fencing must own the actual send; a CLI wrapper, a local budget reservation or a green fixture alone cannot do that. Hold unknown originals and their reservations. Verify release/ownership separately; a reset never starts the service or replays work. Record original operation, child cleanup and exact installed versus offline scope without credential values.

## Supervised idle startup

There are three distinct startup paths. The guarded-idle trial below uses
`uif.stokowski-remote-idle/1` and authenticates stopped authority. A commissioned
normal mount can instead use `uif.stokowski-remote-authority/1` with an explicit
`route: null`. That branch authenticates the exact installed unit, stage,
native identity and coordinator epoch through the mounted startup challenge,
then serves commissioned no-route supervised idle within the existing
`NormalProviderDiscovery` diagnostic lifecycle, even with no eligible sender.
It keeps the process alive and rechecks authority without a scheduler,
physical provider sends, claims or publication. The built-in Codex candidate
reports `reader-unmounted` unless a separately qualified metadata port is
mounted; only genuinely mounted diagnostic readers refresh on their existing
backoff schedule. Metadata observations do not install a sender or promote
idle into dispatch. Installing an exact route binding uses the existing
controlled release process, without an additional gate.

A runtime with an exact configured route starts its existing discovery
lifecycle even when that route's evidence is unavailable. Readers keep
observing on their existing reset/backoff schedule; fresh admissible evidence
restores eligible dispatch in the same process. Stale evidence, pauses and
uncertain originals retain their existing holds. Recovery of evidence for an
installed route differs from installing a route into a no-route mount.
[Startup selection](../../src/uif/stokowski_cloudflare/native_composition.py),
[commissioned idle loop](../../src/uif/stokowski_cloudflare/launcher.py),
[commissioned startup fixtures](../../tests/delivery/test_commissioned_normal_service.py)
and [same-process discovery recovery fixture](../../tests/delivery/test_detached_normal_launch_worker.py)
define and cover these paths; fixture coverage is not installed runtime proof.

### Guarded-idle trial installation

The existing Foo operator must authorize and install the exact reviewed
launcher stage through the protected installation process for
`stokowski-foo.service`. The unit's existing activation condition and the
protected `ACTIVATION_AUTHORIZED` marker still apply. Idle selection comes
from the root-controlled `selector-v1/remote-authority.json` of that stage.
Its schema is `uif.stokowski-remote-idle/1` with only `unit`, `stage`, `origin`,
`access_credential`, `native_identity`, `coordinator_epoch` and `hold_reason`
alongside `schema`. The reason is `free_route_unavailable` or
`free_quota_unavailable`. Bind the same native identity, authority and policy
pins to the installed stage. Never put credential bytes in this record.

The guarded process authenticates a fresh stopped status at that exact
epoch and reports its hold in systemd status and the journal. It runs no
scheduler, HTTP server, issue admission, provider calls or publication, and
exits on the normal service stop signal. Idle cannot promote itself.
The commissioned paths above retain their authenticated startup receipt and
existing installation controls. Configured route evidence can recover through
the running discovery lifecycle without another installation or restart.

### Detached operator preflight

After source review, the trusted Foo operator must provision the reviewed
preflight tool and a root-controlled packet for the exact admitted stage.
The following command uses the proposed stage for PR #114. The profile fixes
the target to `stokowski-foo.service`. Run as the named non-root operator in
the admission, including when the approved Foo runner is used as transport.

```sh
/usr/bin/python3 -I -S -B /var/lib/uif-stokowski/idle-upgrade/guarded_service_upgrade.py \
  --profile uif-idle --stage uif1313-idle-a22fbb2
```

The operator's protected loader supplies the following under
`/var/lib/uif-stokowski/idle-upgrade/uif1313-idle-a22fbb2/`.

- `admission.json` (`uif.guarded-upgrade-admission/1`) binds the exact profile,
  unit, stage, operator name and UID, and SHA-256 of each witness below.
  Set `issued_at` and `expires_at` in UTC epoch seconds, at most five minutes apart.
- `review.json` (`uif.guarded-upgrade-review/1`) records the actual
  author-distinct acceptance of the exact head, stage, bundle, launcher,
  idle config and current parked unit. The parked-unit pin is the SHA-256
  of the exact `systemctl --no-pager cat stokowski-foo.service` bytes.
- `confirmation.json` is the original trusted host-owner confirmation.
  The admission binds its complete byte hash. The preflight does not
  originate this confirmation or interpret a caller statement as approval.
- `quiescence.json` (`uif.guarded-upgrade-quiescence/1`) binds the unit and
  parked-unit pin to a fresh operator observation of zero inflight work,
  stopped children and no unresolved operations.
- `bundle.tar` is an uncompressed, independently reviewed idle-stage bundle
  with `launch.py` and `selector-v1/remote-authority.json` at their fixed
  relative paths. Use regular files and directories without link entries,
  credentials or an activation marker.

The command only reads and emits an advisory JSON plan. Its output cannot
authorize a later write. Repeating it cannot replace an existing stage.
The allowlisted legacy OffMenu profile remains with its existing owner-only
loader.

### Detached apply transaction

`guarded_service_upgrade.apply("uif-idle", stage, admission=admission, host=host)`
is an in-process entry point for the separately qualified Foo loader. The
installed loader, not a CLI caller, must authenticate `ApplyAdmission` using
the host-owned approval and exact preflight bytes. The admission also pins
the actual lock custody, operation ID, prior selection and exact idle
selection. The preflight command remains read-only.

The required host adapter must hold the protected selector lock for
`stokowski-foo.service`, including proof that all permitted selector writers
and unit start paths honor that custody. Under that lock it must:

- Authenticate the admission, rerun the actual quiescence and preflight
  checks, and verify the sealed idle stage and current selector by hash.
- Durably create a write-once intent fenced by both operation ID and prior
  selection. Expose both fences and completion for exact retry readback.
- Compare and select only the verified idle stage, rechecking the passed
  deadline at the write boundary. Preserve the prior stage and the existing
  activation condition, with a separately accepted restore procedure.
- Read back the effective selected stage and record completion durably.
  An intent without an exact completion requires the host owner to reconcile
  the original effect before another attempt.

### Linux selector bootstrap and apply

The current parked unit launches a fixed stage directly. Its effective
`systemctl cat` pin is
`96c56b11f328c4d97df40e5d5ab705d4c85c6cd31c96cbacaca699ca05873502`.
The existing OffMenu and UIF quota locks cover other resources.

The qualified Foo operator must independently authorize the one-time
bootstrap before running apply. Preserve the parked unit and its sole drop-in
`50-uif1313-stopped-guard.conf`. Confirm the exact parked-unit pin, live
quiescence, both markers absent, and that all permitted stage-selector
writers and activation operators use the new custody boundary. Install the
reviewed `guarded_service_upgrade.py` at the protected path above and the
exact `60-uif1313-idle-selector.conf` in the existing unit's drop-in directory.
The new drop-in replaces the one parked path condition with the idle
stage's marker condition. The selected launcher independently checks that
marker again. Qualify this migration and any required daemon reload on the
host, then record the new effective unit SHA-256 and retain the original
definition and stage. Apply itself runs no daemon reload.

Provision the fixed, nonempty, root-owned `selector.lock` (mode 0644) and
root-only `receipts/` below `/var/lib/uif-stokowski/idle-upgrade`. Initialize
`selection.json` with the exact bytes
`{"mode":"parked","stage":"uif1313-guarded-1f45bd56"}` (no newline).
Pre-materialize the independently accepted stage at
`/opt/uif-stokowski/uif1313-idle-a22fbb2`, with regular root-owned files,
the exact reviewed modes, and `venv/bin/python3.12` as the sealed executable.
The loader verifies the actual tree against the full reviewed tar. It does
not extract input archives or create the stage for you.

The admitted non-root operator can run the documented preflight command
with `--action sealed-preflight` to derive the exact plan, selector and lock
pins. The trusted host admission controller supplies a protected
`linux-apply.json` in the same packet directory. Its
`uif.foo-idle-apply/1` record includes the `ApplyAdmission` fields, the
operator-admission file hash, and both the original and bootstrapped unit
pins. It must bind the independently verified host approval as already
recorded by the operator admission. Transport access cannot issue this file.

After exact review and host admission, the fixed apply command in the
approved Foo root runner is:

```sh
/usr/bin/python3 -I -S -B /var/lib/uif-stokowski/idle-upgrade/guarded_service_upgrade.py \
  --profile uif-idle --stage uif1313-idle-a22fbb2 --action apply
```

Use workspace `foo` and the existing `u/admin/foo_root_jobs` transport.
The adapter locks the already-provisioned selector, creates durable original
receipts, changes the selector atomically and reads it back. Its ExecStart
use holds the same lock in shared mode across exec and checks the selected
interpreter, launcher, config and activation marker. Apply performs no
service start, marker write, provider call or legacy action. If a receipt or
selector disagrees, preserve both and reconcile the original. The restore
operation and any activation remain separately qualified host actions.

### Post-apply verification for the Foo owner

The approved operator can use the existing root runner as transport for the
read-only receiver after the protected apply completes. Set
`operation_id` to the original apply operation from the host receipt.

```sh
/usr/bin/python3 -I -S -B /var/lib/uif-stokowski/idle-upgrade/guarded_service_upgrade.py \
  --profile uif-idle --stage uif1313-idle-a22fbb2 --action activation-preflight \
  --operation-id "$operation_id"
```

The verifier holds the same exclusive selector lock as apply. It checks the
original protected packet, operator binding, review and witness hashes, intent,
selection receipt and prior-selection fence. It also verifies the exact sealed
bundle against the selected bytes and rechecks the stopped effective systemd
unit and both absent markers. It does not change the selector, service, packet
or marker. A successful readback is a snapshot, with the lock released before
it returns. A future issuer must recheck the bindings under the same lock and
obtain fresh quiescence and an operation-specific decision from the actual
authenticated Foo owner before issuing a marker.

For independently signed confirmation verification, the existing Foo host
owner must enroll the already-authorized operator's existing OpenSSH public
signing key at `/etc/uif-stokowski/activation_allowed_signers` through the
owner-controlled Foo administration surface. The file must be protected and
contain one ordinary allowed-signers entry with the original admitted operator's
exact account name as its sole principal. Wildcards, multiple principals and
signer options are refused. The command does not enroll the key and cannot
derive an authorized signer from chat or runner identity.

The enrolled host owner signs a JSON file named `activation-confirmation.json`
with exactly `schema` (`uif.foo-idle-activation-confirmation/1`), `action`
(`authorize_idle_marker`), `operation_id`, the returned `preflight_sha256`,
and integer UTC epoch seconds `issued_at` and `expires_at`. The window is
at most 300 seconds. The owner executes the existing-key signing action in
their own trusted environment.

```sh
ssh-keygen -Y sign -f "$existing_operator_key" \
  -n uif-foo-stokowski-idle-activation activation-confirmation.json
```

The owner supplies only the JSON and detached signature to the protected
packet directory. Run the same receiver with
`--action verify-activation-confirmation` and the same original operation
ID. It checks the explicit signature against the single enrolled principal
under the selector lock and returns only hashes and the expiry. An absent
enrollment or invalid, stale or mismatched confirmation is refused. The
verification result does not issue admission, place a marker or start a
service. Host bootstrap and those effects still require their own reviewed
owner path.

### Signed issue and one guarded idle start

The qualified Foo owner must first enroll the existing operator key at the
protected allowed-signers path above and complete the independently approved
bootstrap. The operator must place the installer admission, its original
host confirmation, exact review, fresh quiescence and bundle in the fixed
packet directory. These are independent inputs and are never generated by
the root runner. The reviewed idle drop-in sets `Restart=no`. Verify that
setting in the effective idle unit during bootstrap. The parked unit's
restart policy remains in place until the reviewed idle bootstrap.

Set `operation_id` to the owner's unique 64-hex original operation ID.
In an authorized root transport session use the fixed command for each action:

```sh
foo_idle() {
  /usr/bin/python3 -I -S -B /var/lib/uif-stokowski/idle-upgrade/guarded_service_upgrade.py \
    --profile uif-idle --stage uif1313-idle-a22fbb2 \
    --action "$1" --operation-id "$operation_id"
}
foo_idle prepare-apply
```

The enrolled operator signs `apply-confirmation.json`. Its exact keys are
`schema` (`uif.foo-idle-apply-confirmation/1`), `action`
(`issue_linux_apply`), `operation_id`, the returned `preflight_sha256`,
and UTC integer `issued_at` and `expires_at` at most 300 seconds apart.

```sh
ssh-keygen -Y sign -f "$existing_operator_key" \
  -n uif-foo-stokowski-idle-apply apply-confirmation.json
```

Place the JSON and detached signature in the protected packet directory.
Run `foo_idle issue-apply` before the earliest installer, witness or signature
expiry. It revalidates the sealed bundle, review, parked selection, effective
unit and custody under the selector lock. It creates only `linux-apply.json`.
An identical eligible request reads back the same packet. A different or
expired request cannot replace it. Use the fixed `--action apply` command
above for selection, then verify its original completion.

For a separate start decision the trusted host supplies a freshly observed
`start-quiescence.json` in the same protected directory. It has the same
schema and fields as installer quiescence but describes the post-apply
stopped unit and current effects. Run `foo_idle prepare-start` for the exact
current digest. The enrolled operator then creates a new
`activation-confirmation.json` using the fields and signing command above.
For this action set `action` to `authorize_idle_marker_and_start` and
`preflight_sha256` to the `prepare-start` result. A marker-only signature
cannot authorize a start.

With the exact signed JSON and signature in the protected packet directory,
run `foo_idle start-idle` within the earlier of the signature and the
60-second start-witness windows. It commits a create-only start intent and
the expiring, selection-bound marker under the same lock, then releases the
lock so the fixed systemd ExecStart can take it exclusively. The idle
drop-in uses systemd's `!` credential override for that one entry point and
sets `NoNewPrivileges=yes`. It preserves the unit sandbox and the service
account. The prelude's capability bound contains exactly `CAP_SETGID`,
`CAP_SETUID` and `CAP_SETPCAP`. The systemd and kernel checks require that
exact bound and an empty ambient set. Bootstrap must qualify the effective
systemd unit, its cgroup v2
membership, and protected receipt writes under the existing sandbox.

ExecStart checks its parent, system-manager MainPID and invocation ID, and
kernel cgroup before it can consume anything. While holding the exclusive
lock, it revalidates the exact protected intent, original owner signature,
reviewed bundle and selection, and writes a create-only
`<operation_id>.start-consumed.json` under the existing protected receipts
directory. That receipt binds the one invocation and PID. It preserves the
intent and marker, downgrades to the shared runtime lock, drops the
capability bounding set, switches to the configured `user:user` account and
requires all five kernel capability sets to be empty with
`NoNewPrivileges` still enabled before exec. Invalid, expired or reused proof refuses
before exec.

A successful readback requires the live PID and the closed-admission idle
message from the exact consumed invocation. If the start is interrupted,
reconcile its original intent, consumption receipt, marker and unit state.
Consumption cannot be repeated even when no launch or success receipt can
be established.

### Mixed native routing candidate

The protected launcher can render the ordinary mixed composition with
`mixed_routing=True`. Its pinned configuration supplies a
`MixedRoutingRelease` with the existing discovery, native owner observer and
exact protected reservation ports. It uses the stock signed-in Codex launcher
for a Codex route explicitly selected by the pool. A pooled stage with no
eligible route remains unavailable. The owner can explicitly retain its
configured native lane for unenrolled stages.

OpenRouter, Groq, Workers AI and included OpenAI Responses can enter this
composition through existing protected ports with current role and spend
evidence. OpenCode is an execution client and its eligibility depends on
the exact upstream model. Antigravity needs a protected native reservation
port and an authenticated included-only binding. Catalogue presence alone
provides neither. Publication still uses the configured native lane or the
existing protected publisher composition.

This source candidate does not enroll any routes on Foo. The active unit
and selector continue to use the separately maintained trial release.
