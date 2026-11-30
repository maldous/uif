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

### Use the right recovery and qualification evidence

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| Selected release baseline matches a retained archive, but a project is missing from the effective roster | Reuse independently matched workflow, prompts, and ledger. For the same target release, resolve the approved project row, custody identity and private root; verify the native and Control owner actions, package/authority pair and resulting selected roster separately. | Matching baseline and authority enrollment prove neither local activation nor that a callable owner action exists. | Exact selected baseline pins, approved roster/root binding, authenticated action readback and effective selected pair. A generic runner is transport, not the missing owner action. |
| Configured project is intentionally paused | Exercise the generated launcher wrapper with the pinned native scheduler and a retained fixture original. Compare with an unwrapped negative control; observe whether startup reaches cleanup or the polling loop. | Disabled project stays visible without entering startup or touching its retained original. | Exact generated entry and native source pins; real scheduler startup with safe leaf sentinels. A mock of the whole owner start cannot prove this. Live proof is separate. |
| Settlement was interrupted across an installation or authority-epoch replacement | Preserve the predecessor's assignment and original, then reconcile through a supported exact-original owner action. Check whether the current reader is actually allowed to see that assignment. | A successor that cannot read it records a scoped hold; it does not copy the record forward, issue a replacement grant, resend, or release it. Independent eligible work may continue under the existing policy. | Predecessor and effective successor identities, exact original assignment and receipt, and supported same-original disposition or explicit hold. A same-installation restart fixture does not prove replacement recovery. |
| A released issue is presented again with changed scope, generation, or receipt bytes | Check the create-only assignment by exact issue ID and read back the original. Use a supported archival or new-generation path only when verified and authorized. | Identical retained bytes can be observed; changed evidence stays held rather than overwriting an original. A different eligible issue can refill normally. | Exact current and retained source, claim and binding; observed hold or independently verified recovery. |
| A qualification fixture changes the grant, epoch, or attempt | Seed the synthetic workspace with the actual fixture claim ID before creating the original. Compare failures against the current base under the same fixture settings. Keep negative custody checks active. | A stale fixture can fail independently of runtime behavior. Report a real baseline failure separately and do not weaken production checks, skip failures, or count them as passed. | Exact tested tree and native pin, matching fixture assignment, isolated failing and corrected result, and a release-once check after a lost reply. |

An offline candidate, independent review, and an authenticated current
publisher are different proofs. Verify the protected resolver and original
operation carrier on the actual repository-specific receiver, plus the
current publisher grant and canonical destination readback. A metadata-only
helper, generic GitHub connector, or publisher for another destination is not
that receiver. For Morgan, recovery through injected callbacks or a one-time
message is not a recurring hosted trigger. Verify the owning principal, stable
occurrence and dispatch identity, exact durable target and original platform run.

### Operate the same service across different issues

- **Mount once, isolate each original.** The installed service owns its
  protected, role-specific journal root and reviewed project-to-workspace
  configuration. Resolve each approved operation in the existing owner
  boundary, and derive its directory from the immutable operation identity
  and scope. The tracker or model cannot supply a trusted directory, grant,
  reviewer decision, or destination. Resolve only the work authorized for
  that phase: do not require a lease to prepare the inputs for its own
  initial grant. A later call for an uncertain result observes the same
  original; it must not ask the queue to choose a replacement. The
  completion observer takes the retained scope, claim original, and attempt
  from the existing authenticated owner selector. It reads an existing journal
  only, uses no live reviewed checkout, and never sends a completion. A
  missing or mismatched original stays held. Another eligible issue uses a
  different journal and the same service installation.
- **Separate scheduler hints from authority.** The optional
  `ordinary_owner_admission` port sees only the typed project, issue UUID and
  scope digest from a fresh ordinary scheduler observation. The mounted owner
  resolves its own exact original and publishes a protected record; return
  values cannot admit a turn. The optional `ordinary_completion_signal`
  notifies a separately mounted completion owner of the exact retained
  result, with an immutable original identity and no workspace bytes,
  paths or credentials. Notification is not review or acceptance. The
  original authenticated completion readback alone permits settlement; an
  unknown notification is not resent. An absent port does not enable any
  new effect.
- **Keep one release record.** Collect the tested source and tree, approved
  roster, archive and authority build, and exact predecessor/rollback original
  from existing evidence. Append effective startup and per-project poll
  observations from the selected runtime. Keep prepared, registered,
  selected and observed facts distinct; do not infer a deployed release
  from test or packaging evidence. This is a readback, not another approval.
