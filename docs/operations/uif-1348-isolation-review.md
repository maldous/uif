# UIF-1348 · One-time isolation stop for independent review

**Draft only. The decision today is HOLD.** The owner approved preparation
for review. No execution authority, new operation, pause, stop, deployment
or resumption is conveyed by this document, the rehearsal, or merging it.
The [normal installer procedure](../windmill/foo-installer-workflow.md)
remains in force. This proposal has no runtime entry point.

## Decision requested of reviewers

For the exact Foo predecessor below, allow one coordinated **isolation stop**
before the missing Accounting proof. The old reporters cannot reconnect,
and stopping Native loses the only live failed task. The new order would
block every new send before stop, then require each surviving owner to
prove that no earlier write can still progress **before selecting any
replacement**. Preserve the failed slot with explicit unavailable fields.
Never interpret the old stream as continuous. Do not relax the evidence
needed before switching, restoring or resuming.

The cost of this exception is real. A send already in flight could finish
during isolation. If its state cannot be established, the system may have
to remain stopped and fenced. The current failed task's unexported fields
would be lost. Reject the proposal if either consequence is unacceptable.
If a positive check below is unavailable, the preceding phase must hold.

## Scope to pin once

| Item | Exact review reference |
| --- | --- |
| Host and repository | `foo` · `maldous/uif` · [UIF-1348](https://linear.app/maldous/issue/UIF-1348) |
| Selected predecessor | [`uif1348-6b1db0c3-r4-worker-338-01`](https://windmill.aldous.info/run/01a26f79-9439-9bf2-486c-6b81dafbcacc?workspace=foo) |
| Terminal receipt SHA-256 | `0f5214fc37d8884a2d3cf09dce7ed6f718a2d510e20280de244fe20fe3391071` |
| Effective overlay and base | `9355d278ee6d09357280a7daba4f51945e94ff26` over `7d054c2c37038da8ad6b1723a7a343b0c36cd758` |
| Selected release | `1bd45d65532f3340c829d099b12224c0ceba844c1cf2393e69c7c569e1ad2ec2` |
| Selector SHA-256 | `1dd881e69aade2ce03dfb07409d787f8aedd68f1c6c7e80fc76d40a6e863dee6` |
| Native invocation | `10e83b4df8a74fc4a1174f5223210b6b` |
| Probe invocation | `a6618d2334544ca6a78d82f9632e655b` |
| Accounting invocation | `1c232d4cbf1e4629849e01e1259610dc` |
| Failed feed invocation | `04ec6eef3b6443fbb5c7295a4ad28028` |
| Candidate for comparison | [PR #346 at `cf9c78d6fd6cfe09bb36f6a13338892cfd8597ca`](https://github.com/maldous/uif/commit/cf9c78d6fd6cfe09bb36f6a13338892cfd8597ca) |

The candidate has no exception path. The effective installation includes
role-specific changes since the predecessor receipt. Recheck current
launcher, Source, Control, Authority, Publisher and observer bytes, owners,
process identities and all affected services. A changed predecessor,
unexpected writer, altered custody, new admission or expired authorization
invalidates the proposal. Never repin a running operation. Any later
approval must identify the exact reviewed exception revision, command,
installation, operation ID, writer, time window, forward manifest and
distinct inverse manifest. The installer must consume it at most once
through its existing protected original. Only same-original reconciliation
remains available after entry. No standing override, second ledger or
automatic renewal.

## What the current evidence establishes

The [14 December 06:34 AEDT readback](https://windmill.aldous.info/run/01a270e6-ab1e-af16-4f2c-d54a7c8e2bf3?workspace=foo)
showed UIF enabled and the five other projects paused, zero tracked tasks,
one occupied failed slot, seven settling, two retries, 16 active UIF claims
and one other active claim. The feed failed. The diagnostic digest of the
17 retained claim rows was
`8ee27a526773165aed5b0acadbf456f9e8e636b6bd253a5f118fae5c6da40fdf`.
This covers the issue, attempt, lease and state columns only. It cannot
substitute for the replay history, owner inventories or a write barrier.

| Original group | Evidence to protect and remaining gap |
| --- | --- |
| Seven settling | [Native and Authority comparison](https://windmill.aldous.info/run/01a2700b-56b5-2e39-5549-48d8094f7ac4?workspace=foo) and [session comparison](https://windmill.aldous.info/run/01a2706b-b9c5-c781-5e84-6b6bfc1d5898?workspace=foo). Pin every settlement file, workspace identity, exact continuation, session, attempt, claim, journal and replay fence. Any unprovable divergent in-memory continuation blocks the stop. |
| Five ordinary starts | UIF-1322, 1323, 1336, 1338 and 1354 retain start evidence. Do not infer a terminal result from a missing completion signal. |
| Two Author admissions | UIF-1393 and [UIF-1394](https://windmill.aldous.info/run/01a27068-65a4-a579-b0fb-be50011b9eb3?workspace=foo) remain unresolved. Keep the attempt, admission and workspace originals. |
| UIF-1382 | [Generation 8 receiving record](https://windmill.aldous.info/run/01a26faa-353a-ae8c-fbae-0499739ec925?workspace=foo) matches the candidate. Require the receiving owner's original and grant. Never substitute the earlier generations. |
| UIF-1358 | [Dispatch and removal history](https://windmill.aldous.info/run/01a27006-5399-e784-51ae-a8f87f6f80a2?workspace=foo) with canceled issue, missing workspace and active claim. No recreation, cleanup or release. |
| One other claim | Require its owner's opaque authenticated custody and replay digests. No inspection of unrelated work, transfer or change to that lane. |

The [original evidence](https://linear.app/maldous/issue/UIF-1348#comment-6dc19415-8771-45a3-9852-b2493d39a62f)
links UIF-1394's generation 1 request
`7237454928cd61cc5673ebff5aaa7503f17f4bce1a4b4156833e3daceb3a8aa0`
to fence `e4e232721d658bcc89e1bd87f2383c9b8175a45205b1f8f3c296672e67c698b0`.
Keep it failed, claimed and occupying one slot, with no task, timer or retry
started on its behalf. Preserve the observed null session. Mark the
unexported Core retry number and error **unavailable** separately from an
observed null, the Authority attempt and the [historical dispatch log](https://windmill.aldous.info/run/01a26fa4-228b-dc8e-9882-f52fa43caf5c?workspace=foo).
Carry the provider outcome as unresolved. Neither logs nor a missing
provider record authorize a no-start verdict. Never feed an inferred row
to the ordinary held-startup reader. Both packages must support this
distinction before any isolation stop.

## Evidence owners and the stop boundary

The independent technical and release reviewers must trace the actual selected call
paths to a closed set of writers, including asynchronous descendants.
For every row below, require a named enrolled owner, a non-bypassable
barrier shared by the real send path, a durable high-water mark and list
of admitted originals, and an authenticated reader that survives the stop.
Every held outcome must be indexed by its actual boundary owners. Include
non-claim operations, such as a pending feed ingest, in that same inventory.
A shared service needs separate role-bound evidence for each boundary.
Prove these readers and a recoverable exclusion survive loss of the
installer process before taking services down. Each subsequent observation
must bind the operation, action entry, phase, current cohort and inventory.
Never reuse an earlier sample to certify a later phase.

| Owner | Required positive evidence |
| --- | --- |
| Native and Probe | Admission, callbacks, background tasks, retry timers, workspaces and child execution closed. Confirm zero workers and exact occupied slot. Include every tracker and model send. |
| Feed and Accounting | Preserve the failed epoch, pending ingest and last acknowledged boundary. Record the gap. Verify no unaccounted sends remain through owners of the actual effects. Never manufacture a final watermark. |
| Control and Authority | Seal grant, transition, claim, write and release paths. Read all generations, original requests, receipts, replay fences and outstanding operations under that seal. |
| Workspace and Source | Exclude active editors, queued writes and source refresh. Verify staged writes, file and directory identities, exact bytes and local journals. |
| Provider and independent Review | Fence all invocation routes and delegated workers. Reconcile every accepted request with its owner, including interrupted sends and outstanding remote tasks. No alternate model or paid route. |
| Publisher, tracker and destination | Close publication, Git, tracker, deployment and callback sends. Reconcile queues and outstanding requests with the authorized destination writer. A Git-only seal does not cover other writers. |

An empty effects table, a frozen process, no matching pull request, a
timeout or an unchanged file does not establish inactivity. If a possibly
accepted request cannot be enumerated or durably fenced, hold. Do not
assume a generic root job can stand in for an enrolled owner.

## Proposed sequence for a later, separately authorized operation

1. **Before the stop.** An independent reviewer must approve the exact
   artifacts and evidence path. Rehearse both cold directions, crashes,
   acknowledgement loss and replay refusal against those bytes. Verify
   the lock, writer, paused roster of six, closed intake, positive zero
   workers, write barriers and recoverable inventory above. Preserve the
   two exact paused retry rows without timers. Compare stable owner samples
   under continuous exclusion. Do not stop if any requirement is missing.
2. **Isolation only.** Persist the one-use stop entry before the effect.
   Bind the original operation, command, predecessor, PID and invocation,
   approval, writer, barrier, inventory and artifacts. Keep independent
   readers alive. Verify all targeted predecessors and descendants are
   stopped and no replacement has started. Keep all admissions fenced.
3. **Before the switch.** Each owner must account for the full gap and
   every request through its sealed high-water mark, including the last
   request admitted just before closure. Require positive evidence of a
   terminal outcome, permanent fence, or unknown but inactive outcome
   with no remaining ability to progress or replay. Require zero pending
   writes, no unaccounted originals, and unchanged custody. An unresolved
   outcome remains held. No switch while an owner lacks proof.
4. **One coordinated switch.** Persist the forward entry once. Start only
   the independently reviewed selection, paused. Verify exact deployed
   bytes, new process identities, fresh Native and Probe startup frames
   in the same new Accounting epoch, zero pending, lost and startup events,
   and the entire unchanged inventory. No old coverage is reused.
5. **Inverse and interruption.** Only a separately verified held-slot
   inverse may run from a positively identified and fenced forward state.
   Journal it once and repeat all checks with another fresh cohort. Bare
   rollback loses the slot. Any loss of exclusion, partial change, missing
   receipt or uncertain response means hold and observe the same original.
   No duplicate action, blind reversal or automatic retry. Restore
   exclusion before any further investigation that depends on it.
6. **Separate resumption decision.** End this exception paused. Only after
   the intended deployed destination and owner checks pass may the normal
   authorized control resume UIF alone. Require genuine automatic pickup,
   execution, independent review, publication, destination verification,
   claim release and a distinct automatic refill. Linear Done requires a
   separate receipt from its authorized writer. Other projects stay paused.

## Offline review and open dependencies

Run the counterexamples from the checkout root with
`PYTHONPATH=src:tests/delivery python3 -B -m unittest test_foo_isolation_inventory test_rehearse_foo_isolation test_foo_emergency_review_boundary`.
The [trace model](../../tools/delivery/rehearse_foo_isolation.py) and
[inventory model](../../tools/delivery/foo_isolation_inventory.py) compare
hypothetical values only. They cannot authenticate a seal, prove that a
receipt is fresh, issue a command or furnish a live checkpoint. The
scope digest represents the full approved manifest. The hypothetical grant
is deliberately confined to tests of a future decision. No live manifest,
authority or usable receipt is available from this exercise. The model
checks one trace. It pins the project scope and custody group of each
reservation and requires Authority coverage of all 17. Group-specific
owner lists are minimums. Each enrolled owner still has to enumerate the
actual sends. Separate Native and Probe frame receipts must bind the
invocation, shared fresh epoch, action entry, phase, cohort and inventory
for each startup. Enforcing one use across crashes and validating real
owner signatures, expiry and coverage remain installer responsibilities.

**Still missing before any stop** are verified real writer barriers and
surviving readers, complete owner inventory, an authenticated zero-worker
sample under pause, a reviewed implementation that keeps unavailable fields
distinct in both directions, qualified forward and inverse artifacts and
explicit one-use execution approval. Reviewers should reject any design
that opens an execution path before those exist.
