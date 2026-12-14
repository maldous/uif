# Shared authority request budget

The shared authority fences claims, leases, reservations, and recovery. Every
request that reaches it consumes the selected route's available request budget.
Measure the actual route, caller, response, and request rate before admitting
work that depends on it. A status response, empty scan, or aggregate analytics
result does not establish capacity for a different operation.

## Control request volume

Use one authenticated read for the final check that a selected operation needs.
The receiver must validate the owner, grant, stopped state, lease, and
coordinator epoch together. Reuse the same original after an unavailable
response. A new authenticated read may reopen a held scope.

Candidate discovery may batch only where the paired authority and enrolled
Native and Control bindings support it. Native still verifies each candidate,
tracker state, and distinct source pin. Claim, grant, publication, release,
and settlement checks retain their own fences. Do not enable batching merely
because a rendered input contains a compatible field.

Record request counts by route and caller without request bodies or issue
identifiers. Measure admission, renewal, settlement, and receipt reconciliation
separately under realistic occupancy, holds, and restarts. A projected rate is a
planning limit, never a reservation or grant.

## Protect originals during pressure

When authority is unavailable, preserve the exact operation and current local
receipt. Hold only dependent work. Reconcile its authority state before retry,
rollback, release, or replacement. A user stop remains effective. Do not freeze
or resume callers without the owner-authorized control procedure.

Use authenticated events as an optimisation where the platform supports them.
They do not replace an authority read, and missed notifications require the
existing recovery scan. Settlement wakeups carry only an exact retained locator.
The receiver independently checks the verdict, active attempt, and release
before continuing intake.

## Source and runtime alignment

Keep the selected runtime, protected source pointer, and verified deployment
binding aligned through the existing maintenance path. A merge, local source
read, or schedule observation cannot refresh a protected pointer or establish
admission. Reconcile an uncertain publication against the original operation.
See the [source maintenance guide](standing-source-maintenance.md) and
[continuity decisions](continuity-decisions.md).
