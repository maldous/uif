# Unattended delivery acceptance

The UIF service runs Itervox 0.3.3 with OpenCode 2.3.2 and a shared
tool pool. Native Linear intake covers six projects: UIF, ANQR, Cloud,
CircularQuay, OffMenu and CIX. A single shared 64-issue ceiling applies across
authorized work, not per project. Count active claims, model requests and
verified completions separately. Automatic pickup and refill can succeed even
when publication needs operator assistance. Record assistance.

On 27 December 2026 the verified Foo settings contained eleven repository routes. Seven had a nonempty fresh launch scope. UIF retained `uif-included` and `uif-exact-owner`. ANQR and Cloud retained `anqr-included` and `cloud-included` for qualified source work and gained `anqr-report` and `cloud-report` for evidence-only work. The separate `cix-public-docs` route permits only `docs/documentation-map.md` with independent review. It grants no CIX product execution.

The older `anqr`, `cloud`, `anqr-next` and `offmenu` entries had empty fresh scopes. CircularQuay still required its bootstrap baseline. Verify current settings before relying on this snapshot. A configured route does not establish that an issue was picked up, published or settled.

As of 26 December 2026, installed fresh ordinary source profiles cover UIF
and qualified ANQR and Cloud source work only. The rollout owner's updated
scope supersedes the sibling commissioning restriction for qualified source
work. Intake discoverability is not permission to execute; qualified source
execution is not actual delivery. Delivery still requires verified destination
and Linear evidence under the checks below. This does not establish sibling
delivery or authorize activation. CircularQuay retains its existing bootstrap
owner and PR; OffMenu requires its own acceptance evidence and publisher.
Preserve CIX control state and all production and Lean holds.

The Foo rollout owner drains active work before using
`systemctl --user stop uif-1348.service`. For rollback, restore verified
configuration and matching source, reconcile outstanding effects, then use
`systemctl --user start uif-1348.service` and check native Linear intake.

The [product comparison](../stock-products.md) records an incompatible
combination. Itervox 0.3.3 supplied sandbox flags that Codex 0.177.4
rejected. Keep that pairing out of production until compatibility is
demonstrated with sandbox restrictions intact.

## Standing grants and fresh admission

A standing project authorization survives changes in runtime availability. It does not start work. The delivery verifier reads `portfolio-grants.json` and checks each configured repository route against its project, route digest and ordered list of fresh profiles. Each profile must be enrolled and enabled for fresh launch. A project can retain its authorization with no qualified routes.

When a project has no eligible work, compare its qualified routes with the workspace routes and fresh launch scope. Check current issue ownership, requested files, dependencies and provider availability separately. Preserve original operations and uncertain effects. Verify publication at the destination and read back Linear settlement before reporting delivery.

## What can proceed

Use Linear as the sole source of live work. Read the issue, current owner,
scope, dependencies and holds in the owning project. Follow that project's
existing review, publication and release rules. Continue independent work
already within scope. Preserve every explicit stop, current claim and uncertain
operation. Leave CIX in its observed state and keep USF routing separate.
OffMenu retains its own acceptance evidence, publisher and production controls.

Prefer stock products and native settings. Document each remaining gap,
affected version and observed result in the existing issue. Limit integration
code to that gap and test success, failure and recovery in isolation. Never
weaken isolation, change accounts or expand access to work around a failure.

Keep additional cost at zero during normal operation, exhaustion and outages.
No paid fallback, purchases or use of purchased credits. Continue authorized
deterministic work. Keep local inference disabled even during an outage.
Preserve work that needs an unavailable service
until it can resume safely. Never wait for advice, a model or an approval to
advance otherwise eligible work.

## Check automatic refill

