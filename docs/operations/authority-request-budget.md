# Shared authority request budget

The shared authority is the fence for Morgan and Stokowski. Every authenticated
`/v1/*` request on authority v11 forwards to one Durable Object. Read-only
status, project lookup, claim observation, and recovery count when they reach
the object. The Workers Free Durable Objects request allowance is 100,000 per
UTC day, about 1.16 per second as a daily average.
[Cloudflare pricing](https://developers.cloudflare.com/durable-objects/platform/pricing/)

## Incident measurement

On 2 December 2026 AEDT, Cloudflare reported that the UIF account exceeded the
request allowance at 08:22. Workers Analytics recorded 2,224 successful requests
and as many subrequests from 08:22:01 to 08:31:38. That is about 3.85 per second
for that sample. From 08:31:39 to 10:38:26 it recorded 3,724 HTTP 503 responses
with no subrequests. The authenticated response body was
`{"error":"authority_unavailable"}`. The UIF authority was the only Durable
Object consumer shown in the account's analytics. Those metrics do not
reconstruct the provider's exact billed request counter. Retained telemetry did
not expose path or caller counts.
[Incident evidence](https://linear.app/maldous/issue/UIF-1348#comment-2c783509-6e33-431b-8ac8-dfe04f9f8674)

The installed ordinary candidate path reads status and the exact claim and
adds a project binding lookup on UIF. Marked review preparation reads the
claim and report, then rechecks the claim before writing the local original.
Separate scheduler and recovery loops repeat pending observations. An idle
Linear scan alone does not imply one authority request per candidate.

## Reduce request volume

Use one authenticated claim read for the final marked-review preparation
check. The receiver checks the current owner, live grant, stopped state,
lease and coordinator epoch together. Use the explicit no-write observation
scope to coalesce retries after an exact authority-unavailable response.
A fresh authenticated status probe reopens the scope. The existing process
retains its pending work and original receipts.

For healthy candidate discovery, group eligible observations by existing
authority and project scope. A bounded batch can return candidate dispositions
in one invocation. Admission, renewal, publication and release still use
their exact mutation-time fences. Track outbound requests and outcomes locally
by route and caller role, without retaining request bodies or issue identifiers.
Measure complete scenarios with idle projects, held originals, and the 64 Foo
plus six hosted slots occupied. Account separately for admission, renewal,
settlement, and receipt reconciliation.

At 70 occupied slots, a 200-second average interval would require about
30,240 renewals per day. A second read on each renewal doubles that cost.
Qualify any reduction against idempotent old renewal receipts and a concurrent
change of owner, generation or lease. Use authenticated events to wake
reconciliation as the platform supports them. A reconnect recovers the exact
originals, and a live authority read still establishes current readiness.