- **Explain a quiet queue.** Per enabled project, show the latest successful
  poll, oldest pending original and its exact next safe readback, and last
  distinct pickup. An empty result is meaningful only after a successful
  observation. Keep transient contention, unresolved originals, mismatched
  scope and missing mounts distinct. Do not replay a write, change eligibility
  or extend permissions because a status report is stale or incomplete.

### Follow release evidence from develop to main

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| A reviewed PR is merged into `develop` | Read back the canonical merge commit and verify its tree and ancestry against the qualified candidate. If the tree differs, qualify the actual merged tree. Build candidate artifacts from the exact selected source and record their digests. | Source integrated and possibly built; production has not changed. A wheel or Worker source archive is an input, not an accepted paired release. | Merge and current `develop` readback; exact source/tree, test results and reproducible artifact digests. |
| The release owner is preparing a production promotion to `main` | Resolve the approved project/workspace roster and protected owner actions, bind the exact Foo archive and authority build to the existing paired installer, and preserve the selected predecessor and rollback original. Promote the qualified release, not a moving branch or a rebuilt substitute. | A missing approved owner binding, accepted pair or original is an explicit blocker. Do not guess a workspace, borrow a publisher, or treat the merged baseline as a deployment receipt. | Approved roster and mounts, exact archive pin and locator, authority version, paired registration and predecessor original; after selection, independent installed-runtime readback, per-project polling and real end-to-end receipts. |

A local qualification runner that cannot create a Unix socket does not
demonstrate a product failure or a pass. Preserve the error and run the same
test against the exact tree in the normal qualified environment. Do not
silence the test merely to make a release result green.

### Reuse staged workspace and release inputs

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| Enrolling several projects or preparing another release | Read the current service owner identity, verified per-project roots and effective roster separately. Reuse each suitable private root; create only a missing, expressly authorized root. Keep the selected workspace for an active predecessor and preserve existing issue checkouts. | Workspace custody is established without enabling polling or granting any project. Foo's paused projects must not start; the independently authorized Morgan roster is not derived from Foo's enabled set. | Same-original host readback of ownership, permissions and distinct directories, approved project identity and rendered activation state. Missing approval or a conflicting existing root stays visible. |
| The launcher, roster and authority modules build successfully, but are still detached | Verify the existing launcher preimage, retained ledger and prompt pins, render against exact source, and parse using the pinned native runtime. Separately qualify the authority entry/module closure. Keep tested artifact digests and intended bindings in the existing handoff. | Repeatable staging is not installation. Source hooks and standalone callbacks do not prove the generated launch binds authenticated owners; an authority module archive is not an uploaded or deployed Worker version. | Exact tree, archive and member pins, effective candidate parse, independently observed owner mount and exact authority version when available. |
| The staged candidate has not wired its existing owner actions | Treat the candidate as a staging input, not a ready release. Bind admission and independent completion under their existing authenticated owners and verify the same-original behavior before claiming the paired release is complete. | Preserve the staged inputs and current service. Do not substitute a generic runner, issue a replacement original, or infer unattended delivery from polling. | Exact bound launch composition and protected receipt, accepted paired archive and authority version, then distinct live pickup, completion and refill evidence. |

### Recover from a missing runtime owner binding

Use the [Foo release runbook's owner-action procedure](../windmill/protected-project-polling.md#bind-the-existing-owner-actions) when the staged launcher and archive inputs verify but release ownership does not. Record each required action as **bound**, **unbound**, or **unknown**, with a receipt for that exact candidate. Do not collapse evidence about a retained single-operation grant into evidence that the runtime can call its intake and independent completion owners.

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| Launcher has optional hooks but no verified route, or the only mounted action is a retained one-shot grant | Inspect the effective launch call sites and owner-side action contracts. Identify the first unbound admission, completion or original-observation route. Preserve the exact staged inputs and active predecessor. | A release for unattended operation remains incomplete. A matching historical hash or generic root runner cannot stand in for a reusable owner action. | Exact candidate source/launch digest and role-scoped endpoint/selector readback; record absent or uncertain proof explicitly. |
| The authorized owners provide the exact missing routes | Mount or reuse the existing native workspace and Control action roles, bind both ports in the reviewed launch, and qualify a distinct second original plus same-original observation without resending. Keep result attestation independent of the scheduler. | Continue the existing paired release procedure only from reconciled evidence. Callback replies alone do not admit or settle work. | Owner-side source/artifact, role, installation and original identities; one scoped protected admission and independently authenticated completion receipt, not a synthetic status or a historical grant. |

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
