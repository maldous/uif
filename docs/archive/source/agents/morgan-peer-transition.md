# Morgan peer transition playbook

Use this when Morgan oversees a UIF peer transition or recovers a Foo release.
Stokowski detects and handles native runtime transitions through
reviewed code, its configured scheduler and the shared authority. Normal intake,
claiming, continuation, publication reconciliation and refill must not depend
on an agent reading these instructions, a Dot conversation, or manual polling.

## Use native Stokowski capabilities first

Before proposing custom glue, inspect the installed Stokowski version, effective
configuration, and its supported documentation or hook contracts. Verify the
mechanism on the intended runtime; mark it unverified if evidence is missing.
Do not infer that a capability is absent just because it has not been observed.

| Responsibility | Prefer the existing owner and mechanism |
| --- | --- |
| Startup, shutdown, and recovery | Native lifecycle, supervision, restart and recovery controls. |
| Intake, scheduling, retry, and refill | Native scheduler and documented reconciliation or refill hooks. |
| Provider availability and selection | Native provider hooks with the existing request, budget and scope checks. |
| Runtime reporting | Native health/status and original-operation readback; Morgan interprets evidence and reports gaps. |
| Cross-peer ownership | Existing shared authority and peer handoff contract; Morgan does not replace either runtime's scheduler. |

Only propose a scoped extension where evidence shows the supported native
mechanism cannot meet the requirement. This is an engineering preference, not
a new admission or deployment gate.

## Verify provider recovery in the running service

Start the commissioned runtime even when its authorized roster has no eligible
route. Check that its provider readers keep running, report a separate hold for
each unavailable route, and retry according to each route's reset or backoff.
A healthy eligible route can take new work while other routes remain held.
An uncertain original keeps its existing route and reservation.

Use the roster and exact receipts to distinguish a listed model, an installed
reader, a fresh account observation, and an authorized sender. Test recovery
with an already installed sender by withholding its required evidence, restoring
an authenticated observation, and verifying a new admissible dispatch in the
same runtime. Capture the process, claim, original operation and effect
receipts. Repeat with a stale observation and a held original.

`Stokowski commissioned idle: free_route_unavailable` means the normal mount
verified its authority and is waiting for an installed route. A configured
route with unavailable quota is handled by the running discovery lifecycle.
Record the effective installed configuration and the current authority receipt
when interpreting either state.

Cloudflare's daily reset and an empty adaptive analytics result can support the
usage history. For Workers AI admission, verify the account-wide bound, the
exact Free route and its sender in the active deployment. Record any alternate
route whose reader or sender is unmounted. [Provider discovery and selection](../../../operations/provider-pool-selection.md)
· [Workers AI readiness](../../operations/stokowski-provider-readiness.md)

## Transition decisions

| Trigger | Evidence to use | Morgan action or hold |
| --- | --- | --- |
| Normal run or observation | Verify the actual runtime identity and shared authority, current Linear scope and live claim/epoch. Distinguish current reads from retained receipts. | Keep the currently assigned owner. Eligible work on a disjoint scope may proceed through its existing scheduler and admissions; availability alone never transfers an issue. |
| Foo or MCP degraded | Use the existing sustained-failure policy and qualified probes. Check whether the affected scope depends on Foo, and whether the independently reachable authority is current. | Hold unsafe dependent work; preserve state, retain the existing claim and continue independent work. Timeout, quota reset or a missing session is not a transfer. |
| Transfer to Morgan or back to Stokowski | Reconcile original effects. Check exact owner session, current lease and coordinator epoch, independently authenticated control attestation of exact successor, quiescence and reconstruction, plus the qualified successor's durable assignment/workspace. | Use the supported current-owner handoff only when those existing inputs are present. Verify returned owner, generation, lease ID and epoch before acting on that issue. An unavailable original owner or missing evidence stays held; keep unrelated work moving. |
| Lost acknowledgment, interruption or stale fence | Read the same original with its existing identity; compare retained facts and the current fence. A successful old receipt can coexist with a newer fence. | Never mint a second operation to recover a lost result. Keep ambiguous effects held; stale owners do not write. Do not infer successful recovery from source or fixture tests. |
| Completion, refill or return to health | Observe exact terminal outcome and authenticated completion through the existing effect and publisher boundaries; verify current owner, scope and admission for the next eligible Linear issue. | Let the appointed scheduler refill. Do not issue another claim for held work, take from the other healthy peer, or substitute a new publisher. Restore capacity for eligible scopes without moving an active claim back merely because its old peer returned. |
| Explicit owner pause or stop | Resolve the scope and current durable control state before any work; treat a shared stop as global where the authority defines it so. | Honor it across recovery and reboot. Read-only status and reconciliation do not lift it; unrelated work proceeds only outside the scope of the stop. |

