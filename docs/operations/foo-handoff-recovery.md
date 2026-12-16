# Foo handoff recovery evidence

This note preserves the operator interpretation of a Foo handoff or recovery.
It adds no approval path, startup rule, authority, or replay mechanism. Use the
existing Native, Control, Source, Authority, and destination-owner contracts
for an actual transition. Linear remains the only live intake.

## Status vocabulary

Keep these results distinct in an incident report and in a recovery handoff.

| Status | Required evidence | Does not prove |
| --- | --- | --- |
| **Prepared** | A reviewed, content-addressed artifact or an offline qualification result. | Selection, installation, service start, intake, or delivery. |
| **Selected / installed** | The exact selector, effective service identity, and installed revision read from the destination. | A live request reached a peer or that a worker completed. |
| **Observed readback** | A timestamped authenticated reader result, limited to its listed fields. | The outcome of a different request, a remote write, or an unobserved lifecycle stage. |
| **Claim / reservation** | The Authority fence for the exact original. | Admission, a worker, publication, delivery, release, or Linear Done. |
| **Admission / writable intake** | Native and Control's exact accepted admission under current identity. | Automatic pickup or completed work. |
| **Verified delivery** | Exact worker, independent review, publication, destination, release, and authorized terminal-owner receipts. | A later automatic refill unless that distinct pickup is also observed. |

A timeout, empty reply, malformed reply, and authenticated refusal are distinct
observations. Each requires reconciliation of the same original; none is
permission to issue another effect.

## Read-only investigation

Use the authenticated reader already enrolled for the component and report its
timestamp, invocation, selector, and result class. Limit any host inspection
to non-mutating identity and status fields; redact unit-specific arguments,
credential locations, issue bodies, and raw journal payloads in shared notes.

Examples of safe categories of observation are:

```text
service manager: unit name, ActiveState, MainPID, InvocationID
Native/Control: selected revision, pause set, lane status, request terminal class
Authority: exact claim/fence and lease state for the original
Source: selected head, verification result, and plan validity state
destination: exact publication/deployment and terminal-owner receipt
```

Do not turn an observation into a command to stop, start, switch, release,
reclassify, resend, or manually dispatch. When a reply is missing, read the
original action and both peer/destination sides first. Preserve uncertain
originals, journals, replay fences, and project-specific holds.

## Evidence interpretation: UIF-1348 checkpoint

The following historical, redacted receipt links are retained for the incident
record. They are not assertions of the current process state.

