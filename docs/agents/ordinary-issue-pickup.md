# Ordinary issue pickup and refill

Use the current protected project roster and the existing native scheduler.
Project configuration, active polling, issue eligibility, grant, shared claim
and provider dispatch are separate states. A Linear status alone proves none
of the latter four. A prior proof issue is not a current assignment.

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| Project configured but not live for this actor | Keep the project paused in the selected workflow and exclude it from the owner's enabled provisioning roots. | Visible configuration, no worker start or other effects. | Effective roster, selected revision and paused-owner no-effect test. |
| Current eligible ordinary issue with no assignment | Use the existing Control owner and native workspace custodian. Verify exact current source, enrolled project, issue scope, enabled private root and reconstruction. Prepare and place the approved checkout without replacement. The existing grant caller obtains one authenticated no-write grant and the owner atomically publishes its matching ordinary assignment and plan. | Nothing enters dispatch until the grant receipt and protected record match. Missing scope, stale source or an unverified owner action is an issue-specific hold. | Bound source and scope, workspace device/inode and checkout pins, exact original grant and immutable assignment digest. |
| Current protected ordinary record admitted to the native queue | The ordinary scheduler reads it with the mounted project and authority identity and uses the existing claim CAS. | The first claim succeeds only for the exact granted role, attempt and source with the current grant digest. A replaced grant or foreign claim does not send. | Shared claim original and attempt; verified provider intent under the granted subscription route. |
| Grant or claim reply uncertain | Observe the same retained original; never change the attempt or use an old release as a substitute. | Resume only from verified original outcome; unrelated eligible issues may continue. | Same request fingerprint and receipt, or explicit held disposition. |
| Turn completes | Retain the exact result; use the existing independent Control completion and publication policy. Verify a durable settlement and exact release, then let the normal scheduler discover the next eligible issue. | No tracker mutation or code publication is implied by the read-only pilot. | Accepted current result, terminal native record, matching authority release receipt and distinct next pickup. |
| Morgan wake or intake unverified | Reuse the existing hosted owner-start and exact-history observation interfaces on the already enrolled Morgan session. Do not substitute a Foo-local timer or a new worker for an unverified hosted binding. | Keep supported work independent of Foo while honoring the same claim. Leave an explicitly missing platform port or scheduled occurrence unproven. | Authenticated hosted occurrence with one stable dispatch ID, target/session, actual original observation and current project claim. |

See [protected project polling](../windmill/protected-project-polling.md) for
operator packaging. Only the actual selected release, authenticated owner
invocations and same-original readbacks demonstrate production operation. A
source implementation or green fixture isn't proof that those ports are
installed. Use the existing review, release and authority controls; this
document creates no approval or queue.

The [machine-readable transition catalogue](ordinary-issue-pickup.state.json)
indexes each known transition, its fixture (where applicable), and the actual
live receipt still needed for operational proof. In particular, a read-only
investigation does not exercise ordinary code-authoring or the independently
granted GitHub publication path, and a one-shot conversational continuation
does not exercise the enrolled recurring Morgan wake. Keep those gaps
explicit rather than inheriting proof from a different workflow.

### Startup and recovery: apply the existing white-room contract

On fresh startup (including activation of a replacement release), restart,
quota restoration, reassignment or interruption recovery, follow the
[white-room startup and recovery contract](../white-room/startup-and-recovery.md)
and its [reconstruction guidance](../white-room/README.md). For ordinary
polls on an unchanged, already reconciled runtime, use the ordinary loop;
do not rerun the white room on every poll or introduce another approval.

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| Stokowski starts or recovers on Foo | Reconcile accepted release and rollback identity, effective manager selection, launcher, mounted roster/workflow and enabled-project policy; check private workspace, ledger, listener and owner-action bindings. Recover existing claims and operations from their originals before resuming. | Resume only work authorized for the reconciled selection. Record scoped drift or uncertainty without replay or widening the enabled set. | Actual installed revision, effective manager and mount readback, retained originals and independent native poll evidence for each enabled project. |
| Morgan starts, is replaced or recovers in its hosted environment | Reconstruct from current GitHub, Linear and compatible protected checkpoints. Verify the existing durable target, managed roster, hosted submit/observe binding and shared claim authority in that environment. Do not borrow Foo state or credentials. | Resume supported work under the current ownership epoch; retain an explicit hold if a dependency or original remains uncertain. | Same-target hosted occurrence and original run receipt, current authority/claim readback and current roster. A diagnostic message or Foo health reading does not prove this path. |

For either destination, record the expected revision or binding, the actual
readback, and whether the check passed, failed, is blocked, or remains unknown.
A mismatch holds only affected work under the existing policy. Correct drift
through the existing authorized release or reconciliation path and verify the
actual destination again. Do not equate documentation, source tests, or a
running service with an installed and configured workflow.

### Diagnose before calling the next action

- **Fresh no-write turn:** Prove first entry from an issue with no retained
  state marker. A public stage announcement or tracker status mutation is not
  authorized under a no-write grant. Retain local progress instead; never
  tell a caller that a public write succeeded when none occurred. A fixture
  that preloads an announcement or replaces the worker won't exercise this.
- **Cold ordinary release:** A matching pathname is insufficient after a
  restart. Check the commissioned private device/inode and exact claim,
  issue, scope, attempt and terminal completion before releasing. A
  replacement stays held even if it copied the old journal bytes.
- **Source versus installed owner ports:** Rendering helpers or owner classes
  do not mount a production action. Verify the selected workflow and policy,
  the callable workspace and grant mounts, and a distinct authorized
  reviewer. Exercise them through a real eligible event, not independent
  hand-made calls presented as one autonomous run. Check the actual package
  command, not just its imported renderer.
- **New blocker issue:** Reuse the current issue if its accountable owner and
  scope cover the repair. For a genuinely separate blocker, reconcile by
  original identity before creating a linked issue through the existing
  authorized tracker writer. Never duplicate on an uncertain response or
  treat creation as readiness, grant or claim.

Treat these as context-specific recovery and evidence requirements. Apply
them to every current project/role that uses the same transition, not just
the issue that exposed the defect.
