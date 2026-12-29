# Operations controls and recovery

[Unattended delivery](../operating-procedure.md#unattended-delivery) runs independently of Morgan and the dashboard. Administrative drafts and confirmations are optional interventions outside the delivery loop. Never wait for them to advance eligible work.

The read-only deployment returns typed previews without retaining their contents or returning a confirmation token. The browser can display the exact proposed fields, current revision and consequences. Creating a native issue may make it eligible on the next coordinator scan. Preview, confirmation and coordinator execution are separate boundaries.

## Confirmations and audit

A future commissioned deployment can use `Controls` from an authenticated administrator's human browser session. The calling transport enforces the administrator role, human-session identity and CSRF protection. A preparation stores only a hash of the confirmation token. The token is valid for five minutes, applies to the exact actor, target revision and confirmation endpoint, and can be used once. Confirmation atomically records a durable pending intent. The audit output shows bounded administrative events and their original IDs. The private SQLite store retains the underlying confirmed proposal and excludes it from audit responses. Keep the store in the original user's private operations directory.

The existing owner must explicitly instantiate `CoordinatorControls` with a `CoordinatorExecutor` and call it on the owner path. The default is disabled. The executor's authorization callback checks current actor grants, revision and target before preflight and again before submission. A preview without a verified target stays held if an executor is later commissioned. Write callbacks call the supplied submission boundary immediately before the original effect. Each call to `drain()` considers at most one pending intent. A crash or ambiguous result after the boundary requires `reconcile(original_id)`. Its callback uses read-only access and the same source and destination identities. An uncertain command always stays on its original receipt for reconciliation.

## Native issue creation

The owner-supplied target resolver maps the verified browser actor and selected project to the active Linear enrollment, creator, generation and cutoff. `LinearComposer.preview` checks the live native identity, team, project and selected resources. Parents and labels use canonical native IDs. The preview includes the complete native mutation input. The composer checks it again before submitting with the durable intent UUID as Linear's issue ID. It reads that UUID before any submission and checks the original issue's creation, creator and project association afterward. Open proposals detect the same native request across project names, UUIDs and label ordering. Readback continues through the original project UUID if the project is renamed. Creation, delivery admission and completion have separate evidence.

Linear provides blocker relations through a separate mutation. The commissioned composer refuses proposals that require blockers because an issue could become eligible before its dependencies exist. The read-only preview can display such a draft. See the [Linear GraphQL schema](https://github.com/linear/linear/blob/master/packages/sdk/src/schema.graphql).

## Delivery controls

Drain closes new admission and permits accepted work to finish. Pause closes scheduling and further submissions while keeping effect custody. Resumption, including changing a paused coordinator to drain mode, requires fresh authority and resolved effects. Restart or shutdown requires a completed drain, verified current writer and an exact predecessor handoff. Settlement requires readback of predecessor exit and, for restart, a distinct ready successor with the same release and generation. Successor admission stays closed until separately reauthorized. The lifecycle adapter uses the coordinator's established custody and readback paths.

Repair uses the original operation, issue, attempt, generation and stage and requires positive evidence that the selected step is unsent. Reconciliation reads the original destination even when new mutations are held. The diagnostics adapter supplies an in-memory monotonic window for the owner's approved diagnostic event path. It expires after the selected interval of up to 60 minutes. A duration of zero closes it immediately.

## Local recovery

As a separately authorized on-demand procedure, the original nonprivileged OS owner can run `python -m uif.ops_recovery status` from the selected installation environment. This reads the fixed local user unit, installed artifact and original activation journal. An authorized owner can supply a private JSON proof with `operation` and `authority` identifiers and a `predecessor` object containing that exact observation. The existing owner or authorized reviewer must approve the exact recovery before the command runs. The authority identifier records where that approval is held. A label in a private proof file does not establish approval.

`python -m uif.ops_recovery recover --proof /absolute/private/proof.json --apply` rechecks the original target, absence of a conflicting writer and the unchanged stopped unit. It distinguishes a prepared or known-unsent request from a possible submission. The CLI records possible submission immediately before one start request to the local user systemd manager, then retains the returned job. Readback requires evidence associating that job with the exact current invocation, followed by startup and a successful intake poll under the same release and generation.

If the original job or its association cannot be observed, the outcome stays uncertain even if a healthy coordinator appears. Use `python -m uif.ops_recovery reconcile OPERATION` for readback of the original operation. A known-unsent record can be retried with the same proof after the predecessor and custody checks pass again. The original journal and unresolved delivery effects stay in their existing custody.
