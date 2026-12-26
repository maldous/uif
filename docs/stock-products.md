# Stock product qualification on Foo

26 December 2026 · UIF-1696

Qualification update: The five seeded OpenRouter Free deployments and the Cloudflare Workers AI models referenced in the 21 December record are historical observations only. Preserve their measurements, links and restrictions: the OpenRouter deployments shared one zero-budget key including BYOK; GPT‑OSS 20B and 120B shared the named UIF Workers Free allowance with a 10,000-neuron-per-UTC-day hard stop; and the gateway checked token status, expiry and model availability on demand. The 26 December gateway starts with an empty registry and qualifies eligible models on demand; that qualified selection is not proof of live outage failover, universal enrollment or a currently enabled route.

Before enabling a route, verify its current model eligibility and availability, approved account binding, token status and expiry, shared-quota state, project and data scope, tool capability, and zero-spend controls (no paid or local fallback). This documentation-only update makes no change to approved products or spending.

21 December 2026 · UIF-1348

[UIF-1408](https://github.com/maldous/uif/pull/406) and
[UIF-1409](https://github.com/maldous/uif/pull/409) reached develop and
settled unattended. The [shared worker route](local-inference.md) has five seeded OpenRouter Free deployments that share a single zero‑budget key including BYOK, and Cloudflare Workers AI GPT‑OSS 20B and 120B share the named UIF Workers Free allowance. The native account hard stop is 10,000 neurons per UTC day. The gateway checks token status, expiry and model availability on demand. New eligible OpenRouter endpoints receive a public tool check before selection. The Foo client also uses the official Sign in with ChatGPT DevKit: [UIF-1451](https://linear.app/maldous/issue/UIF-1451/install-and-prove-the-isolated-codex-subscription-route) proved all nine subscription models with two linked tool calls each and admitted them dynamically alongside OpenRouter and Workers AI in one unordered pool. This subscription shares ChatGPT and Codex plan capacity.

[UIF-1469](https://linear.app/maldous/issue/UIF-1469/correct-the-foo-operating-guides-two-account-assumption-and-direct-api) ([PR #456](https://github.com/maldous/uif/pull/456)) reached develop at `f301fb9b` and Linear Done unattended. One Foo worker session used direct GPT-5.2, direct GPT-5.4 Pro, subscription GPT-6.2 Sol and direct GPT-5.1. The [direct OpenAI Responses API](local-inference.md#which-stages-use-inference) uses the linked API grant, separate from subscription capacity, with no routine paid fallback or auto-reload. The owner accepts minimal incidental cutoff lag for the direct API only. Shared direct-account cooldown passed an isolated provider-error test, not a live exhaustion test. Neither account priority nor local fallback is configured.

UIF-1409 received 38 successful NVIDIA responses and two Liquid responses. The run demonstrates selection across models. [UIF-1460](https://linear.app/maldous/issue/UIF-1460/reject-false-positives-in-provider-retry-ownership-checks) ([PR #454](https://github.com/maldous/uif/pull/454)) corrected a failed host check in the same session and reached develop and Linear Done automatically on OpenRouter. After Workers AI daily exhaustion, [UIF-1437](https://linear.app/maldous/issue/UIF-1437/match-original-build-receipts-by-run-and-source-after-later) successfully used OpenRouter but needed assistance. Workers AI recovery after its reset remains unverified.

UIF-1410 required assistance after the model repeatedly requested a shell
outside the configured tool set. All 44 successful responses came from
one deployment. An isolated selection check reproduced the first-deployment
tie break in LiteLLM 1.114.2 with all five routes idle. Removing the
`least-busy` override let the stock selector pick all five. This check
made no inference requests and does not demonstrate recovery from a
model error.

The reviewed [shared native scheduler candidate](operations/shared-itervox-scheduler.md) preserves Itervox v0.3.3 as the product base; its exact local patch and scope contracts are separately versioned. It is not an installed multi-project release.

## Earlier comparison

20 December 2026 · UIF-1348 · Source baseline `de84a1decacf0d56761c7ce704e6d2eef18fee9e`

**First-pass candidate selected.** Itervox 0.3.3 uses the OpenCode backend
with an [isolated client](local-inference.md). Two unattended document edits
reached develop. Broader delivery remains under verification. The baseline below describes the earlier comparison.
The original evaluation used isolated downloads and CLI argument parsing.
That evaluation added no production configuration and dispatched no issue.
The later [source merge and branch protections](operating-procedure.md#publication-checks)
do not establish unattended delivery.

## Releases and evidence

| Product | Supported capability | Material limit |
| --- | --- | --- |
| [Itervox 0.3.3](https://github.com/vnovick/itervox/releases/tag/v0.3.3), 16 Nov | Linear intake, worktrees, review, backend fallback, status, pause and resume. One daemon per project. | Foo rejected sandbox arguments on start and resume. [Budget checks](https://github.com/vnovick/itervox/blob/v0.3.3/site/src/content/docs/configuration.mdx#L434-L454) follow usage updates. [Merge](https://github.com/vnovick/itervox/blob/v0.3.3/internal/server/merge_pr.go#L303-L404) lacks exact candidate-head enforcement. |
| [OpenAI Symphony 0.0.3](https://github.com/openai/symphony/releases/tag/v0.0.3), 15 Sep | Linear project and label filters, concurrency and Codex app-server. | [Evaluation prototype](https://github.com/openai/symphony/blob/v0.0.3/elixir/README.md). Operator blocks can be lost on restart. Tracker tools can exercise the token's full scope. |
| [OpenSymphony 4.2.3](https://github.com/kumanday/OpenSymphony/blob/v4.2.3/README.md), 15 Dec | Linear, multiple repositories, Codex app-server, ACP, doctor and release-pinned Cargo installation. | Codex runs with full host access and prompts disabled. Foo shares sensitive project and proof state. |
| [Kata Symphony 2.3.3](https://github.com/gannonh/kata-symphony/releases/tag/symphony-v2.3.3), 2 Aug | Linux release, one Linear project and assignee filter. | The [durable review stage](https://github.com/gannonh/kata-symphony/blob/symphony-v2.3.3/apps/symphony/src/config.rs#L2183) requires GitHub Projects. Ordinary Linear polling cannot qualify that stage. |
| [Agent Orchestrator 0.16.2](https://github.com/OrchestratorInc/agent-orchestrator/releases/tag/v0.16.2) | Standalone release. | [Current intake](https://docs.orchestrator.inc/) excludes required Linear integration. |
| [Codex CLI](https://learn.chatgpt.com/docs/automations?surface=codex) 0.177.4 and [Linear MCP](https://linear.app/docs/mcp) | Local interactive operation and tracker tools. | No verified independent unattended CLI scheduling. Desktop scheduling and cloud delegation have different execution boundaries. |

## Current local integration audit

This audit records repository evidence only. It does not assume that offline
checks or retained receipts prove a live configuration change.

| Integration | Classification | Pinned stock capability | Local difference and repository evidence | Removal condition |
| --- | --- | --- | --- | --- |
| Intake and checkout | Verified necessary local adaptation | Itervox 0.3.3 is the pinned candidate for Linear intake and worktrees; the pinned comparison records one daemon per project and the tested OpenCode launcher incompatibility with stock sandbox arguments ([Itervox v0.3.3](https://github.com/vnovick/itervox/releases/tag/v0.3.3); this file lines 35-39 and 56-64). | UIF relies on standing native Linear eligibility, fresh `develop`, isolated worktrees and path-limited sandboxing rather than per-ticket Git settings or unsandboxed host access (`docs/operating-procedure.md:7-25`; `docs/local-inference.md:130-158`). | Remove the local checkout wrapper only after a pinned stock release verifies the same current-remote pickup, scoped writable roots, metadata masking and stale/dirty start refusal for UIF without relaxing the existing sandbox controls. |
| Quota routing | Verified necessary local adaptation | Itervox 0.3.3 budget checks follow usage updates, not a pre-request shared-account hard stop ([budget checks](https://github.com/vnovick/itervox/blob/v0.3.3/site/src/content/docs/configuration.mdx#L434-L454); this file lines 35-39). LiteLLM 1.114.2 is the pinned router version for the local pool (`docs/local-inference.md:100-115`). | The local gateway keeps four account families in one unordered route, uses zero-budget or native free-account limits, checks token status, expiry and model availability on demand, disables paid and local fallback, and preserves unresolved writes without replay (`docs/local-inference.md:19-36`; `docs/local-inference.md:58-76`; `docs/local-inference.md:100-115`). | Remove the local quota gateway only after a pinned stock product provides pre-request enforcement for the same shared keys/account families, no paid or local fallback, equivalent exhaustion preservation and tool-capability admission evidence. |
| Protected publishing | Verified necessary local adaptation | Itervox 0.3.3 has review/status/merge support, but the pinned comparison records that its merge path lacks exact candidate-head enforcement ([merge source](https://github.com/vnovick/itervox/blob/v0.3.3/internal/server/merge_pr.go#L303-L404); this file lines 35-39). | UIF keeps publication outside the worker, credits existing branch protections, verifies rules/check source/thread resolution/base/head, binds merge to the expected head and separately verifies the merged destination before settlement (`docs/operating-procedure.md:33-50`; `docs/local-inference.md:312-365`). | Remove the local publisher only after a pinned stock release proves exact-head protected merge, trusted check-source verification, destination readback and Linear settlement behavior on UIF's protected branches without bypassing current controls. |

### Reproducible read-only checks

GitHub release metadata and downloaded SHA-256 agreed for
`itervox_linux_amd64.tar.gz` (`ab593843b1e95c71f9fdd8760055c8a300f9bc32b3977051a5267e928c4e7f01`)
and `symphony-v0.0.3-linux_x86_64` (`ea35a04a54a6d37c0cafe3f195da871e47614a8c05765b90dbb4cac32e1435ee`).
Both printed usage with an empty environment apart from an isolated home,
system path and a Symphony runtime CPU limit. Itervox reported commit
`507e19a30a17fbc6c0ec0dd24918bae424cda6ac`. These checks establish binary
identity and CLI availability only. Compare [argument construction](https://github.com/vnovick/itervox/blob/v0.3.3/internal/agent/codex.go#L246-L260)
and [permission settings](https://github.com/vnovick/itervox/blob/v0.3.3/internal/agent/permission.go)
with these parser checks. No model request is needed.

```text
codex exec --json --sandbox workspace-write --ask-for-approval never --help
codex exec resume --json --sandbox workspace-write --ask-for-approval never --help
```

Start rejects `--ask-for-approval`. Resume rejects `--sandbox`. Do not switch to
permission bypass. For future upgrades use the upstream release asset for the
host, verify its digest, check documented migrations and test the same CLI
pair in isolation. OpenSymphony uses a version-pinned locked Cargo release.
Do not auto-upgrade or run a setup wizard in a live checkout. Retain the prior
approved settings and binaries until restart, duplicate prevention, review,
funding and rollback have been independently verified.


### Operator note (21 Dec 2026 isolated Codex result)

Codex 0.177.4 completed a scratch edit and same-session resume with `gpt-6.3-astra` at medium effort through its own subscription. Permission flags before `exec` fixed parsing; the root approval flag alone still recorded on-request. Explicit `-c approval_policy=never` and `-c sandbox_mode=workspace-write` before `exec` recorded `never` and `workspace-write` for both turns. The stock Itervox 0.3.3 launcher remains incompatible; no live Codex pool admission or service sign-in follows.

The direct API binding here is assessment-only; the grant is distinct from Codex. Purchased credits can follow grant exhaustion and monthly spending limits can lag. See the [ChatGPT-API credits guide](https://developers.openai.com/api/docs/guides/chatgpt-api-credits) and the [spending-limits guide](https://developers.openai.com/api/docs/guides/spend-limits) for further detail.

## First-pass evidence

In a disconnected test, Itervox held the waiting issue during review and
picked it up from the first merge after the operator updated its base and
recorded settlement. Both workers pushed one document each. The operator
verified and merged both edits. No hosted model was used. The test did
not exercise Linear, live grants or unattended publication.

The observed Codex parser failures apply to the tested version pair.
Keep sandboxing intact. Test both start
and resume, including interruption after an external write. Confirm that
optional review cannot stall pickup or merge if a reviewer never replies or
a model is offline. Verify changed-head rejection, trusted checks, thread
resolution and publication permissions before any live use.

If supported settings leave a specific gap, document it and test the smallest
integration that closes it. Include failure cases for unavailable or exhausted
capacity, accidental paid fallback, stale source and uncertain publication.
A usage report after a request cannot enforce zero additional cost. No
integration is qualified by this assessment alone.

## Route disposition

The table records the original comparison. See the live pool below for
current eligibility. Account observations are
point-in-time evidence. The original coordinator and its eight children recorded
`gpt-6.3-astra` at medium reasoning. The observed account does not grant
access to any other project or provider.

| Route | Evidence and missing condition |
| --- | --- |
| Included Codex | Point-in-time allowance evidence is retained privately. [Credits can be used after included limits](https://help.openai.com/en/articles/12642688-chatgpt-rate-card-for-plus-pro-and-business). Automatic reload setting and durable prevention of paid use remain unverified. |
| Complimentary OpenAI API | No verified isolated grant, eligible model allocation or hard stop before purchased usage. |
| OpenRouter Free | Five seeded OpenRouter Free deployments share a single zero‑budget key including BYOK. NVIDIA Nemotron 3.5 Lightning and Liquid LFM 3.1 1.7B returned tool calls with zero cost under this shared key. |
| Groq and Gemini | Access remains unqualified. Preserve any denials. |
| xAI Grok | No verified included entitlement or hard spending boundary. |
| Cerebras | Three catalog entries had positive prices. No separate verified grant. |
| Cloudflare Workers AI | Cloudflare Workers AI GPT‑OSS 20B and 120B share the named UIF Workers Free allowance. Native account hard stop is 10,000 neurons per UTC day. The gateway checks token status, expiry and model availability on demand. No paid or local fallback. |
| OpenCode | Client availability and a free model label cannot establish upstream account funding. |
| [Antigravity](https://antigravity.google/docs/cli/credits/) | Native credit opt-out documented. Effective account, opt-out and permitted data scope unverified. |
| Local inference | [Qwen3 4B in a private network namespace](local-inference.md) edited a scratch file and reviewed supplied text. Excluded from this rollout, including manual fallback. |

Require actual account, model, shared limit, included-only boundary, data
scope and agent permissions before activation. A rate-limit error after a
request cannot enforce a proactive spending boundary. Recovery of one endpoint does
not establish recovery of the shared account.

## Live delivery evidence

The publisher verified [PR #371](https://github.com/maldous/uif/pull/371)
at `241f87aa` before Linear settlement. The next native claim used that exact
base. [PR #372](https://github.com/maldous/uif/pull/372) reached `c9bbf52c`
and linked Done without manual publication. Both issues supplied exact copy.
The earlier failed handoff needed reconciliation before the fresh pair.

The authorized ceiling is 64 concurrent issues. Only the UIF project is live.
Keep local inference disabled in all modes. A single client
can use multiple requests. Keep issue count, inference capacity and verified
throughput separate. Check the [project boundaries](project-integration.md)
and [publication conditions](operating-procedure.md#publication-checks).
Verify exact source and destination after any interruption.

### Hosted pool on 20 December 2026

OpenCode uses the [shared tool route](local-inference.md). LiteLLM 1.114.2
then selected the least busy eligible deployment for each request. NVIDIA
Nemotron 3.5 Lightning Free and Liquid LFM 3.1 1.7B Free each served requests
after throttling. Intellect 4 Free via Prime Intellect returned a read call
and a streamed edit call at zero cost. Recursive Flint v1.1 Free also
returned both tool calls at zero cost with native reasoning and without
a forced `tool_choice`. Both deployments appeared in the live registry.

### Accepted work on 21 December 2026

LiteLLM 1.114.2 now uses its default `simple-shuffle` strategy across
eligible deployments. The pooled session for
[PR #434](https://github.com/maldous/uif/pull/434) used all five.
Its 35 successful requests cost zero. Recursive Flint served 14,
NVIDIA Nemotron 11 and Liquid LFM 8. Intellect 4 via Prime Intellect
and GLM 5.3 via Decart each served one.

Five seeded OpenRouter Free deployments share a single zero‑budget key including BYOK. Each deployment permits only its named free upstream. A catalog listing does not add a model to the group. Cloudflare Workers AI GPT‑OSS 20B and 120B share the named UIF Workers Free allowance. The native account hard stop is 10,000 neurons per UTC day. The gateway checks token status, expiry and model availability on demand. New eligible OpenRouter endpoints receive a public tool check before selection. No paid or local fallback. Check effective routes, tool support, project scope, funding and shared quota before use. During account exhaustion preserve original attempts and continue authorized deterministic work. Independent hosted failover remains unverified. A recovered route may serve fresh requests without replay. Preserve unresolved writes.