- At **20:26:03 AEDT, 15 December 2026**, the
  [original-completion join](https://windmill.aldous.info/run/01a27905-f9ba-2e71-bb22-e3061116a774?workspace=foo)
  read the selected identity, 18 active claims, and seven settling UIF rows.
  It matched a retained normal delivery for UIF-1382 and an expired grant.
  The [exact fence comparison](https://windmill.aldous.info/run/01a2790a-0162-05fe-a626-4ee4add5f178?workspace=foo)
  identified generation 7 as the Author donor. Its completion has
  `accepted=False` and matches the retained result digest. Generation 8
  received that candidate. Its own lease expired with no matching completion
  in the observed ledger. Never reuse a donor completion as a receiver
  disposition or reopen the Author just because a receiver lease expired.
- At **20:26:24 AEDT**, the
  [retained-Control join](https://windmill.aldous.info/run/01a27906-483a-bdc6-d28f-2edbf8c29ff1?workspace=foo)
  found an unversioned matching Control-decision document and no matching
  Control-completion document for that fence. It also recorded a held Native
  workspace-read and an outer tick `invalid_json`. The latter is a log class,
  not an authenticated worker refusal or a completed effect.
- The two joins report different `tracked_tasks` values at separate timestamps.
  They must not be merged into a synthetic worker history. Neither receipt
  proves autonomous pickup, independent review, publication, deployed
  destination verification, claim release, Linear Done, or refill.

The other project lanes were reported paused in both reads. Preserve those
pauses rather than using a UIF investigation to admit unrelated work.

## Handoff checklist

1. Name the exact original and retain its claim, journal, replay fence, and
   outcome state unchanged.
2. Record the current selected revision and service identities through their
   authenticated readers. A source test or staged package is not an install
   receipt.
3. Reconcile an uncertain peer interaction against its original and terminal
   evidence before considering any further action.
4. Report intake, worker execution, publication, destination verification,
   claim release, Linear Done, and refill as separate facts with separate
   receipts.
5. Keep non-UIF pauses and all historical holds intact unless their established
   owner records a supported, independent change.

For the mounted delivery roles and their ordinary evidence boundaries, see
[Native Foo delivery bindings](native-delivery-binding.md).

## Reading a failed handoff

For [the December 15 observation](https://windmill.aldous.info/run/01a27902-eb4a-ad01-f997-8c9f3e569c72?workspace=foo),
Native saw ten empty replies. The observer refused ten recursive workspace reads
with matching identities. Three scheduler ticks and seven settlement tasks
reported decoder errors. Count individual requests by operation and request
digest where available. The earlier client had no request digest in its log,
so these historical counts give aggregate correlation only.

Check the enrolled installer peer separately from the ordinary Control peer.
The same socket accepts read-only Native pause evidence and ordinary workspace
traffic. A workspace handler can wait on a successor check that asks the same
listener for fresh pauses. Preserve the authenticated pause read, all other
request serialization and the current transport deadline. Never use a cached
pause set or a larger timeout to decide a request succeeded.

For a launcher repair, execute the generated pin iteration on the proposed
bytes in isolation. Verify each selected file against its hash and rehearse the
exact inverse. Compilation alone missed a nested pair in the
[failed launcher](https://windmill.aldous.info/run/01a278e3-afe8-9ed8-2e7b-a5bfdf2441cd?workspace=foo).
Compare live peers against the accepted selector and original startup receipts
after each handoff. The [observer readback](https://windmill.aldous.info/run/01a278fa-95f5-280f-1ccb-1521507bd797?workspace=foo)
illustrates a verified peer response while delivery was still unproven.

When the ordinary queue is empty, match Linear project and issue UUIDs to
current Authority leases, dependencies and Source stage approvals. A team
can include other projects. A fresh model catalogue cannot revive a lease,
create a writable plan, or prove an independent review. Reconcile the original
through its enrolled owner before acting on any unknown acknowledgment.

## Event-driven handoff and recovery

At each boundary, identify the enrolled caller, responding invocation, selected
release, immutable operation and entry. Check the producer, transport, outer
installer, observer and service lifecycle together. A challenge-bound response
must still match the epoch, baseline, projection, settlements, pause scope,
activity counters, reservations, journals and replay fence. Scheduling delay
alone says nothing about those fields. A refresh must obtain new evidence from
the same authenticated owner under unchanged custody. Keep lease, user-stop,
authorization and coverage restrictions in force.

Before the resume entry exists, use the protected startup read. After entry,
the event reader binds the challenge to that exact entry and both peers.
While waiting, keep the same pending request. Use an idle wake only to
reobserve the binding. Record EOF before decoding, distinguish malformed
content from an authenticated refusal, and log the failing comparison using
an allowlisted reason and opaque operation digest. Avoid payloads, commands,
credentials, workspace content and raw replies.

An entry alone cannot establish whether a send happened. Reconstruct the
original owner, boot, deployment, journal and exact control flow. A paused
dashboard, empty effects table or missing terminal cannot establish no send.
If a send could have occurred, reconcile only the original. Never repeat stop,
switch, start, resume, dispatch or release because a response is late. Check
the interval after accepted resume and before the writer permit separately.
After handback the observer uses the selected runtime's current owner binding.
It cannot require a retired installer holder to remain alive.

For qualification, delay the actual response across the previous age cutoff.
Test unchanged state through admission, then change an activity field and
verify refusal with the exact reason and zero sends. Lose a reply and verify
that observation resolves the same original without another effect. Check
the inverse independently with admission still held. A positive role startup
or authenticated observation alone does not prove writable intake.

Historical evidence for UIF-1348 includes the
[paused group verification](https://windmill.aldous.info/run/01a27936-7128-8fd3-ebd7-1d21b6c30781?workspace=foo),
[first refusal and reconciliation](https://windmill.aldous.info/run/01a2793d-a280-79e9-baf5-ad63dfc94871?workspace=foo)
and [selected artifact comparison](https://windmill.aldous.info/run/01a27940-58f8-110c-6751-b2f19f18447b?workspace=foo).
The first trace proves refusal before the send call. The composite check did
not retain the individual failed field. No historical timestamp or count is a
runtime admission rule.

## UIF-only intake and retained originals, 15 December 2026

[Writable intake at 21:44 AEDT](https://windmill.aldous.info/run/01a2794d-630e-1e54-01ed-03b97adb7278?workspace=foo)
followed a [single authenticated resume](https://windmill.aldous.info/run/01a2794b-b7f4-e29e-ca33-97dcb05a0371?workspace=foo).
The controller accepted the bound response after eleven seconds with all
activity comparisons satisfied. Reconcile that accepted entry on any
subsequent investigation. Do not repeat the original resume.

The [Authority and Source comparison](https://windmill.aldous.info/run/01a2795c-6a8b-c8ed-0b67-79a186bab4dd?workspace=foo)
matched the original attempts, grants, scopes and sources for UIF-1393,
UIF-1394, UIF-1395 and UIF-1382. Those grants had expired. The sole rotation
record referenced UIF-1393 and matched the already selected successor policy
pins. It was expired, with no matching rotation completion or staged successor
pair. A filename alone cannot establish approval, completion or permission
to rotate again. Match the prior heads, immutable policy pins, owner
receipts and active claim state before selecting a maintenance action.

[Receiver readback](https://windmill.aldous.info/run/01a2795e-571a-74cb-d7ee-54ec203ed1fe?workspace=foo)
matched the active Authority state directory. The stopped-Author enrollment
and observer files were absent. The current Linear project comparison found
eleven retained claims with expired leases across Ready and Todo. UIF-1383
depended on UIF-1382 and UIF-1333 on UIF-1349. These are historical
observations only. All five other projects remained paused. No new worker
start, publication, verified destination, exact release, authorized Linear
Done or distinct refill was established.

Before a future cutover, verify the approved Author and Review builds and
walk the supported handoff. Compare the [authenticated claim](https://windmill.aldous.info/run/01a2783d-6951-1598-e0d4-15dfb591a1a1?workspace=foo),
[refusal](https://windmill.aldous.info/run/01a27841-06bd-07cf-b966-78d1358fbfd6?workspace=foo)
and [readback](https://windmill.aldous.info/run/01a2784e-4617-c48e-98d0-70d452aaf755?workspace=foo).
A claim can exist before the first Author opening. Do not require the
opening as its own prerequisite. Record actual provider start separately.
On expiry, identify the original fence and disposition. Only the enrolled
owners can supply the [stopped-Author observations](stopped-author-recovery.md)
for an eligible original or an authenticated terminal for work that started.
Preserve a claim-only or uncertain original. After verified release the
approval custodian and Control must check current source, approved plan and
stage records before ordinary admission. Keep Native responsible for pickup.

## Native evidence and selected predecessor, 15 December 2026

[Native journal comparison](https://windmill.aldous.info/run/01a27962-ca21-8ebc-03bd-1d9f6a6f3993?workspace=foo)
matched UIF-1393 and UIF-1394 to their exact Authority request IDs and
fences twice. Each journal contained only an Author admission. No terminal
original was present. The enrolled journal for UIF-1395 was unavailable.
Admission is insufficient evidence of either provider execution or no launch.
Do not reconstruct a terminal during restoration. An interrupted release must
retain its transition lock through worker completion, then reconcile the
same immutable request before accepting a release notice.

[Predecessor module comparison](https://windmill.aldous.info/run/01a27966-0f47-34ed-5fd7-bf0d51438875?workspace=foo)
matched all 26 measured inverse files. The launcher matched both the active
selection and the coupled plan. [Role comparison](https://windmill.aldous.info/run/01a27966-e0a2-49df-54b4-63c31b4e42d4?workspace=foo)
matched the nine service invocations, unit mappings and 28 referenced
launcher or profile arguments covered by the plan. Recompute affected pins
in a distinct paired release. Never reuse the accepted operation as a new
switch or overwrite the live manifest. Import checks alone cannot qualify
owner enrollment, startup, rollback or delivery.

On a quiet connection, distinguish connection establishment, sending and
waiting for a response. Preserve the same authenticated observation across
idle checks. In provider discovery, distinguish cancellation of one reader
from service shutdown. Check the enclosing poller as well as the reader.
A sum of skipped candidates cannot identify which admission check failed.
Correlate an allowlisted outcome to the same request before assigning cause.

### Provider refresh and catalogue cancellation

The [live Native observation](https://windmill.aldous.info/run/01a27967-ea12-5037-7f9d-7b0d65da19f7?workspace=foo)
recorded a refresh timeout at 8,413 ms and catalogue cancellation at
8,414 ms. A later catalogue read completed in 1,776 ms. The installed
events lacked a shared observation ID. The timing is consistent with the
enclosing poller cancelling its reader but cannot establish request identity
or explain an individual skipped issue.

Check both the discovery poller and the catalogue reader for cancellation.
Correlate by observation ID where available. Keep a single outstanding read,
preserve peer, account, freshness and authorization checks, and let actual
reader completion or lifecycle events determine the outcome. Exercise
delayed success, reader cancellation, explicit shutdown and restoration of
the previous package separately. No manual dispatch is part of this check.

## Failed launcher and writable intake, 15 December 2026

On Foo the [original start](https://windmill.aldous.info/run/01a2799a-2922-17cf-de7a-7cf67f48e600?workspace=foo)
exited with status 78 before Native opened its service. The
[installed file comparison](https://windmill.aldous.info/run/01a2799f-6fbb-2abd-5fb7-1c21afa6b7ac?workspace=foo)
found nine stale digests in the Held table even though every Entry digest
matched. The installer then lost its Native identity. For each direction,
exercise the generated launcher's checks against the final filesystem
projection up to the first effect. Compare every pin table and every
overlap, including files retained from the predecessor. Compilation and
an Entry-only comparison missed this failure.

Use the failed-start continuation only for its authenticated original.
Verify the service manager's exact failed invocation, the stopped and
switched originals, the holder, the permanent seal and the absence of any
later start or admission. Keep the original records. Apply the reviewed
launcher, selector, readers, Control, handoff and resume inputs together.
The [detached inverse](https://windmill.aldous.info/run/01a279a1-59de-1b54-6d6e-f07de213c401?workspace=foo)
restored the fenced failed selection. It did not demonstrate runnable
rollback. Compare the accepted parent selector with its retained image
and the current selector with the entered switch or its verified correction.
Do not use the accepted parent's selector as the live one after a switch.

The [repair](https://windmill.aldous.info/run/01a279a9-3745-bcb1-63c6-e9c648f52550?workspace=foo)
installed selector `df401825f4b8481159edc8a87e9834d81febbafebe9c85d25f0045845c2262f3`
on release `9c8de7fec47c162964967445e6be46fc9ed671812195927c3bb305ad5a33c53b`.
The [new Native invocation](https://windmill.aldous.info/run/01a279a9-c6c6-5f26-2dbf-7b6ba665cde7?workspace=foo)
and [fresh paired coverage](https://windmill.aldous.info/run/01a279a9-fcdc-98bf-c3d9-974ac6320c4a?workspace=foo)
preceded a single [resume entry](https://windmill.aldous.info/run/01a279ab-1c9a-fec2-96d1-7d00fdbb4dbe?workspace=foo).
Use the enrolled Native UID for the Native journal and the controller's
separate custody checks for admission and handback. Two busy ticks occurred
before handback. Reconcile by the exact terminal, permit and
[intake receipt](https://windmill.aldous.info/run/01a279ac-ae7a-0970-5d8d-14777ed1be04?workspace=foo).
The [readback](https://windmill.aldous.info/run/01a279ad-36e1-4b09-82ad-6d62c501b0c9?workspace=foo)
verified UIF alone open and the same reservations, journals and replay fences.

A scan can fetch many issues and examine only part of the rotating list.
Check the cursor, eligibility, dispatch, task registration and actual worker
start separately. The [Source approval check](https://windmill.aldous.info/run/01a279ad-d445-4a61-2fad-89057f0b81f8?workspace=foo)
and the [same-fence completion check](https://windmill.aldous.info/run/01a279b0-19e0-75b0-f68b-138ccc8f59cc?workspace=foo)
found expired grants and held originals. A prior generation's completion
cannot settle a receiver. For a pre-Author stop, follow the
[enrolled owner procedure](stopped-author-recovery.md). For fresh work use
[the ordinary approval route](native-delivery-binding.md). A count of
skipped issues cannot prove a particular refusal. An isolated empty reply
requires correlation to the peer's terminal record before assigning cause.

## Reopening after handback

On 16 December 2026 the [controller census](https://windmill.aldous.info/run/01a27c74-097e-8259-5075-754ecc54f608?workspace=foo)
showed a live process with seven sockets and only six serving threads. The
Native request was waiting for a guard read. Check both ends of a queued
connection, the actual handler and the worker stack before attributing a
write. If a helper enters or exits during a sample, wait for its authenticated
exit and resample the complete state. Never infer an outcome from elapsed
time, empty queues or the absence of a reply.

The [first paired attempt](https://windmill.aldous.info/run/01a27c8c-f392-b747-49c6-e9ac729ab8b8?workspace=foo)
refused both Probe starts with `foo_writer_busy`. Probe verifies the seal
using a shared lock before opening its service socket. Exercise that exact
startup path in both directions. Retain installer custody and the pause
throughout placement and startup. Finish and verify the exclusive placement
phase before the Probe reader takes its shared lock. The separate
[rollback completion](https://windmill.aldous.info/run/01a27c90-ee75-2239-6471-9ed89cd42b48?workspace=foo)
verified the three running owners. [Effective selection](https://windmill.aldous.info/run/01a27c9e-5fe3-c4da-15c3-c3d9f1818864?workspace=foo)
also includes a separately selected observer launcher and its import tree.

The [fresh paired Accounting receipt](https://windmill.aldous.info/run/01a27c98-9b69-b6b6-f138-67a1c00315d5?workspace=foo)
established coverage for Native and Probe. All six projects remained paused.
The [Native traceback](https://windmill.aldous.info/run/01a27c9d-6ef6-75b7-9775-236ddd45d0cf?workspace=foo)
shows that the ordinary resume request reached the manager guard and failed
before the pause mutation. The successor reader required UIF to be open
already. The receiver closed the connection, so the caller reported an empty
reply. The [original Native terminal](https://windmill.aldous.info/run/01a27c9b-7033-d532-b131-b81de1a9709c?workspace=foo)
belonged to the earlier epoch and had already consumed that cold resume.

When qualifying a maintenance release, start with an admitted successor,
pause it, and exercise reopening from that state. Include a lost reply,
a duplicate refusal and a second maintenance cycle. A cold startup test
alone misses this transition. Keep the prior permit and terminal immutable.
If the enrolled owner lacks a distinct maintenance action, report that
capability gap. Repeating the dashboard request, toggling a pause or
replaying the cold action cannot repair the missing transition.

## Verifying a slow coupled replacement

On 16 December 2026 the [failed relay](https://windmill.aldous.info/run/01a27cda-698e-39e3-90fb-09d0b4fbcdf3?workspace=foo)
reported `foo_isolation_artifact_effective_stale` before transfer. The
verifier in [25eaa1a9](https://github.com/maldous/uif/commit/25eaa1a9bc833b36ab43c392098a594328f7b66a)
read the installed selection, verified 11,933 staged files and then rejected
the earlier read once it was over five seconds old. The package and checkout
also had different rollback readers. Inspect the actual imports in each
direction, including the controller archive, launchers and selected owners.

Read the effective selection before and after full package verification.
Both reads must match the approved direction and come from the current
authenticated reader. Integer timestamps must belong to the individual read
interval, which may last any length. Compare identities, operation, epoch,
custody, journal and replay evidence under the same exclusion. A changed
projection, future stamp or cached observation outside its read interval
requires reconciliation. Use the manager job result and original durable
receipt for start or stop. A timer can prompt another observation. It cannot
decide a transition, authorize another send or replace a missing reply.
Retain owner lease and authorization checks.

When auditing timing, search beyond literal `5` for freshness constants,
millisecond conversions, caller budgets, waits, socket and subprocess
timeouts, and deadline arithmetic. Trace the caller's reaction. Distinguish
a liveness refresh on the same channel from a timeout that drops an
unresolved request. Exercise slow unchanged evidence, owner drift, lost
acknowledgements and duplicate refusal in both directions.

The [predecessor inspection](https://windmill.aldous.info/run/01a27ce4-7a93-76ba-266b-3e0953422f39?workspace=foo)
verified the failed invocation, prior archive, action, journal and empty
transaction before a separately recorded continuation. The
[isolated rehearsal](https://windmill.aldous.info/run/01a27ce3-b4c3-2fb9-cce3-f84b5c67a0af?workspace=foo)
used real staged files and simulated service management and peers.
[Commissioning the relay](https://windmill.aldous.info/run/01a27ce5-2c24-7401-b1a5-55dd05be1c51?workspace=foo)
proves only that the continuation was accepted. Verify the live selector,
paired coverage and preserved claims before reporting intake. Record actual
automatic pickup, delivery, release, refill and Linear Done separately.

### Reconcile a held-read EOF before replacing a controller

At 14:31 AEDT on 16 December 2026 the [retained refusal](https://windmill.aldous.info/run/01a27ce8-6b4a-114b-f1d2-b5f282254444?workspace=foo)
showed zero bytes received by the installer from Probe. Probe logged a nested
`foo_held_transport_unresolved`. A nearby Native refusal had no shared
request identifier. Timing alone cannot join the two. Read the protected
[transaction and custody records](https://windmill.aldous.info/run/01a27cec-2d90-c601-a7f2-8b3df19bb392?workspace=foo)
first. Preserve the intent, refusal, lock holder and writer. Never issue an
entered action again to obtain better logs.

Trace a canonical request by its SHA-256 at sender and receiver. Within
Probe, join each child request to the authenticated enclosing request via
`parent`. Keep the distinct Native and Accounting operations separate.
Missing or malformed input may have no authenticated identifier. A quiet
socket prompts peer verification on the same connection. Log that as
`reader_refresh`. Verify peer credentials again while the descriptor is
still open. Exercise the real Unix socket and `SO_PEERCRED` in tests.
An empty reply leaves the request unresolved. A successful local response
construction still requires verification at the caller.

For an authorised direct observation, check every participant's listener
and connected queues, including Feed, Accounting and the Authority child.
Read complete owner membership and active stacks under the current exclusion.
A Feed waiting for Accounting to acknowledge ingest is busy. Its idle
stream selector, both Accounting accept loops, Authority server polls and
the pinned child wait state must be distinguished from work in progress.
Discard a busy sample and obtain a complete new one. Check for active frames
before opening source files, then verify the complete expected stack and
source hashes. Never accept a partial match. Bracket Native activity with
these observations and repeat the claim, reservation, journal and replay
checks. Record the Accounting gap explicitly. A switch still needs fresh
paired coverage from the successor before admission. A quiet queue alone
cannot rule out a detached write.

The [owner samples](https://windmill.aldous.info/run/01a27cf8-9654-f943-d41b-5857e3cf7dc8?workspace=foo)
and [queue observation](https://windmill.aldous.info/run/01a27d00-1867-7e29-d833-40f3c83b2d69?workspace=foo)
are scoped to the predecessor. Bind operational pins to the particular
protected operation. Never reuse them as defaults for another installation.
