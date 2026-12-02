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

After 00:00 UTC, the Worker recorded 76 requests and zero subrequests in its
first seven reported minutes. The enrolled Native status still returned HTTP
503. The existing Foo process resumed Linear polling at about 00:16 UTC, and
the authenticated Native read confirmed the expected installation at epoch 2.
The seven full minutes from 00:17 through 00:23 then accounted for 1,465
subrequests, or 3.49 per second. Sustained at that rate, the route would use
about 301,000 requests per day under the existing traffic pattern.
[Recovery readback](https://linear.app/maldous/issue/UIF-1348#comment-71c8ef0d-574f-4908-8be9-5466e00d24ef)

The installed ordinary candidate path reads status and the exact claim and
adds a project binding lookup on UIF. Marked review preparation reads the
claim and report, then rechecks the claim before writing the local original.
Separate scheduler and recovery loops repeat pending observations. An idle
Linear scan alone does not imply one authority request per candidate.

## Emergency authority quiesce on 2 December

The signed workflow had no independent live discovery throttle. Scans reported
`registered=0` while three UIF issues were settling. Under explicit user
authorization, systemd froze the four Foo authority callers. The kernel
confirmed all four cgroups were frozen, and Cloudflare Analytics reported zero
authority requests after 01:07:46 UTC.

On deliberate resumption, preserve each original and reconcile its current
authority state. Keep the temporary hold distinct from request-budget changes
and from the terminal outcome of any retained operation.
[UIF-1348 emergency-quiesce record](https://linear.app/maldous/issue/UIF-1348#comment-92eebf21-091d-48d4-8408-a5f46a136906)

## Reduce request volume

Use one authenticated claim read for the final marked-review preparation
check. The receiver checks the current owner, live grant, stopped state,
lease and coordinator epoch together. Use the explicit no-write observation
scope to coalesce retries after an exact authority-unavailable response.
A fresh authenticated status probe reopens the scope. The existing process
retains its pending work and original receipts.

For healthy candidate discovery, the paired role release can use one
`/v1/candidate/read` request for up to 16 candidates. Native verifies each
candidate against its tracker and verifies each distinct SourcePin in the
batch. At full batches, this replaces 48 UIF or 32 OffMenu advisory requests
with one. Later grant, claim, publication and release checks retain their
existing fences. The protected Native host record, Control automatic intake
record and rendered Native owner member each carry `candidate_batch: true`
when the paired authority supports the route. The predecessor omits the flag.

Track outbound requests and outcomes locally
by route and caller role, without retaining request bodies or issue identifiers.
Measure complete scenarios with idle projects, held originals, and the 64 Foo
plus six hosted slots occupied. Account separately for admission, renewal,
settlement, and receipt reconciliation.

At 70 occupied slots, a 200-second average interval would require about
30,240 renewals per day. A second read on each renewal doubles that cost. The
Native-only attempt-bound renewal capability can replace the second read. It
verifies the exact current owner, lease, expiry, and attempt on renewal and
on recovery of the same retained receipt. The 70-slot estimate includes Morgan;
Morgan's existing renewal contract is unchanged.

Use authenticated events to wake
reconciliation as the platform supports them. A reconnect recovers the exact
originals, and a live authority read still establishes current readiness.

The paired Foo settlement wake profile uses role assembly schema 6 for
Native and Control. The existing reviewer sends the exact retained decision
locator to Control. Control re-reads the independent verdict and wakes Native
after it has verified and retained the accepted completion. Native re-reads
the retained notice and checks the same active attempt before running the
existing settlement handler. After a verified release, Native wakes the
enrolled project's existing intake loop. Socket acknowledgements confirm
receipt of a locator. The existing recovery scan continues after missed
notifications and on restart.

The reviewed role service input sets `review_controller.native_pool` and
`review_controller.settlement_wakes` to true. The protected Native host record
sets `settlement_wake` to true. The Control and normal reviewer host records
pin `endpoints.native_completion_ready` and `control_review_ready_endpoint`
to the corresponding rendered peer paths. The sealed historical reviewer
keeps its existing recovery binding. Qualification still requires observed
authenticated settlement, release and refill for an actual run.
