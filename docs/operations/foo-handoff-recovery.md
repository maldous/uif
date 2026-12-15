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
