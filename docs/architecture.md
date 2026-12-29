# Architecture

One user service polls [Linear GraphQL](https://linear.app/developers/graphql). SQLite stores the activation boundary, excluded UUIDs, active operation checkpoints, write intents and acceptance evidence. Linear remains authoritative. No webhook endpoint, manual release state, second intake database, model gateway or publishing daemon is required.

## Admission and recovery

Enrollment resolves the configured workspace, team, project, authorized creators, viewer and workflow names. Activation records a generation, a server-time cutoff rounded forward to a whole second, visible pre-existing UUIDs and a cursor. Creation-time scans overlap and periodically return to the cutoff. A changed title, display key, project, status or update time cannot qualify an old record. Snapshot and incremental reads use bounded pages. A scan advances its cursor only in the same transaction as the operation references it discovered.

The coordinator reads current identity, authorship, assignment, delegation, terminal disposition, labels, dependencies and project by UUID. It associates only an unambiguous projectless request. Other portfolios stay outside execution. An existing owner, unresolved blocker or hold prevents execution. Native updates use a fresh optimistic comparison. Linear does not provide an atomic ownership lease here. Confirm exclusive delivery custody before activation.

One local lock protects the state directory. Before writing externally the coordinator persists the operation and intent. After interruption it queries the same destination. Never resubmit an unresolved non-idempotent operation. Confirmed state survives interruption. A cancellation stops further writes and retains original evidence. New issues can proceed independently of held records.

## Trust and acceptance

The enrolled provider receives approved public scope and selected file contents. Tools can propose text edits inside an isolated anonymous clone. The model cannot call Git, Linear, the publisher, the shell or service controls. Candidate checks use a read-only checkout, separate namespaces, temporary storage and an empty credential environment. Publication uses the exact tested tree and separate authentication.

The publisher binds the head, base, GitHub repository, App, rulesets, check provenance, workflow blob, run, review threads and merge parents. The GitHub source contract requires a merged tree and confirmed integration ancestry. Other contracts require a verified installation, consumer or external destination. Missing proof keeps the issue In Review. The service records an evidence comment and reads it back before setting Done. A failed settlement preserves the original delivery.

## Operating limits

The current adapter covers public text and Python changes with a bounded edit and review loop. The only implemented inference account type is OpenRouter Free. Multiple clients of one account share its allowance. No paid fallback or local inference is enabled. Protected workflow changes require the existing trusted bootstrap path. See the [operating procedure](operating-procedure.md) for outstanding installation and recovery checks.
