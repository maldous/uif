# Architecture

One user service polls [Linear GraphQL](https://linear.app/developers/graphql). SQLite stores the activation boundary, excluded UUIDs, active operation checkpoints, write intents and acceptance evidence. Linear remains authoritative. No webhook endpoint, manual release state, second intake database, model gateway or publishing daemon is required.

## Admission and recovery

Enrollment resolves the configured workspace, team, project, authorized creators, viewer and workflow names. Activation records a generation, a server-time cutoff rounded forward to a whole second, visible pre-existing UUIDs and a cursor. Creation-time scans overlap and periodically return to the cutoff. A changed title, display key, project, status or update time cannot qualify an old record. Snapshot and incremental reads use bounded pages. A scan advances its cursor only in the same transaction as the operation references it discovered.

The coordinator defaults to standby. It retains journal custody and keeps authorized Operations observers available without polling, dispatching or making delivery writes. Enable intake only after verification and an explicit owner decision.

The separately authorized [monitored startup](operating-procedure.md#monitored-startup)
opens observation on a running invocation with admission fenced. The owner
selects a bounded set of fresh issue UUIDs. Expiry and withdrawal stop new
effects. An explicit continuation can resume only original operation pairs
admitted under a prior monitored window. It leaves the intake cursor and
portfolio scan unchanged. On the same invocation a separately authorized
fresh batch requires new witnesses after the prior expiry. It cannot take
over earlier operations. Ordinary enabled delivery uses the same journal,
worker pool and submission guards without a per-issue release file.

With intake enabled, the coordinator reads current identity, authorship, assignment, delegation, terminal disposition, labels, dependencies and project by UUID. It associates only an unambiguous projectless request. Other portfolios stay outside execution. An existing owner, unresolved blocker or hold prevents execution. Native updates use a fresh optimistic comparison. Linear does not provide an atomic ownership lease here. Confirm exclusive delivery custody before activation.

Each scan orders newly discovered issues by native priority, then creation
time and UUID. Unranked issues follow ranked issues discovered in that scan.
The scheduler retains the rotating order of already journaled operations and
applies current ownership, dependency and hold checks before allocating a lane.

One local lock protects the state directory. Before writing externally the coordinator persists the operation and intent. After interruption it queries the same destination. Never resubmit an unresolved non-idempotent operation. Confirmed state survives interruption. A cancellation stops further writes and retains original evidence. New issues can proceed independently of held records.

Linear reports resulting issue values. A native history actor cannot identify
which of several clients of the same account changed the issue. A viewer in
the human creator set therefore disables delivery, including continuation.
Fenced observation remains available. Separate account IDs rule out this
collision. The workspace and runtime owners must still verify exclusive
control of the transition writer before enabling delivery.

A [dedicated app grant](operating-procedure.md#dedicated-app-writer-and-existing-journal)
keeps its rotating state in private runtime custody. A stopped writer change
updates the existing activation key and appends its bound receipt in one
SQLite transaction. The generation, intake boundary, cursor and historical
actors stay unchanged. A comment must match the reserved UUID, issue, body
and enrolled author, with neither a bot nor an on-behalf-of attribution.
An ambiguous native result retains its original intent for reconciliation.

The coordinator checks native creation and paginated issue history before
starting work. Visible imports, restoration, earlier execution and moves
from another team or project prevent fresh admission. Missing origin evidence
still requires owner verification. A template's dependency prompt supplies
no authority and asserts no blocker by itself.

The optional `lane_retirement` event marks collection of a terminal lane after
pending builds drain. A closed window, shutdown or logging failure can delay
or omit it. Measure actual refill separately from lane count, terminal state
and destination acceptance.

The first owned stage atomically reserves a digest of workspace, enrolled
project, repository, title and description. An exact overlapping request
keeps its own UUID and stays at intake while the original progresses. A
confirmed cancellation with no published work or unresolved inference
releases the reservation. A later recurrence can run after verified
completion in a different batch. Review equivalent outcomes with different
wording and older operations without digests against the authoritative
systems before commissioning. The coordinator does no fuzzy matching.

## Trust and acceptance

The enrolled provider receives approved public scope and selected file contents. Tools can propose text edits inside an isolated anonymous clone. The model cannot call Git, Linear, the publisher, the shell or service controls. Candidate checks use a read-only checkout, separate namespaces, temporary storage and an empty credential environment. Publication uses the exact tested tree and separate authentication.

The publisher binds the head, base, GitHub repository, App, rulesets, check provenance, workflow blob, run, review threads and merge parents. The GitHub source contract requires a merged tree and confirmed integration ancestry. Other contracts require a verified installation, consumer or external destination. Missing proof keeps the issue In Review. The service records an evidence comment and reads it back before setting Done. A failed settlement preserves the original delivery.

## One coordinator across enrolled projects

The [route configuration](operating-procedure.md#project-and-inference-routes)
adds destinations to the existing team scan. Each row binds an immutable
project to one public repository under the same GitHub account. A project
with several destinations needs one unambiguous repository declaration.
The first observed project, creation time and selected repository stay
with the operation through rebuilds, readback and settlement. Earlier
operations retain the primary binding. A project failure stays with its
work. Losing the shared team or writer identity stops all new effects.

The account, installation, grant and workflow rules remain independently
verified. The publisher asks for a token scoped to one repository at a
time. Each repository serializes its own merges. Only the primary route
can own the coordinator's service destination. The same journal, build
pool, admission limit and billing controls cover the entire workload.
The seven-project [observation roster](white-room/README.md) remains
independent of the delivery configuration.

Before the owner commits a route, the coordinator matches the protected
branch tip, active workflow identities and source blobs, and the fixed
qualification inputs. It reads a temporary Git tree without checking out or
running project code. The actual build checks the selected inputs again
against the current base and runs them in isolation against the candidate.
For a repository with its own approved Actions checks, the publisher pins
the effective rules, all required contexts and distinct engineering and
security producers. If a push and pull request supply the same context,
both must succeed and only the verified pull request supplies merge evidence.

On monitored startup, the local sampler observes the same invocation as
the deployment witness. An opening needs one coherent current pair and
the owner's independent two-observation receipt. Rolling authority keeps
checking the current destination while the two files refresh separately.
Ordinary operation has no dependency on the optional dashboard.

## Operating limits

The primary adapter covers public text and Python changes with a bounded edit and review loop. Additional source routes limit edits and disclosure to approved files and bind the applicable checks to their reviewed inputs. Toolchain, product coverage and destination evidence need separate qualification for each route. The only implemented inference account type is OpenRouter Free. Multiple clients of one account share its allowance. No paid fallback or local inference is enabled. Protected workflow changes require the existing trusted bootstrap path. See the [operating procedure](operating-procedure.md) for outstanding installation and recovery checks.

## Bounded work and restart

The coordinator shares 64 operation slots across delivery stages. Each operation has one writer. Independent operations can occupy all 64 slots at any stage. Intake continues while builds and publication run. Changes to the shared integration branch and service release pointer remain exclusive. The task limit includes coordinator threads, builds and their child processes. Host headroom, account allowance, rate limits and project holds still constrain useful concurrency.

Each build receives an operation snapshot, reads current public source, prepares a candidate and records build evidence. The operation owner checks the original receipt and rechecks the live issue before consuming a result. A completed build is indexed by operation, attempt and scope in the original journal. Restart reuses that result, subject to the publication checks. An incomplete attempt leaves its checkout in place and the next attempt uses a new directory. Unresolved provider accounting holds further inference for the affected operation. When another inference request is authorized, it must prove a fresh zero-price route and recheck the shared allowance.

The GitHub publisher distinguishes a prepared intent from a possible submission. The final guard records the submission boundary after validating live authority. A crash before that boundary permits the same prepared intent to proceed after new checks. Past that boundary, reconcile the original remote result. Only the same exact-head conditional merge may be retried on its original PR. An uncertain tracker write remains held for readback.

To exercise all 64 slots with isolated tracker, publisher and provider fixtures, run `UIF_TEST_FULL_CAPACITY=1 PYTHONPATH=src python3 -m unittest discover -s tests -p test_parallel.py`. Routine nested checks use four simultaneous operations so a busy host does not launch a full load test inside every build. The test setting does not change service capacity.

## Review continuity and final authority

Before model review, the coordinator saves a private check result, scoped candidate content and original input identity outside the disposable checkout. If review capacity disappears, the next attempt restores only on the same operation, task, scope, published ancestry and base. It rechecks the entire reconstructed tree in a fresh checkout. Changed input, stale evidence, unsafe file custody or failed checks cannot authorize publication. Checkpoints can include public source and bounded review feedback. Keep them in the protected state directory, never in logs. The reviewer receives measured file facts, including trailing newline counts.

A previous submission may complete after cancellation, ownership change, an active dependency or a scope hold. Reconcile its original GitHub result independently from authority to continue. Suppress new writes while authority is missing. Stop requests revoke further scheduling and submission. An already sent request may still need readback.

The publisher verifies workflow, repository, pull request, base and head provenance. Conflicting associations fail closed. It records the final check identities, renews the tracker enrollment check and rereads the protected GitHub target at the transport boundary. GitHub compares the expected head atomically. A last-moment change to a PR target remains possible between the final read and submission. Strict branch controls, a single writer, exact merge-parent checks and destination readback are required. A mismatched merge must remain unresolved.

A cleared review is also checkpointed. After interruption, reconstruct and check its exact tree before committing, even without model availability. Unresolved findings at the correction limit hold the same input before another clone or provider request. Every explicitly required edit must appear in the checked change set. A reference, excluded file, unsupported destination or unverified combination of destinations cannot be counted as completion.

## Interrupted requests and release switches

Linear writes use the same prepared and submitted distinction as publication. The trusted client finishes enrollment, issue, transition and request checks before the journal records the submission boundary. On restart, a prepared write still needs live authorization. Once a write might have reached Linear, reconcile the original issue or exact evidence comment. Older intents without a prepared flag are treated as possible submissions.

For project and workflow updates, save the verified mutation response
before a separate issue read. Match issue, team and exact target. For Done
also match the native completion time and one original history entry from
In Review to Done by the enrolled viewer. Reopening, a different actor
or ambiguous history prevents attribution. A missing response leaves the
effect uncertain even when a later read shows the requested state. Evidence
comments have their own original UUID and can be reconciled after reply loss.

Each new delivery inference intent records its local request ID in the existing operation and the rolling log in one transaction. An unmatched intent or unknown accounting stays with the original operation after log rollover. Correlated terminal evidence can settle that request. Aggregate quota changes establish neither receipt nor usage for the original. While accounting remains unknown, further inference on the affected operation stays held. A compatible cleared review can still resume deterministic work, and unrelated operations use their own admission checks. Before upgrading from a release that recorded intents only in the rolling log, reconcile retained predecessors with their existing owner. Preserve any unresolved older request under its existing hold.

A release switch saves the prior and desired releases and the existing rollback target before replacing links. A failed filesystem sync may leave a replaced link visible. Recovery verifies both artifacts, the original target, the live integration base and the exact link pair before finishing a partially completed switch. If both links already match, it retries the directory sync without repackaging. The running successor must still pass the normal service acceptance checks.

Check the loaded unit before every pointer change and handoff. Preserve
the latest service startup, its first successful coordinator poll and the
most recent coordinator poll (including a failure) at
their original sequences alongside the newest 10,000 journal events.
The deployment observer checks both rows. Current health still requires
fresh evidence. A later startup retires these retention exceptions.
Missing older events stay visible as history gaps.
