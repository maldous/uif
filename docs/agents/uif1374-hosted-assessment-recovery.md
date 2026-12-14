# UIF-1374 hosted assessment hold

Preserve the unresolved run 6 provider operation
`80974647567642778e4dfa6ff4739b53` as `report-unknown`. Verify current
ownership and status in [Linear](https://linear.app/maldous/issue/UIF-1374).
The original remains non-replayable. Require the exact report and authenticated
readback before settlement. Keep report and claim mutations fenced.

## Recovery requirements

1. Reconcile the original and verify no accepted report, source selection,
   writable author, or publication intent exists for run 6. An unavailable
   read leaves the issue held.
2. Under the same native issue owner, compare the current issue, scope, run,
   operation, settlement digest and task ownership. Preserve the exact run-6
   settlement bytes before replacing any current pointer. If custody advances,
   stop reconciliation and preserve the newer owner.
3. Record the original as held and non-replayable without turning unknown into
   a successful or uninvoked result. Retire its ability to post a report, select
   source, or release a subsequent claim. A crash before completing that
   disposition must retain the original and leave successor admission closed.
4. A separately authorized new assessment must obtain its own run and invocation
   through the existing scheduler. Only Core's qualified source-selection
   report, authenticated confirmation and ordinary prepared checkout can
   proceed to the one authorized writable attempt.

Before deployment, exercise the candidate on a disposable Core issue. Verify
a different scope or digest, a late old writer, a duplicate reconciliation,
and a crash before and after retirement. The successor must have the sole owner
and a different invocation, and the retained bytes must survive both paths.

Require independent proof of an installed recovery path. These conditions do
not authorise a transition, a reviewer registration or a new invocation.

## Protected readback preparation

The fixed ingress accepts only the sealed operation, the candidate release digest,
and a status or recovery action from the commissioned kernel peer UID. Mount
the status callback first. Keep the recovery callback unmounted for readback
qualification. A successful status read confirms the current owner readback
only. It does not release the original or admit a successor.

The enrolled reviewer maintainer must verify the independent protected
profile, account principal, credential epoch, no-write runtime and included
entitlement under the applicable role. A personal session or quota read
cannot establish those conditions.
