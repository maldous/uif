# Provider pool selection (UIF-1313)

The source-only selector does not run another scheduler or claim ledger. It is
an advisory step for the authenticated owner adapter: use the current accepted
scope to choose one explicit route, and ask the existing authority for a real
reservation before any provider, worktree, Git or Linear effect.

## Keep the model roster current

Use Stokowski's existing provider discovery, pool and runtime hooks. Catalogue
refresh discovers candidate combinations of provider, account, client protocol
and model. Record the stage capabilities each combination has demonstrated,
such as structured reports, tool calls, streaming and cancellation. A model can
appear in several combinations with different capabilities and limits. Probe
the full set of configured combinations over time, deduplicating metadata and
quota reads shared by the same account. Prioritize stale observations and use
provider reset times or `Retry-After` with bounded backoff. Keep healthy routes
available while another cools down. [Legacy ANQR availability and fallback evidence](stokowski-provider-readiness.md#reusable-offline-protocol-fixtures-from-anqr)

### OpenCode discovery and quota

OpenCode is one runner with multiple backend providers. Refresh the models
visible to the current client and the relevant upstream catalogs. Add all
discovered free candidates with their exact upstream provider, account,
model and role. Each route becomes selectable when the existing pool has
current zero-incremental-cost evidence and the route can perform that stage.
Use the same exact route for any auxiliary model calls. [OpenCode model discovery and selection](https://opencode.ai/docs/models/) · [OpenCode upstream providers](https://opencode.ai/docs/providers/)

With OpenCode v2.3.2, `opencode api get /api/model` returned the provider ID,
selectable alias, wire model ID, status, costs, capabilities and limits. The
current result matched the CLI list. Two snapshots changed from twelve
built-in free models to ten, with four removed and two added. The new
`seaglass-alpha-free` and `tidepool-alpha-free` records entered candidate
diagnostics with their sender, quota and entitlement still unverified.
[OpenCode API](https://opencode.ai/docs/api)

An exhaustion response cools down the model, account or provider quota
window confirmed by the upstream. Where aliases share a quota, apply the
hold to that shared window. Continue evaluating other backends and reopen
the affected route after verified reset. Keep an unknown outcome bound to
its original session. A definitive failure before any effect leaves other
routes eligible for fresh work through the existing selector.

### Native OpenCode execution

The launcher can attach an enrolled model runner before entering the existing
native service loop. The runner keeps the configured native path for an
explicit owner decision outside the alternate roster. Missing observations
or unresolved originals leave enrolled work pending reconciliation.

Use the service's existing systemd credential mechanism for an approved
OpenRouter key. Keep the same key, the nonsecret fingerprint, the selected
OpenCode binary and configuration, and the current workspace bound to the
same author operation. Read the actual service mount after activation. A key
available in a terminal or user service manager does not establish that binding.

An enrolled OpenRouter port can select workspace-write for one exact native
investigation stage. Match the issue, scope, run, attempt and workspace, then
verify the existing source authority before starting the child. This selection
leaves the default workflow and stock runner permissions intact.

An OpenCode tool step can precede the terminal response. Preserve its original
invocation after a partial result. On the free route, retain the correlated
terminal and zero step costs. For a Git result, also verify that the sealed
candidate matches the recorded writer's workspace changes. Core's checkpoint
identifies the commit to review and the review invocation. The protected Git
publisher uses the existing repository credentials and required checks. Its
runner reads the publisher's current custody record for the exact workspace
and verifies the bound Git configuration before running the existing command.

### Recurring catalogue qualification

The OpenRouter reader fits the existing provider discovery lifecycle. It
refreshes the all-modality catalogue and reads exact endpoint metadata on
addition, change or expiry. It retains known entries through a malformed or
partial response and observes the affected reader's `Retry-After` window.
Alias retargeting and changes to the serving model, price or capabilities
produce new qualification candidates. Unchanged rows retain their last
compatible qualification time. [Models API](https://openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties)

Keep catalogue and role qualification distinct from the live quota read. An
exact receipt for the current fingerprint clears its pending qualification.
Native allocation still uses the existing enrolled sender and associated
role, account, availability and reservation. The draft reader observes and
plans requalification. The running Foo launcher has yet to mount hosted
author and review senders. [Latest Foo evidence](stokowski-provider-readiness.md#evidence-update-for-4-december-2026-aedt)

**Steady-state intent (confirmed 3 December 2026).** Distribute independent
new work concurrently across Codex and other verified suitable no-cost or
included routes while they are available. Match each task and role to an
eligible sender with current project permission, zero-incremental-cost
evidence, available quota and reservation. Apply quota and cooldown to the
candidates sharing the affected provider account and quota window. Keep
healthy backends reachable through OpenCode eligible for new work. The
installed workflow currently selects Codex in all four agent stages.

Start the authorized normal lifecycle before checking whether any route can
send. When quota or availability changes for an installed sender, fresh
verified evidence should reopen admission in the running service. Keep
metadata for a provider without a sender in the roster and commission the
sender through its existing owner path.

At dispatch, filter by the action's capabilities, current project permissions,
fresh availability and headroom before selecting a route. Credential lifetime
and model headroom are independent. If the roster has no eligible route, wait
for the next scheduled refresh and continue work that needs no inference. Each
refresh can make a recovered route eligible again. Qualification uses the
existing adapter and reservation path. Reconcile an uncertain send under its
original route before another model can handle the work.

## Inputs and decisions

- Build a `PoolRequest` from the *verified* current Linear workspace, project,
  issue UUID and repository; hash the exact source and the owner-approved
  ordinary software scope; bind the original operation and author/review role.
  A description or an agent-supplied classification is not an approval.
- Give only the routes explicitly permitted for **this** request in policy
  order. The registry rows name the exact provider, client build, model,
  non-secret account fingerprint, credential epoch, project route and role.
  The trusted adapter must provide its canonical full route fingerprint
  (`adapter_route_sha256`), including exact upstream or gateway and policy
  details absent from the generic display fields. A changed fingerprint
  cannot reuse old readiness evidence; the selector verifies the binding shape,
  and the owner adapter and receiver verify its provenance.

| Route family | Readiness inputs | Native sender in current source |
| --- | --- | --- |
| Included Codex | Same account, client session, window, and included allowance | Requires a mounted fenced sender and quota reader |
| Cloudflare Workers AI | Account-wide usage bound, exact Free route, and current reservations | Existing native authority receiver for a configured route |
| Zen / OpenCode | Current built-in free catalog, applicable Zen quota window, and stage capability | Isolated successful synthetic invocation |
| Groq / OpenCode | Exact upstream client, tool, and quota proof | Requires a mounted fenced sender and quota reader |
| OpenRouter / OpenCode | Exact non-auto `vendor/model:free`, upstream, price, and fallback proof | Requires a mounted fenced sender and quota reader |
| Included OpenAI Responses | Per-request opt-in, typed included grant, and no-overage proof | Requires a mounted fenced sender and quota reader |
| Antigravity and other families | Provider-specific account, client, capability, and funding qualification | Requires a qualified adapter |

## Verified route observations on 3 December 2026

Included Codex is the only route proven for production Stokowski author,
independent review and protected publication. Its proof does not establish
alternate-route production admission.

Stock OpenCode 2.3.2 invoked
`opencode/deepseek-v4.1-flash-free` in an isolated synthetic author session
with a reported zero cost. A separate review invocation then received
`provider.free-limit` HTTP 429 with a reset interval of about 22 hours and
37 minutes. The dated dynamic discovery then exposed ten built-in free aliases
under `opencode/`, four marked as image-input capable. In loopback-only
isolation, the v2.3.2
`@opencode/ai/providers/openai-compatible` sender used
`mimo-v2.6-flash-free` with `reasoning_content`, sent PNG as
`[text,image_url]`, and carried WAV and MP4 as text only. This agrees with
OpenCode's attachment documentation. The loopback fixture recorded client
serialization without contacting the upstream provider.
Preserve the original Zen call and cooldown evidence. The catalog supplies
candidates for selection; review and production delivery with Zen remain
unverified. [OpenCode attachments](https://opencode.ai/docs/attachments/)

Stock OpenCode also exercised three local models using an isolated loopback
`llamacpp` backend. These observations qualify individual protocol behavior
and synthetic tasks. Native selection and start for OpenCode still need wiring.

| Local model | Verified observation | Role limitation |
| --- | --- | --- |
| Granite4 350m | OpenCode completed a synthetic turn on exact `llamacpp/granite4:350m` with one matching session and message and zero reported cost. Separate native fixtures used real SHA-bound approve and reject decisions to exercise synthetic publication, completion, claim release and refill. | Granite matched only one of three scanner cases and approved both regressions. Keep it out of scanner verdicts. |
| SmolVLM2 | The bounded `llamacpp` loopback completed two of two synthetic vision judgments. [UIF-1359 retained receipt](https://linear.app/maldous/issue/UIF-1359#comment-081207b9-8d07-4dfd-a11a-bf336459641b) | Scoped to synthetic local vision. Native authoring, review and delivery remain unverified. |
| Qwen2.5 Coder 0.5B | `llamacpp/qwen2.5-coder:0.5b` returned the exact marker in the transport check. The separate review probe failed to read the required input. | Source review remains unqualified. |
| Qwen3 8B | After verifying the full model digest, OpenCode read the exact positive fixture and returned approval in 46.56 seconds. The negative case timed out. Neither two-step case returned a verdict. | Source review remains unqualified. |

Retained local-probe receipt SHA-256 digests are
`da83e077d57eb3520f5261eaf1563097ae75acf30093c09ccc41e4707cc4cddc`
and `020c7aa80e1bef0c5673d7223cc3339b4934f00be9f691f032ceef6d475d58f3`.
Protected GitHub publication without Codex and alternate production admission
remain unverified.

In an isolated mock, the stock OpenCode OpenRouter client sent an auxiliary
paid-model slug. A dedicated `vendor/model:free` alias pinned primary and
auxiliary calls to the free model. Five attempts were observed on mock 429
and 503 responses. The retry ceiling remains unverified. A per-session
interrupt was acknowledged and no further call appeared in the six-second
observation. Foo's original OpenRouter account preview returned HTTP 401.
The current route still needs verified account, quota and sender evidence.
Preserve the original UIF-1314 and UIF-1327 no-write settlements.
[Original Foo account preview](https://windmill.aldous.info/run/01a21440-4389-c8e8-9005-25b1c32aacb5?workspace=foo)

Workers AI has no current account billing read under the available scope and
no current binding. Published free allocation is insufficient. OpenAI's active
credit grant has no mechanically enforced no-overage limit, so the Responses
route is ineligible under the zero-incremental-cost policy. Do not top up,
add credentials or select either route from these observations. [UIF-1359 route record](https://linear.app/maldous/issue/UIF-1359#comment-5aafa240-e16d-4a4c-a52e-9649f1345e16)

Read the installed authority and current sender bindings to assess live
availability. For new work, admit all independently eligible configured routes
concurrently; do not prioritize healthy Codex merely to reserve OpenRouter,
Groq, or another verified suitable no-cost/included route. Availability and
reservation are provider-specific; do not carry the Cloudflare account-wide
spend ceiling over to signed-in Codex or Groq. Keep the existing explicit
OpenRouter free-key cap and exact free model. An OpenAI Platform Responses API
key is not a ChatGPT subscription; it continues to use its separate grant
path. Do not add a purchase, a pay-as-you-go fallback, or new credentials.
Keep original operations pinned to their original route.
- Normalize only already authenticated evidence from the applicable
  provider-specific adapter into `RouteAvailability`. Merely resolving an
  executable, key reference, model name or plan label does not establish
  availability. The independently admitted adapter must check the real
  included quota/rate windows, request upper bound, pending liabilities, reset
  and exclusions; its evidence must bind the entire request and exact route.
  A receipt-shaped hash or a true boolean is not authentication.
- An explicit stop or unknown stop state prevents all selection. A missing,
  ambiguous, stale, throttled or out-of-scope route is held independently;
  other explicitly admitted routes for independent work remain eligible.
  A held original effect blocks any replacement of that operation. A
  continuation or retry can only retain its original full route binding.
  An independent reviewer needs a different verified account fingerprint.
- `can_reserve` is advisory headroom for this bounded request, never a lease,
  reusable credit, a sum of route capacities, or permission to dispatch.
  Multiple admitted models on the same account cannot each get a copy of its
  included capacity. The authority must account for the real shared account.

### Included OpenAI Responses (not Codex)

The owner must explicitly list a registered `openai-responses` / `responses`
route and set `IncludedResponsesRequest.opt_in` to true for the exact payload
hash, deadline and maximum request cost in microdollars. Neither a default
model nor a Codex subscription qualifies this separate route.
The trusted adapter must provide a matching receipt, the
`responses_request_binding(request, route)` for this exact call/scope/route,
and an `IncludedResponsesGrant` with the companion policy's actual
`ApiRoute` and `ApiCreditEvidence` plus the upper bound for unsettled usage.
The provider route is specifically `responses.create`. Its fingerprint is
`digest(asdict(ApiRoute))`; the account fingerprint is
`digest({"organization": ApiRoute.organization})`, so two projects in one
organization cannot count as different reviewer accounts. The adapter binds
the exact project separately in the route fingerprint.
The selector delegates credit lifetime, projected balance and intent
thresholds to the separate adapter. An absent adapter, stale or mismatched
proof, an alert-only budget, paid/prepaid funding or unproved hard
no-overage never qualifies. The owner must still authenticate the proof and
reserve this exact bounded call at the real atomic authority before egress.

## Owner integration boundary (not installed)

At the existing `AsyncNativeQuotaBoundary.dispatch_stage` adapter seam,
`pool_admit(profile, operation_id)` remains the only place that can return a
real `PoolPermit` (or a verified `PoolRefusal` without a reservation/child).
`PoolSelection` cannot substitute for either. Deterministic gates do not use
provider selection. Do not turn one provider's readiness into the legacy
singleton Registry's provider observation: it cannot express independently
held routes, exact account bindings or multiple windows.

### Typed shared-authority wiring proposal

At the ordinary Stokowski dispatch admission boundary, derive `PoolRequest`
from the authenticated current `Lease`, its `ClaimFence.scope` and
`SourcePin`, the admitted task scope, and the original call. Compare the
canonical repository ID from `Scope` in the authority; the selector's
repository name is only a routing label. A selected route is not a claim.

Bind the selected route/configuration fingerprint, exact account and
credential epoch, bounded provider-specific quota quote, source, operation
role and request body hash to `Operation(fence=lease.fence,
original_id=request.operation_id, payload_sha256=canonical_intent_sha256)`.
An owner's composed backend must compare the live claim and admission and
reserve that account's worst case **in the same transaction** that registers
the original intent. Keep the existing `PendingEffect` / `TerminalEffect`
binding: an original terminal result is read back, not sent again; a
genuine new pending result also needs its matching reservation receipt.

The proposed `RegistrySharedStore.begin` registers a pending original
effect, but is not an atomic provider-budget reservation. Calling it and
reserving a separate local ledger afterwards does not satisfy this requirement.
The future owner-supplied backend must couple the two. Its receiver may use the
existing `consume_once(identity, pending, accept=..., observe_receipt=...)`
fence only when it verifies the exact reservation, route, provider and request
at bounded synchronous sink acceptance under the authority lock. An
independently queued send does not inherit that fence. Observe the original
receipt separately. If receipt, quota, policy or route
identity is stale, refuse and retain the original operation for reconciliation.
Never dispatch a replacement route for a pending original.

Do not call the shared store's `begin` or receiver from inside the same
legacy `Registry.perform_effect(_async)` per-issue fence: that boundary is
non-reentrant. The owner must compose one authority-facing effect path,
not stack two intent journals behind `pool_admit`. Existing launchers stay
unchanged in this patch. Authenticated remote authority/receiver, provider
senders, atomic account reservation, hosting and installation are still
unqualified.

The deterministic tests include independently admitted tasks on two routes
while one is throttled, fresh capacity readback, source/scope changes and
binding drift, no paid/implicit fallback, and both legacy dispatch boundaries
rejecting an advisory decision where a real reservation is required. These
are detached controls. The exact native launch fixture also verifies that the
same running discovery lifecycle closes admission without quota evidence and
reopens it after the configured authority restores authenticated quota. It
observes one provider fixture send and one verified Linear fixture report.
Use the pinned native stage for this check. [Detached native launch tests](../../tests/delivery/test_detached_normal_launch_worker.py)
