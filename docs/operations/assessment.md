# UIF operations tooling assessment

This source-only assessment covers the existing nonprivileged coordinator and
its operator and guest surfaces. The comparison uses the reviewed develop
source `8f28e54ad7fa127f4b55915eb2423706d7a9dd20` and the portfolio's
29 December 2026 qualification evidence. Upstream documentation describes
products, not installed capabilities or current account entitlements.

## Recommendation

Keep one nonprivileged service with native Linear intake, the durable journal,
protected publication and independent destination verification. Keep the
existing zipapp for the standard-library core. If native dependencies become
necessary, build and verify an offline, platform-specific dependency bundle
alongside it with pinned hashes and a tested interpreter and architecture.
Native extension modules cannot generally be imported directly from a zipapp.
Keep the guest a static build with a bounded, read-only, sanitized data
export. No new service, hosted ingestion, paid plan or deployment is required.
The owner can reconsider a dependency when a measured gap justifies its
maintenance and resource costs.

## Candidate comparison

All open-source choices below consume local build, execution and maintenance
resources even when no licence fee applies. Check the actual release licence
and transitive notices before redistribution. Maintenance observations refer
to upstream project documentation and repositories, not a support guarantee.
No candidate was installed or exercised for this assessment.

| Candidate | Licence and maintenance | Fit, privacy and incremental cost |
| --- | --- | --- |
| [Impeccable](https://github.com/pbakaus/impeccable) | Apache-2.0; upstream design skills and CLI. | Use the existing reviewed design guidance on demand. Agent execution can transmit project context to its configured provider. Review the skill and its dependencies before an upgrade. No separate hosted account is needed for the skills. |
| [Apache ECharts](https://github.com/apache/echarts) | Apache-2.0; maintained chart library. | Useful when interaction exceeds the existing static chart. Import only needed components and renderer, enable ARIA explicitly and retain a data table. Local browser rendering needs no hosted backend. Measure bundle size and keyboard behavior. |
| [TanStack Table](https://github.com/TanStack/table) and [Virtual](https://github.com/TanStack/virtual) | MIT; maintained headless libraries. | Add Table for sorting/filtering and Virtual only for measured long-list rendering costs. They supply behavior, so semantics, focus and accessible navigation remain our responsibility. Local data and static deployment suffice. |
| [CodeMirror](https://github.com/codemirror/dev) | MIT; modular editor with independently maintained packages. | Consider for a real editing need. A read-only guest needs no editor, language services or write permission. Extensions add bundle weight and update obligations. Keep document contents local. |
| [OpenTelemetry](https://github.com/open-telemetry/opentelemetry-python) | Apache-2.0; language SDK and collector have distinct release cycles. | Add only for a demonstrated missing signal. Instrument locally with bounded labels and sampling. Exporters, collectors and retention create resource, privacy and operational costs. [Collector guidance](https://opentelemetry.io/docs/collector/deploy/other/agent-to-gateway/) covers batching and memory limits. |
| [Grafana](https://github.com/grafana/grafana) | AGPL 3.0-only for core, with [licensing exceptions](https://github.com/grafana/grafana/blob/main/LICENSING.md). | Requires a data source, service, access control and upgrades. Review network-use obligations and plugin terms. Cloud tiers have separate limits and charges. Defer while local receipts and static views suffice. |
| [Homepage](https://github.com/gethomepage/homepage) | GPL 3.0; self-hosted dashboard. | Integrations and container discovery can expose credentials or infrastructure details. A server and API credentials add operational scope. Do not grant container socket access or use it as the guest data plane. |
| [MCP Inspector](https://github.com/modelcontextprotocol/inspector) | Upstream notes MIT and Apache-2.0 transition, with separate documentation terms. | Useful for bounded local protocol diagnostics. Pin a reviewed release and use a disposable local test server; interactive proxy access and credentials require protection. No persistent inspector or live transport is needed. |
| [Playwright](https://github.com/microsoft/playwright) and [axe-core](https://github.com/dequelabs/axe-core) | Apache-2.0 and MPL 2.0 respectively; maintained test tools. | Reuse existing browser tests. Add automated accessibility checks to affected pages and manual keyboard/screen-reader checks. Browser downloads and CI time are the main incremental costs. Keep screenshots and traces free of private data. Automated checks are incomplete. |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | MIT; upstream SDK evolves with protocol revisions. | Use only if an existing authorized integration needs a server or client. Pin compatible versions and test transport, initialization and permission boundaries locally. Avoid new listeners or a second intake. |
| [FastAPI](https://github.com/fastapi/fastapi) and [Uvicorn](https://github.com/Kludex/uvicorn) | MIT; independently maintained framework and ASGI server. | Appropriate only for a justified HTTP boundary. Native dependencies and platform wheels complicate zipapp packaging. Run an authenticated, bounded service with explicit bind and lifecycle if separately authorized. Static guest output needs neither. |
| [React](https://github.com/react/react) and [Vite](https://github.com/vitejs/vite) | MIT; active frontend library and build tool. | Reuse an existing compatible frontend stack where present. Vite can build static assets for the guest; pin Node and dependencies, test base paths and browser compatibility. Build-time dependencies increase CI and supply-chain work. Never embed credentials in client assets. |

## Providers and delivery

| Surface | Constraints and decision |
| --- | --- |
| [GitHub Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) | GitHub-hosted usage depends on repository visibility, plan, runner and storage. Private work and larger runners can incur charges. Existing approved standard checks remain authoritative. Do not infer a free allowance from a public repository or enable paid runners. |
| [GitHub deployments](https://docs.github.com/en/rest/deployments/deployments) | A deployment requests a ref and emits an event. Status requires a separate destination readback. Keep existing publisher authority and bind the actual commit and environment. API access is not proof of deployment or acceptance. |
| [Linear rate limits](https://linear.app/developers/rate-limiting) | Native GraphQL requests have request and complexity limits. Respect response headers and retry windows, bound concurrent reads and preserve mutation identity after ambiguous responses. No second intake or paid fallback. |
| [Cloudflare observability pricing](https://developers.cloudflare.com/observability/pricing/) | Free ingestion is bounded and retention short. Paid ingestion and storage can incur usage charges. A free zone does not prove Workers entitlement. Preserve existing aggregate views and avoid new log exports or enabled Workers. |
| [Netlify credits](https://docs.netlify.com/manage/billing/billing-for-credit-based-plans/how-credits-work/) | Team credits cover deploys and other usage, including traffic. Preview deploys can still consume resources. Exhaustion may pause projects. Keep the existing static deployment path and independently verify source mapping. No synthetic traffic or new deploy is implied. |
| [Sentry pricing](https://sentry.io/pricing/) and [retention](https://docs.sentry.io/security-legal-pii/security/data-retention-periods/) | Developer has bounded shared event capacity and retention. Errors can contain personal data, source context and request content. Keep existing optional transport off unless approved, scrub payloads and check actual quota before use. Avoid alert-driven issue creation and paid upgrades. |

## Published capacity and cost limits

The following published figures are planning ceilings, not account balances.
Recheck provider documentation and effective account limits before a separately
authorized operation. No paid upgrade, credit purchase or overage is authorized.

| Provider | Published limits and consequences |
| --- | --- |
| [GitHub Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions) | Standard hosted runners are free for public repositories. Private eligible compute includes $12/month on Free, $18 on Pro/Team and $300 on Enterprise Cloud, shared across eligible products. At $0.006/min Linux 2-core, $12 corresponds to about 2,000 minutes if used exclusively there. Windows 2-core is $0.010/min and standard macOS $0.062/min. Free includes 500 MB shared artifact/package storage and 10 GB cache per repository. Larger runners can cost money even on public repositories. Storage accrues separately and budgets must actually stop usage. |
| [OpenRouter Free](https://openrouter.ai/docs/api_reference/limits) | Free variants have 20 requests/minute and 50/day at the lower tier, or 1,000/day after the qualifying purchase threshold. The documented threshold is nominally $10 of all-time credits, with the current allowance granted from 9 credits for rounding. Limits can have exemptions, and the key endpoint reports daily remaining without the minute window. Do not purchase credits to raise the ceiling. Free prices alone do not exclude paid fallbacks, BYOK or paid plugins. |
| [Linear](https://linear.app/developers/rate-limiting) | API key 2,500 requests and 3,000,000 complexity points per user per hour. OAuth app 5,000 requests and 2,000,000 points per user or app user per hour. Unauthenticated 600 requests and 100,000 points per IP per hour. Each query is capped at 10,000 points and endpoints may impose lower limits. Keys for one user share quota. Respect response reset and remaining headers. |
| [Cloudflare Pages](https://developers.cloudflare.com/pages/platform/limits/) | Free allows 500 builds/month and one concurrent build per account, with a 20-minute build timeout and 20,000 files per site. Pro and Business allow 5,000 and 20,000 builds/month respectively. Pages Functions have separate Workers limits. |
| [Cloudflare Workers](https://developers.cloudflare.com/workers/platform/limits/) | Free allows 100,000 requests/day, 10 ms CPU per HTTP request, 128 MB memory and 50 external subrequests per invocation. Requests reset at midnight UTC; route failure mode matters on exhaustion. [Observability](https://developers.cloudflare.com/observability/pricing/) Free includes 0.5 GB/day and seven days retention, then ingestion stops. Paid observability includes 50 GB/cycle and 10 GB-month, with overages at $0.25/GB and $0.10/GB-month. Website plan does not establish Workers or observability entitlement. |
| [Netlify](https://docs.netlify.com/manage/billing/billing-for-credit-based-plans/how-credits-work/) | Credit plans include Free 300/month, Personal 1,000/month and Pro starting at 3,000/month. Successful production deploys cost 15 credits, previews and branch deploys zero deployment credits. Compute costs 10 credits/GB-hour, or 3 for Netlify Server, bandwidth 20/GB and web requests 2/10,000. Team usage is shared; exhaustion can pause web projects. Paid auto-recharge can purchase more credits. Legacy and Enterprise terms can differ. |
| [Sentry](https://sentry.io/pricing/) | Developer includes 5,000 errors, 5 million spans, 5 GB logs, 50 replays and one uptime monitor per month. [Default retention](https://docs.sentry.io/security-legal-pii/security/data-retention-periods/) is 30 days for errors, logs and spans on Developer. Paid plans can bill excess usage. Filter sensitive data and inspect dropped events before comparing rates. |

## Qualification and rollback

Published free tiers are conditional on current terms and account state.
Self-hosted open source avoids a vendor licence fee where its terms permit,
but compute, storage, maintenance and inference remain constrained. Existing
portfolio observations cover owner-sampled provider capacity only. They do
not authorize new spend or establish future quota.

For a candidate with demonstrated benefit, compare the same bounded workload
against the current baseline. Record wall time, peak memory, artifact size,
accessibility findings, data destinations and incremental provider usage.
Test the exact pinned build offline and verify the actual target separately.
Retain the previous artifact and dependency lock; revert only the candidate
change and confirm the prior source and behavior. Preserve original receipts
and reconcile uncertain effects before any retry. This assessment changes no
runtime, account, service, release or issue.