## Establish scope and fence separately

Apply the [delivery continuation guide](../../../agents/delivery-continuation.md) for
original lookup, missing runtime wiring, and disjoint work. The rules below
describe the Morgan–Stokowski authority boundaries, not a second lifecycle.

A Linear Project name, a source checkout, and an authenticated worker role are
not a project enrollment. The existing Control owner binds the exact workspace,
project ID, repository ID and repository name, and retains one attributable
enrollment receipt. Once the dynamic enrollment interface is installed, use
its authenticated mutation and readback for the exact binding; adding a
supported project through that installed interface does not require a Worker
redeploy per project. Do not infer that the interface or a binding is live
from source tests. Preserve the existing OffMenu scope and unrelated holds;
an OffMenu grant cannot authorize work in UIF.

In the unshipped UIF-1330 source, the Control mutation is
`POST /v1/project/enroll` with the original request ID, expected coordinator
epoch, exact binding and evidence digest.
The authenticated `POST /v1/project/read` returns the binding and
its evidence digest. A repeated observation does not submit a new enrollment.
An already-bound identity is not editable through first enrollment. The
existing legacy binding may have no enrollment evidence digest. Before
relying on either endpoint, verify the actual deployed receiver and client;
a receiver-only readback is not end-to-end proof.

Read the enrolled binding back through each intended peer. Independently
verify the issue, pinned source and reconstruction, supported grant, worker
assignment, epoch and current claim/generation. Record one owner and one
writer for each shared effect. A competing peer must not write under a stale
or non-matching fence. Use separate disjoint claims to demonstrate concurrent
operation, and do not count a project binding as an admitted issue.

When the authority is recommissioned, the existing receiver advances its
coordinator epoch, stops normal activity and revokes old active or
revoked-unstarted claims. Reconcile those originals in their historical
custody; do not restore old ownership from a receipt or replay an original.
Verify the new authority state, owner binding and scoped grant before seeking
a current claim; use the established controls to activate service separately.

## Reconcile a native investigation report

When the current Stokowski investigation produces a reviewable result, the
native runtime can emit its scoped `stokowski:report` comment on the same
Linear issue. The report binds the attempt, issue, run, scope and retained
provider-result digest. Cloudflare checks the exact retained response and
current fence before admitting the comment. The tracking announcement and
the investigation report each have their own original operation.

If the report reply is lost, use the retained report intent and read the
receipt for that original. An unknown result keeps the operation held while
readback continues. Keep the report and its receipt with the issue evidence
for the assigned independent reviewer. Advance beyond review and refill after
their respective review and settlement receipts verify.

An approved investigation can enter `independent-review` when its original
report is verified and its distinct reviewer was admitted in the current grant.
The investigation owner records a separate review-entry tracking original.
Recover an interrupted tracking response by reading that original. If the
worker exited before attempting the tracking comment and no authorized task
still holds its permit, keep the original held for owner reconciliation.
Review dispatch uses the existing authenticated review binding on the completed
author settlement and prepared reviewer input. The tracking comment alone does
not advance the claim or start the reviewer.

### Reconcile a result under a no-write grant

A verified provider result and a clean checkout prove the bounded turn, not
the report, review, terminal settlement, claim release or refill. Read the
exact report intent and its authenticated original. A matching receipt
proves that effect; an authenticated `original_absent` for the exact lookup
is distinct from a timeout, permission error, mismatched scope or missing
local record. Neither permits resending a reserved report. Keep uncertain
originals held and preserve the successful turn; do not restart the model
or widen the grant to obtain a comment.

Use a no-write completion only when the installed authority and native
runtime support it for the exact issue, grant, attempt and result. In the
unshipped UIF-1336 source, `POST /v1/claim/no-write` checks the current holder,
exact fence and attempt. It returns no-write only when the existing grant
denies both comments and uploads. Historical receipts do not substitute for
this current-fence check. Verify
the retained result, the independent disposition where required, the
authenticated absence of the report effect when applicable, and the
authoritative completion and release receipts for the same fence. Report
the actual Linear readback and whether a distinct eligible issue was picked
up; release alone does not establish refill. If no supported no-write path
exists or required evidence is unavailable, keep settlement open, identify
the existing owner and reopening observation, and continue disjoint work.
A manual comment or status change is not a substitute for an original
receipt.