For a Foo cutover, apply the [nonprivileged cutover checks](native-provider-successor.md#qualifying-nonprivileged-foo-cutovers)
within the [UIF-1348 commissioning scope](https://linear.app/maldous/issue/UIF-1348/uif-commission-autonomous-delivery-on-foo-and-verify-unattended-refill).
On 26 December 2026, the first post-start check looked for `HEARTBEAT.md`
before regeneration. Allow a bounded observation window, based on the configured
heartbeat and polling intervals, for a freshly regenerated heartbeat and a
successful post-start Linear poll; record the deadline and observed results.
Verify the expected executable and that a single PID owns both the scheduler
and daemon locks. Check pending writes and confirm retained originals remain
in their original custody with their receipts. A missing initial heartbeat
alone does not justify another restart. If readiness remains uncertain at the
deadline, reconcile active work and outstanding effects before rollback under
the procedure above. Never restore old tracker or publisher data. Preserve
existing holds and project authority. These readiness checks do not establish
live delivery; keep live delivery evidence and automatic refill acceptance
separate, using the checks below for the latter.

1. Confirm the first issue reached its intended destination. Record the
   verified revision, settlement and release of the worker slot.
2. Match the waiting issue's original Linear UUID to the next scheduler
   claim. Require a UUID distinct from the first issue, not a retry or
   continuation of it. Confirm it was eligible before the slot became available.
3. Verify independent automatic dispatch and the new worktree. Its fresh
   starting commit must match remote `develop` at pickup and include the
   prior verified destination revision.
4. Require real subsequent settlement of the second issue, with destination
   evidence and Linear readback. Separate queue wait, tracker sync, checkout
   and inference time. Compare settlement to the next claim alongside accepted
   work and host pressure. A free slot alone shows capacity.
   Manual dispatch and synthetic runs do not demonstrate automatic refill
   from the live queue.

An implementation missing a source stage remains unresolved, even after the
worker releases its slot. Follow the [missing-stage recovery instructions](uif-publication-destinations.md#recovery-instructions);
worker success and In Review alone do not establish settlement.

## Distinguish empty intake from stale source

1. Read the scheduler’s running count and free slots. A full slot means
   capacity is occupied, even if the queue appears empty.
2. Check Linear for independent Ready work after ownership, dependencies
   and holds. With a free slot and no eligible work, intake is empty.
3. `dispatchPressure.eligibleWaiting` counts workflow eligibility for one tick
   with the slot limit raised, excludes running issues and in-flight claim checks,
   and does not prove repository or source eligibility. If
   `dispatchPressure.eligibleWaiting` is positive while running workers are zero
   and slots are free, do not draw conclusions from a single completed tick.
   A backend-limited log may show a
   row without a candidate original route (an empty hold key); such a row does
   not prove the intake is empty or that the gap stems from a backend limit.
   A backend-limited log with an empty hold key alone cannot identify its cause.
   Check current scheduler launch profiles and owner scope, not the agent
   environment profile catalog. If no profile matches,
   check route qualification and owner scope before attributing the gap to capacity.
   Also confirm the actual account/runner cooldown window (e.g., subscription-cap
   error backoff) before attributing idle capacity to throttling or a cooldown. Only
   then treat the tick as evidence of workflow eligibility.
   In a read-only check, match Ready UUIDs from the fresh Linear pull to that
   tick’s reservations, completed claim results and running workers. Check
   current route and source authority for fresh work. Match `recovery_only`
   results to retained originals and receipts; they are not fresh starts.
   If none of the waiting rows has a matching fresh route and source candidate,
   no worker can start fresh work even with free slots. Check this before
   attributing the gap to capacity, a provider cooldown or stale intake.
   Do not dispatch manually, change routes or replay.
4. If there is an eligible `Ready` issue and at least one free slot, do a
   read-only check for a native runner-wide account/provider cooldown (for
   example a subscription-cap error backoff) **only after** confirming a
   matching current scheduler launch profile and owner scope, and the actual
   account/runner cooldown window. Compare
   (a) the eligible issue’s UUID, (b) free capacity, and (c) the runner/account
   cooldown window. A cooldown that blocks dispatch matches the
   [UIF-1633](https://linear.app/maldous/issue/UIF-1633/keep-independent-providers-usable-after-a-subscription-cap-reaches)
   failure mode.
5. When a cooldown is present, distinguish what actually happens:
   - **Immediate failover**: another eligible profile may serve the same
     issue or independent work while the cooled-down account remains blocked.
   - **Recovery of the interrupted original**: the held issue resumes (or is
     retried) once the cooldown clears.
   - **Fresh continuation after the hold**: once the cooldown clears, the next
     eligible issue begins without intervention even if the interrupted issue
     remains held.
   After cooldown an eligible issue may start, with no guarantee of queue order.
   A cleared timer alone proves neither resumption nor retry of an interrupted
   original. Require a matching original run and receipt before reporting
   recovery, and keep the distinction between fresh continuation and recovery.
   Use the completed unattended-refill evidence under
   [UIF-1348](https://linear.app/maldous/issue/UIF-1348/uif-commission-autonomous-delivery-on-foo-and-verify-unattended-refill)
   as the ordinary-work baseline and record which path you observed.
6. Compare the protected Foo checkout’s HEAD and local `origin/develop`
   with `git ls-remote origin refs/heads/develop`. Report any mismatch to
   the source owner under the [operating procedure](../operating-procedure.md).
   Matching revisions are necessary for fresh work and grant no admission.
7. For an existing attempt, use authenticated status and the original
   receipt to check its destination. Follow [delivery continuation](../agents/delivery-continuation.md)
   with the owner if access or the outcome is uncertain. Do not resubmit.

## Trace a handoff

1. Match the Linear issue UUID and branch to the Itervox run ID. Compare
   the request in the original worker session with Linear's edit history.
   Keep private inputs and credentials out of public logs.
2. Compare the starting commit with the remote base at pickup. Record
   the staged commit separately from any later handoff or correction.
3. Check the PR head against the accepted commit. A worker summary or
   an In Review state alone cannot establish publication.
4. Verify the merge parents, tree and content at the actual destination.
   Then read back the issue state and link in Linear. If a reply is
   missing, reconcile the original operation with its owner before retrying.

## What to verify

For a proposed product, check its actual supported version, account access,
workspace boundaries and ability to respect existing holds. Keep evaluation
isolated from live work. Selection, installation and activation each require
their own evidence. A successful startup alone cannot establish delivery.

For an authorized issue, follow [delivery continuation](../agents/delivery-continuation.md).
Apply the [publication checks](../operating-procedure.md#publication-checks).
Keep the exact revision, checks, disposition of findings, destination and
Linear outcome together. To establish unattended continuation, verify a
second eligible issue's independent dispatch and subsequent settlement under
[Check automatic refill](#check-automatic-refill). If an outcome is uncertain,
reconcile the original with its owner before any retry. Preserve the original receipt even
after a later correction.

[Earlier issue records](../agents/ordinary-issue-pickup.md) document specific
outcomes. They confer no authority to resume work or change service state.
