# Ask UIF and provider capacity

## Using the workbench

Sign in to the private workbench and open **Ask UIF** from the navigation, the desktop header or the phone dock. Select an example or type a question. Enter sends and Shift+Enter adds a line. **Show me** takes you to a known workbench control. **Back to answer** returns to the conversation. Escape closes the dialog or ends a guide. The wallboard omits the assistant shortcut.

The answer identifies the provider and model, or says **Local guide**. The local guide works during provider exhaustion, throttling and provider outages. It still needs a working private session and a successful enrolled-project lookup. Observations such as scan age, provider reports, health findings and seven-day errors are attached locally when available. Follow the links to check the underlying evidence. An incomplete observation can accompany an otherwise valid answer. Guidance cannot submit forms, perform repairs or change delivery state.

The public site and workbench replay explain that sign-in is required. Neither submits questions. The private browser request uses the existing session, approved origin and CSRF protection. A machine with the full evidence scope gets local guidance only. Remote MCP does not expose the assistant.

## What the provider sees

The browser submits the question to UIF. UIF maps it to up to three product topics and an intent. It sends a question reconstructed from the public vocabulary, the relevant help entries and a bounded summary of eligible product turns. The original free text, local evidence, project identity and account details stay outside the model messages. This limits how precisely a public provider can address an individual incident. An unrecognised topic uses no inference. Use the evidence views for exact private details.

The model can return text and references to the supplied help entries. UIF checks the reference identities. Operators should still verify the interpretation. The interface renders plain text and uses its own destination list. Model text cannot supply navigation URLs, tool calls or permissions.

## Routing and continuity

An eligible question can refresh the account and endpoint inventory. The preferred route is reused only while its project, account, provider and model still match and the current admission checks pass. A confirmed decline can fall through to another eligible route. A possible submission without a reliable acknowledgement stops the turn. Do not repeat an uncertain request. A model change is identified in the reply.

Within one coordinator process, inference chat permits one concurrent question with discovery at most once per five seconds. Machine guidance bypasses this chat store. It limits chat to 12 completion attempts per hour and 24 per session. Each of at most 128 conversations expires after 30 idle minutes and retains up to four grounded turns. Browser sessions with the same role have independent conversation identities. The page shows up to 20 exchanges in memory. New conversation discards the browser reference. The server's bounded history expires independently. Restart clears in-memory budgets, route holds and session state and initiates no replay. Reconcile uncertain use separately before enabling a successor.

## Owner configuration

The default is local guidance. An authorised runtime owner may stage an owner-only, single-link `operations-chat.json` beside the existing private Operations configuration. Use the exact installed release and a short timezone-aware expiry. This intentionally expired example contains no credential.

```json
{
  "release": "0000000000000000000000000000000000000000",
  "expires": "2000-01-01T00:00:00Z",
  "openrouter_free": true,
  "codex_metadata": false,
  "reserve_requests": 1
}
```

The coordinator reads the grant at listener startup. Changing or withdrawing it blocks subsequent provider requests. Expiry, stop, stale polling, active delivery and changed public disclosure or model deferral settings also prevent new submissions. The browser session is rechecked during real discovery and before returning the answer. A request already sent cannot be withdrawn. To roll back, withdraw the grant, preserve the original observation and reconcile any uncertain result. Use the existing owner-managed release rollback for a code rollback. No new listener or background poller is needed.

OpenRouter Free uses the existing delivery credential facility, public-work permission, deferred models, shared account lock and zero-spend check. The owner chooses how many free requests to retain for delivery, with a minimum of one. Discovery checks at most four qualifying models and offers at most two exact routes. It validates account quota, endpoint identity, status, context, supported parameters and zero prices again before completion. A paid or bring-your-own-key result disables this adapter for the process lifetime. Stop further use and reconcile the report with the account owner. The lock is acquired without waiting by chat. Delivery arriving during an outbound call may still wait for it. Transport timeouts do not guarantee a hard deadline for DNS resolution or slow headers.

### Included Codex capacity

Set `codex_metadata` to true for account and model discovery. Without `codex_models`, this never starts a model turn. For a separately authorised included-capacity grant, add an ordered array of one to four approved names, for example `"codex_models": ["gpt-6-luna"]`. Set `openrouter_free` to false for an included-only grant. Enabling both allows either eligible adapter before submission. The runtime owner must verify the local ChatGPT login and supported host version under the actual service identity. Keep the grant absent during standby.

The local host must report ordinary included usage allowed, a supported plan, no spend block, no credits, an explicitly zero balance and unexpired quota windows with remaining capacity. Conflicting bucket evidence fails admission. Candidates must be visible text models offering low reasoning effort. Immediately before sending, UIF verifies the same account, model and grant, a live browser, current polling, idle delivery, and an ephemeral thread with no inherited instructions, dynamic tools, environments, network access or provider fallback. Hosts without the experimental isolation acknowledgement fail closed. Metadata observations expire in one minute.

The host does not offer an enforceable per-turn token limit or a reservation against concurrent use by other clients. UIF limits the public context, validates structured text up to 1,800 characters and uses its request budget. This consumes shared subscription capacity. A usage report without a matching thread and native amount leaves dollar cost unknown. A positive reported amount holds the route for investigation. Never infer a charge from token counts. Do not enable a metered fallback. After a reroute or interrupted submission, preserve the original identity and check with the provider owner before any further action.

## Qualification

Use the disposable fixture in `tools/operations/qualify.py` and the private browser harness. The configured inference suite uses simulated HTTPS with an outbound network guard. Exercise unavailable and exhausted accounts, browser expiry, changed grants, interruption and the no-replay rule. Check **Providers** without asking a question and verify no provider call. During any later authorised acceptance, compare a single public-help response and citation with the independently observed provider, account allowance and delivery status. Keep all live evidence private. A mock response cannot establish account access or a successful real completion.

## Capacity observations

`provider_capacity(observations)` projects bounded, allowlisted fields from independently collected, scoped observations. Codex/ChatGPT, OpenAI API, OpenRouter, Grok/xAI, Itervox and UIF OpenAPI each have a distinct row by default. An approved additional provider appears when its own observation is supplied. Separate observations can identify accounts with an owner-assigned `account_label` of up to 32 lowercase letters, digits, underscores or hyphens. Use opaque aliases for this field. Provider account identifiers and credential details stay in their existing custody.

Configured, authenticated, reachable, supported, eligible and available facts are independently optional. Status also supports throttled, exhausted, disabled, unauthenticated, unreachable, unsupported, ineligible and unknown observations. Live state and availability claims require a timezone-aware observation timestamp. An untimed configured declaration can still report its configuration and declared support. Last verification is a separate observation and cannot stand in for the time of a live claim. Model and capability fields, reasoning settings, context, latency, error rate, token usage, request and token quota windows, reset times and observed cost are included when provided. Missing fields remain null. The projection makes no provider requests and derives no facts from catalogs, reset predictions or public status pages.