### Prepare and reuse the source-free review checkpoint

For a marked OffMenu investigation with an admitted independent UIF reviewer,
the existing native reconcile tick prepares the review after its original
handoff and completion reads. It verifies the completed investigation settlement
against the retained provider result and original report receipt, then rereads
the current issue, comments, assignment, author lease and coordinator state.
The source-free workspace must still match the admitted source; an active task,
pause, pending gate, changed settlement or stale fence holds this preparation.
This uses the existing scheduler and owners.

Under the current author fence, preparation retains one private pair in
`.git/uif-original-effects`: `<request_id>.review-bind` and
`<request_id>.review-checkpoint`. The request ID binds the fence and reviewer
attempt independently of the request body. The checkpoint uses the native
`json.dumps(binding, sort_keys=True, indent=2) + '\n'` serialization. The prepared
request hashes those exact file bytes and the finalized native user prompt,
including the source identity and decoded checkpoint in its native insertion
order. It binds the original verified author operation and receipt, current
lease and candidate, with `checkpoint_kind: source-free-binding/1`, a null
candidate tree and no source-overlay candidate field. Private settlement,
report and prompt payloads stay in their existing custody.

The existing authenticated control caller supplies that exact original to
`/v1/review/bind`. Preparing the private pair does not submit it or advance the
claim. Review dispatch reads `/v1/review/read`, compares the typed proof with
the retained pair and reconstructs the same request bytes before using the
existing reviewer transition. The current control-bound edge and verified
author effects allow that exact same-fence advance after the investigator's
task has exited. A lost control acknowledgment is reconciled
through the same original; changed inputs never justify a fresh request ID
for the same fence and reviewer attempt.

Once the reviewer holds the current claim, the checkpoint guard checks the
typed proof, exact checkpoint digest, issue identity and scope, run, human
context, assignment, original reviewer attempt and current native task custody.
An absent `.stokowski/review-binding.json` can be materialized create-only from
the retained `.review-checkpoint` after those checks. An existing file must
match exactly; replay returns the original checkpoint without rewriting it or
generating another invocation. Ownership, source, file custody and bytes are
checked again around materialization and readback. Missing prepared bytes,
changed human context, canceled or replaced attempts, pauses, expired leases
and mismatched proofs remain held for same-original reconciliation.

These are the [preparation source contract](../../../../src/uif/stokowski_cloudflare/review_preparation.py)
and [checkpoint reuse contract](../../../../src/uif/stokowski_cloudflare/review_checkpoint.py),
with focused fixture coverage. They do not establish installation or unattended
execution. The existing control caller's mounted preparation-to-bind path
remains operationally unverified until its actual authenticated original and
receipt are observed; no additional caller, role or manual scheduling step is
introduced by this playbook.

### Continue an accepted source-free review into publication

Native `full-accept` requires a supported acceptance verdict, every checkpoint
binding field copied exactly with its original type, and routing qualifications
`scope: full-original-issue`, `scope_complete: true`,
`unresolved_findings: []` and `remaining_human_decision: false`.
The existing native publication path checks the accepted report and checkpoint
again against the full original issue scope.

For the admitted source-free path, a completed independent review targeting
`publish` keeps the same issue claim available for the existing native publish
attempt. Review completion preserves the private workspace postimage without
recording a terminal settlement or releasing the claim. Publish-entry tracking
has its own original. A clock-only retry recovers the first retained tracking
bytes. Cold review recovery restores the
already verified review announcement from its original receipt.

After an uncertain review report or publish-entry tracking response, native
reconciliation reads the receipt for that exact original and verifies it before
continuing. An absent or ambiguous receipt keeps the original held. The existing
control role verifies the completed review settlement and original accepted
report receipt, then supplies the existing same-fence review-to-publish attempt
attestation. The normal native dispatch checks that authority and starts the
admitted publisher.

