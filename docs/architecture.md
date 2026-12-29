# Architecture

One user service polls [Linear GraphQL](https://linear.app/developers/graphql). SQLite stores the activation boundary, excluded UUIDs, active operation checkpoints, write intents and acceptance evidence. Linear remains authoritative. No webhook endpoint, manual release state, second intake database, model gateway or publishing daemon is required.

## Admission and recovery

Enrollment resolves the configured workspace, team, project, authorized creators, viewer and workflow names. Activation records a generation, a server-time cutoff rounded forward to a whole second, visible pre-existing UUIDs and a cursor. Creation-time scans overlap and periodically return to the cutoff. A changed title, display key, project, status or update time cannot qualify an old record. Snapshot and incremental reads use bounded pages. A scan advances its cursor only in the same transaction as the operation references it discovered.

The coordinator defaults to standby. It retains journal custody and keeps authorized Operations observers available without polling, dispatching or making delivery writes. Enable intake only after verification and an explicit owner decision.

With intake enabled, the coordinator reads current identity, authorship, assignment, delegation, terminal disposition, labels, dependencies and project by UUID. It associates only an unambiguous projectless request. Other portfolios stay outside execution. An existing owner, unresolved blocker or hold prevents execution. Native updates use a fresh optimistic comparison. Linear does not provide an atomic ownership lease here. Confirm exclusive delivery custody before activation.

One local lock protects the state directory. Before writing externally the coordinator persists the operation and intent. After interruption it queries the same destination. Never resubmit an unresolved non-idempotent operation. Confirmed state survives interruption. A cancellation stops further writes and retains original evidence. New issues can proceed independently of held records.

## Trust and acceptance

The enrolled provider receives approved public scope and selected file contents. Tools can propose text edits inside an isolated anonymous clone. The model cannot call Git, Linear, the publisher, the shell or service controls. Candidate checks use a read-only checkout, separate namespaces, temporary storage and an empty credential environment. Publication uses the exact tested tree and separate authentication.

The publisher binds the head, base, GitHub repository, App, rulesets, check provenance, workflow blob, run, review threads and merge parents. The GitHub source contract requires a merged tree and confirmed integration ancestry. Other contracts require a verified installation, consumer or external destination. Missing proof keeps the issue In Review. The service records an evidence comment and reads it back before setting Done. A failed settlement preserves the original delivery.

## Operating limits

The current adapter covers public text and Python changes with a bounded edit and review loop. The only implemented inference account type is OpenRouter Free. Multiple clients of one account share its allowance. No paid fallback or local inference is enabled. Protected workflow changes require the existing trusted bootstrap path. See the [operating procedure](operating-procedure.md) for outstanding installation and recovery checks.

## Bounded work and restart

The coordinator shares 64 operation slots across delivery stages. Each operation has one writer. Independent operations can occupy all 64 slots at any stage. Intake continues while builds and publication run. Changes to the shared integration branch and service release pointer remain exclusive. The task limit includes coordinator threads, builds and their child processes. Host headroom, account allowance, rate limits and project holds still constrain useful concurrency.

Each build receives an operation snapshot, reads current public source, prepares a candidate and records build evidence. The operation owner checks the original receipt and rechecks the live issue before consuming a result. A completed build is indexed by operation, attempt and scope in the original journal. Restart reuses that result, subject to the publication checks. An incomplete attempt leaves its checkout in place and the next attempt uses a new directory. A missing inference response records an unknown usage outcome and stops that request. The next attempt must prove a fresh zero-price route and recheck the shared allowance.

The GitHub publisher distinguishes a prepared intent from a possible submission. The final guard records the submission boundary after validating live authority. A crash before that boundary permits the same prepared intent to proceed after new checks. Past that boundary, reconcile the original remote result. Only the same exact-head conditional merge may be retried on its original PR. An uncertain tracker write remains held for readback.

To exercise all 64 slots with isolated tracker, publisher and provider fixtures, run `UIF_TEST_FULL_CAPACITY=1 PYTHONPATH=src python3 -m unittest discover -s tests -p test_parallel.py`. Routine nested checks use four simultaneous operations so a busy host does not launch a full load test inside every build. The test setting does not change service capacity.

## Review continuity and final authority

Before model review, the coordinator saves a private check result, scoped candidate content and original input identity outside the disposable checkout. If review capacity disappears, the next attempt restores only on the same operation, task, scope, published ancestry and base. It rechecks the entire reconstructed tree in a fresh checkout. Changed input, stale evidence, unsafe file custody or failed checks cannot authorize publication. Checkpoints can include public source and bounded review feedback. Keep them in the protected state directory, never in logs. The reviewer receives measured file facts, including trailing newline counts.

A previous submission may complete after cancellation, ownership change, an active dependency or a scope hold. Reconcile its original GitHub result independently from authority to continue. Suppress new writes while authority is missing. Stop requests revoke further scheduling and submission. An already sent request may still need readback.

The publisher verifies workflow, repository, pull request, base and head provenance. Conflicting associations fail closed. It records the final check identities, renews the tracker enrollment check and rereads the protected GitHub target at the transport boundary. GitHub compares the expected head atomically. A last-moment change to a PR target remains possible between the final read and submission. Strict branch controls, a single writer, exact merge-parent checks and destination readback are required. A mismatched merge must remain unresolved.

A cleared review is also checkpointed. After interruption, reconstruct and check its exact tree before committing, even without model availability. Unresolved findings at the correction limit hold the same input before another clone or provider request. Every explicitly required edit must appear in the checked change set. A reference, excluded file, unsupported destination or unverified combination of destinations cannot be counted as completion.

## Interrupted requests and release switches

Linear writes use the same prepared and submitted distinction as publication. The trusted client finishes enrollment, issue, transition and request checks before the journal records the submission boundary. On restart, a prepared write still needs live authorization. Once a write might have reached Linear, reconcile the original issue or exact evidence comment. Older intents without a prepared flag are treated as possible submissions.

For model calls, a local request ID connects the intent to the observed outcome in the operation log. If the process stops with only an intent, provider receipt and usage are unknown. Eligibility must be checked again before any further inference. The local ID gives no authority to infer consumption or receipt from an aggregate quota change.

A release switch saves the prior and desired releases and the existing rollback target before replacing links. A failed filesystem sync may leave a replaced link visible. Recovery verifies both artifacts, the original target, the live integration base and the exact link pair before finishing a partially completed switch. If both links already match, it retries the directory sync without repackaging. The running successor must still pass the normal service acceptance checks.
