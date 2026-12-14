# UIF-1374 hosted assessment recovery

UIF-1374 run 6 remains held in Core as `report-unknown`. Its original provider
operation is `80974647567642778e4dfa6ff4739b53`. Foo has no terminal provider
result, session, expected report body, or controller disposition for it. The
current `_resume_settlement` branch requires the exact frozen report and an
authenticated Linear readback. The run cannot pass that branch.

The existing assessment was read-only. A future Core recovery must preserve
the unknown outcome and fence report and claim writes from that original before
it can admit another assessment. The exact operation belongs in the current
native owner lifecycle rather than a second scheduler.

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

No such quarantine-to-successor operation was found in the installed Core.
This recovery design performs no transition and supplies no receipt for run 6.

## Protected readback preparation

The fixed ingress accepts only the sealed operation, the candidate release digest,
and a status or recovery action from the commissioned kernel peer UID. Mount
the status callback first. Keep the recovery callback unmounted for readback
qualification. A successful status read confirms the current owner readback
only. It does not release the original or admit a successor.

The previously enrolled independent reviewer is `uif-review` (UID 883).
The reviewer maintainer supplies the independently pinned, root-protected profile
and verifies the hosted account principal, credential epoch, no-write runtime,
and included-only entitlement under that actual role. Use the existing enrolled
Python environment and protected profile configuration for:

```text
python -I -B -m uif.stokowski_cloudflare.review_profile_bootstrap register --config <protected-profile-json> --config-sha256 <independent-canonical-digest>
python -I -B -m uif.stokowski_cloudflare.review_profile_bootstrap verify --config <protected-profile-json> --config-sha256 <independent-canonical-digest>
```

The existing maintainer owns the exact protection and account authentication
handoff. A personal CLI session under UID 1000, a quota read alone, or the
historical reviewer's current profile cannot supply the new hosted observer.