Publication then retains its source-free body and receipt through the native
publication contract. Recover a lost response through the retained publication
original and its receipt/readback before progressing to the configured Linear
terminal transition. A verified published body is evidence of that publication.
Terminal Linear state, terminal settlement and claim release each require their
own observed result. A missing or unauthorized terminal transition can safely
leave the issue Active and its claim unreleased after the body is published.
Preserve that outcome and continue only its unresolved original through the
existing authority.

For a verified source-free publisher awaiting terminal transition, native retains
the exact settlement and same-owner checkpoint in its existing private journal.
The existing reconciliation tick can then observe a later actual matching
configured Linear terminal state on warm or cold recovery, including when the
issue is absent from active candidates. The observation retires the local
tracker attempt. Claim release requires independent control completion for the
same fence and the authority's unsettled-effect checks. Recovery reads the
retained publication and current Linear state. Missing or changed evidence
keeps the original held.

The [native composition](../../../../src/uif/stokowski_cloudflare/native_composition.py)
and focused source-free publication fixtures cover this continuation and its
receipt recovery. Installed qualification requires the actual receiver readback.
Git and source-overlay candidates retain their existing sole publisher and
handoff requirements, with their current custodians.

### Recover an interrupted claim release

After native settlement, the existing native reconciliation tick can pick up
the independent completion for that exact fence. It derives the original
release request and checks its receipt under the authenticated installation
and native session before sending. If the authority already recorded the
release, native retains that exact receipt alongside the settlement and
continues through the existing issue selector. If the receipt lookup is
unavailable or the returned receipt fails verification, the tick retains the
settlement for another read. An authenticated absence allows the existing
release action to check the completion and fence at the receiver.

This recovery applies to claim release after terminal settlement. An issue
still waiting for terminal evidence or an independently attested completion
remains in its original stage.

## Locate and continue the normal Foo release

1. Start from the last **installation** receipt and the current service
   selection recorded against the active release issue. For Stokowski, use
   [UIF-1313](https://linear.app/maldous/issue/UIF-1313). Trace that original to
   the retained archive, complete canonical
   manifest, artifact digest, source revision and evidence for those exact
   bytes. For a first normal install, use the exact source, tree, and private
   archive locator in the active release handoff. Reconcile its recorded digest
   and the owner's canonical selection original before use. The guarded-idle
   start receipt identifies the earlier trial. Use the
   approved in-place comparison to verify reusable components against the
   independently retained manifest. Keep the archive, manifest, verification
   and original receipt together at a stable locator the installer can read.
   [Foo release workflow](../../operations/foo-installer-rollout-evidence.md#retain-the-inputs-for-the-next-recovery)
2. Verify the installer at the destination. Identify the deployed action and
   workspace, the role that can call it, the protected resolver that provides
   the retained release and original operation, and the actual target unit.
   Check the deployed Windmill action or owner interface and its original
   status lookup. Check effective privileges in the executing session. Morgan
   can use the deployed Foo root-job interface for authorized host readback
   when the checkout session cannot elevate. Carry the installer result for
   the exact release and the effective systemd readback into the existing control action for normal
   activation. [Windmill routing](windmill-workspace.md)
   [Normal commissioning](../../operations/foo-installer-rollout-evidence.md#commission-the-normal-stokowski-release)
3. Continue the first missing step with its existing owner. Use verified
   retained components and rebuild only the missing parts through the existing
   release route. If the original manifest is missing, qualify the complete
   build from known source with deterministic checks and retain the result.
   Prepare the protected installer and control inputs in parallel. If an action
   is unavailable, name the exact missing input or callable, its owner and
   the readback that will reopen it. Continue as soon as that evidence arrives.
   [Forward qualification](../../operations/foo-installer-rollout-evidence.md#fix-forward-when-a-retained-release-cannot-be-reused)

Use the same original after an uncertain result. Once the verified normal
release is active, routine service restarts use its recorded selection and
fresh runtime identity. They preserve the durable stop state and require no
repeat release approval.

Read the [BAU service contract](../../../operations/business-as-usual.md) for accepted
status terms and the [white-room recovery contract](../../../white-room/startup-and-recovery.md)
for original-operation recovery. Report the observed role, scope, exact original
receipt and remaining dependency without credentials. Report a missing mounted
scheduler or authenticated transition input as missing; do not claim installed
failover or unattended refill from this playbook.

## Historical no-write settlement

When the original read-only result survives but its grant is no longer current,
apply [SET-H01](historical-settlement.md). A restored Settling entry does not
indicate an active model turn or imply release.
