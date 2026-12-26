# Operator-only publisher rollout
The owner is the existing sole UIF rollout writer. This package does not
authorize a deployment, add another scheduler, or expand the worker's path
scope. units/ contains the exact retained bulk, watcher and per-issue units
plus optional recovery-only units. Verify everything from the reviewed
protected source, with the original package and immutable provenance available.

## Optional ordinary-source watcher
`uif-source-watch.path` and `uif-source-watch.service` are an opt-in
replacement pair for `uif-document.path`/`uif-document.service`; they are not
an additional watcher. It invokes `finish-document
--source-watch`, whose admission is intentionally narrower than `--auto`:
only successful In Review UIF, ANQR or Cloud ordinary-source originals with a
private immutable route record and their original `publicationPending` object
can proceed. The watcher rejects report/evidence, CIX, OffMenu, successor and
legacy/unrouted candidates before it wakes the existing credentialed
per-issue publisher. Only the enrolled per-issue receiver can reconcile a previous effect.

To opt in at an idle exclusive-custody boundary, first stop and disable only
`uif-document.path`; verify it is inactive and that no publisher invocation is
running. Then enable and start `uif-source-watch.path` and
`uif-source-watch.timer`. The timer invokes the same bounded `--source-watch`
oneshot after it is inactive, so a source completion that arrives during a
path-triggered scan receives a later read-only admission pass. It does not
invoke `--auto`, dispatch work, or widen eligible routes. Do not enable both
path units, alter the scheduler or touch the recovery timer. Revert by
reversing those path and timer unit states while preserving all original route
records, receipts and observed holds.

The included user gateway uses a distinct immutable UIF route named
`uif-included`. Only this key uses the fixed `project-routes/uif-included`
workspace and staging pair under the existing private model directory.
Retain earlier route records and their staging refs unchanged. Both
generations use the same native registry, protected receiver, GitHub repository,
publisher locks, receipts and journal. A staged operation must still match
its own original route and handoff before the watcher can wake its unit.

## Stage, do not install
1. Fetch current remote develop, confirm exact reviewed head and scope. Stage
   the reviewed package files, run ./source-manifest > SOURCE-SHA256SUMS and
   review/stage the resulting manifest. In a clean checkout, verify
   sha256sum -c SOURCE-SHA256SUMS and compare ./source-manifest to that file.
2. Run all tests in an isolated network namespace and clean HOME, including
   historical publication/rebase and concurrent owner/recovery checks.
   Systemd syntax verification alone is not end-to-end evidence. Copy only
   reviewed code and intended unit bytes into a private, non-live stage;
   never include original receipts, state, journals or credentials.
3. Have the existing owner verify the exact checked protected merge, package
   digests and actual installed baseline. Capture only prior executable and
   unit bytes, permissions, deployed paths and digests as rollback material.

## Switch under existing ownership
1. Confirm exclusive publisher custody. Direct manual starts are still
   possible; coordinate all operators, do not equate a stopped watcher
   with exclusive ownership. Stop the active publication watcher and its timer if enabled
   (including any previously enabled recovery timer); verify their stop
   and let running bulk/per-issue units settle naturally. Read systemd jobs,
   process identities, original receipts and outbox/destination evidence.
   Do not terminate live publication, restart Itervox or replay effects.
2. If any old or competing invocation may still start, stop before switching.
   Existing publisher scripts flock their old inodes. A stable lock in a
   new version cannot coordinate with an old version that never uses it.
   Keep the original publish-next directory, bare staging, pr-receipts
   directory, journal, lock namespace and destination reader. Only switch
   reviewed executable/unit bytes under exclusive custody, with verified
   owner permissions; do not swap the entire directory.
3. Verify effective source/unit hashes, user identity and local custody.
   Restore only watcher state that was enabled before. PathChanged does
   not guarantee catch-up, so inspect retained pending originals and use
   previously authorized reconciliation only. Enable the recovery timer
   only after exact --recover-originals acceptance (see RECOVERY-CLI.md)
   and existing per-issue authorization readback. No general job dispatch.
4. Read back existing-flow protected check, exact merged destination,
   settlement, and subsequent refill separately. Observe automatic recovery
   of an authorized retained original without a path event, without inducing
   a production failure or treating a dry run as live proof.

## Roll back without losing effects
Quiesce the same publishers and preserve all later effects and receipts.
Restore only previous compatible executable/unit bytes and prior watcher
state with existing bindings. Do not restore old journals, replace receipts,
recreate originals, rewind remote refs, replay mutations, or reset Itervox.
If any original remains uncertain, keep the affected route held and report
the exact unresolved effect to the existing owner.

## Approved implementation-only completion check
The native per-unit completion condition is: if an implementation task has
an exact owner-authored requested source scope and its resulting committed
tree contains none of those path changes relative to the native develop
base, the run must fail before native In Review/publication. Handoff notes,
untracked changes and model claims are not source edits. Explicit report-only
work remains valid. An optional issue-body pair, **not** a new admission
label or required field, identifies a precise scope for future issues:

    Delivery mode: implementation
    Requested tracked files: `src/uif/example.py`, `tests/delivery/test_example.py`

The existing exact “change only”, named-file “edit ... only”, and explicit
two-path implementation directives retain their meaning. An explicit
`Delivery mode: report-only` is not subject to source-change enforcement.
Unclassified legacy prose does not create source authority or a new gate;
the original protected publisher still independently verifies exact scope.
Reconcile any implementation work with ambiguous requested paths before
releasing it, rather than silently inventing scope or assuming full coverage.
The guard acts only on the matched current local native worker, not a
reviewer, an automation, another project or a historical original.

After the reviewed source is installed by the existing sole owner, confirm
zero running, claiming or retrying work and exact publisher/outbox custody.
In the existing effective project settings layer, update the one
`hooks.after_run` command from its existing `--feedback` suffix to
`--required-feedback`, preserving its original env, executable and path.
Set `hooks.after_run_required` to true in that same settings-file revision.
Maintain the existing 60000 ms hook timeout; the wrapper bounds the old
best-effort feedback within that deadline and suppresses its failures as
before. Do not otherwise change tracker states, retry limits, source paths,
provider policy, credential bindings or publisher admission.

Itervox 0.3.3 has native `after_run_required` (non-live setting). The
stock watched settings reload validates and drains the old generation;
make a single atomic external edit of both fields while idle and verify
the native reload log and effective configuration before releasing a fresh
issue. A Settings UI self-save alone can report restart-required without
applying the runtime field; do not infer application from disk readback.
Do not force a daemon restart, retry or replay an original. A no-change
implementation hook fails before handoff synthesis/push/completion; the
stock retry path retains the original workspace and finally enters the
configured Blocked state when retry budget is exhausted. The existing
protected publisher remains unchanged for successful source candidates.

Rollback at the same idle, quiescent ownership boundary: first restore
both exact prior hook settings in a single native watched settings edit
and verify reload, then restore the prior reviewed executable bytes if
necessary. Leave retained receipt journals, original branches/worktrees
and tracker history intact. A retry, new branch or Done result is never
an automatic consequence of the rollback.

## Offline gateway tests

The gateway discovery suite imports the gateway's real Python packages.
Before enrolling this verifier, stage the reviewed Python 3.12 package subset
as a private sibling of the publisher under
`project-checks/uif-gateway-1.114.2`. Preserve relative package paths.
Use only regular, singly linked files verified against the installed wheel
RECORD hashes. Keep directories at mode 0700 and files at 0600. Exclude
local configuration, bytecode, credentials, sockets and the live environment.
Retain the verified subset and its provisioning record with the release.

The verifier checks the complete sorted relative file list and content
against the pinned digest before mounting this subset read-only. It fails
closed if the subset is unavailable or changed. For an upgrade, qualify
the new digest against the real offline suite and publish it with the verifier.
Keep the matching assets for any retained generation during rollback.
