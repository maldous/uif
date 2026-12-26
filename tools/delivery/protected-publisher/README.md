# UIF protected publication

## Current generic delivery contract

An issue describes an outcome. Only a separately reviewed enrollment can
authorize an effect. This contract applies equally to new and existing issues.

| Boundary | Required evidence | On disagreement |
| --- | --- | --- |
| Native Linear | Current identifier and UUID, team, project, owner, outcome, repository, exact scope, dependencies and acceptance destination | Correct the metadata on that record. If the outcome has changed, link a replacement after checking for prior effects. |
| Scheduler | Enrolled repository, base, private roots, owner, selected capabilities, live route availability and one immutable original | Skip the affected issue. An ambiguous grant must never fall through to a broader route. |
| Launcher | The private native binding agrees with the launcher policy, issue, branch and exact writable authority | Reject before a model request. An issue description cannot add paths or a capability. |
| Publisher | Current enrollment, original stage, source owner, checked adapter digest, matching repository name and numeric ID | Refuse the effect. Preserve the original and its evidence. |
| Settlement | Verified destination commit, required checks and current Linear readback | Observe an uncertain send by its original identity. Never create another issue to repeat it. |

### Enrolling a route

The owner selects a compatible checked adapter and pins its file digest and
destination in [publisher-owner-routes.json](publisher-owner-routes.json).
An adapter supplies qualification, publisher permission checks and
destination readback. Approving a profile never transfers its repository
authority to another project. New protocols need an independently qualified
adapter. Shared routing must not branch on the product, project, provider,
model, issue identifier or a diagnostic message.

The [handoff enrollment](handoff-routes.json) describes additional protected
handoffs. The [report enrollment](report-routes.json) authorizes evidence
readback separately. Neither creates a public source grant. A grant must be
present at every required boundary before activation. Remove a capability
to stop dependent work, let independent work continue and require fresh
qualification before reuse. Unknown, unavailable or ambiguous routes stay
closed. All projects share one scheduler and one concurrency ceiling.

### Qualification and rollout

Use a synthetic unfamiliar team, project, issue prefix, owner and repository.
Check the original private route against the launcher and publisher. Change
one identity, withdraw the adapter and swap the destination. Each must
refuse before an effect. Repeat after restoring the adapter. Keep test
fixtures outside the installed execution path.

Stage the native binary, launcher configurations, adapters and publisher
as one reviewed release. Compare existing grants and retained bindings
before changing any service. Verify the package manifest, live scheduler
ownership and outstanding effects. Record pickup, publication, destination
readback, settlement and refill separately. An isolated test or a merged
pull request alone cannot establish unattended delivery.

## Historical single-file receipt recovery

Run once from trusted publisher custody, after confirming current Linear scope,
public disclosure, authority, the original accepted commit and its exact bytes.
The installed service supplies its private bare staging repository. The caller
supplies the original branch, two full Git SHAs, a tracked Markdown path under docs/ and the
lowercase SHA-256 of the accepted file. Pass original inputs through unchanged.

```text
finish-document BRANCH BASE HEAD docs/path.md SHA256
```

For a corrected candidate, append the absolute Git directory of the isolated
operator checkout under publish-N. The original private stage stays intact and
must still resolve to the same base. Record the correction as assistance.

The local branch must still identify HEAD, a single unsigned child of BASE with
message `UIF-N Update docs/path.md`. Match the exact path and uppercase key.
Before use approve both the author and committer metadata as public. Git retains
them to preserve the original SHA. The public branch uses only the issue key and
the first twelve characters of HEAD. Neither private branch text nor tracker
content is copied. The PR contains a non-closing issue reference. Confirm the
effective Linear target rule and verify the association independently.

Use the existing GitHub CLI identity with repository push and PR permissions.
Install beside the protected destination/ reader and its GraphQL and jq files.
Keep the publisher, reader and bare staging store outside candidate write access.
The publisher uses a temporary bare repository with the staging objects, a fixed
HTTPS GitHub destination and an empty Git ref lease that permits creation only.
It never updates an existing remote branch. Keep one publisher installation
and one writer. The local lock does not coordinate different hosts or copies.

Use the existing LINEAR_UIF_KEY binding in the operator process. The publisher
module has no standalone entry point. The command reads the native run, checks
the original tracker issue and rechecks the current authorisation and idle
slot before each remote mutation of the branch, PR and merge. It emits a JSON
destination receipt before attempting native association and settlement.
Retain stdout in private operation custody. A Done issue takes the read-only
path and verifies the linked merge without attempting any mutation. No success is implied by an
open PR, a private push or a missing response. A nonzero exit requires reconciliation. Check the original PR, check runs, stage, current scope and any
pending effects before resuming. A nonzero result must never trigger an
unconditional new publication. GitHub CLI watches registered checks until completion or first failure.
The per-issue oneshot uses the native unlimited startup timeout. Other issues
can proceed while checks run. Inspect GitHub for a stuck check. If a check
has already failed and is later corrected on the same head, verify the original
run and PR, then start the corresponding uif-publish@UIF-N.service to reconcile.
A rerun alone does not wake the unit. No runner, head or merge is recreated
to resolve a pending check. If the CLI explicitly reports no checks registered, only that read retries
with bounded backoff. A failure or ambiguous response stops the operation. Failures, missing results and pending work require
separate diagnosis. Explicit scope refusals also stop publication.

Reconcile with the same inputs. The publisher reads all PR states for the
deterministic public branch and refuses collisions or closed, unmerged PRs.
An already merged PR proceeds directly to destination verification. If the
stage has changed, recover the recorded PR using the existing destination
reader with the original public branch, base, head, path and digest. If later
edits changed the file, compare the original merge and successor separately.
Do not republish the old candidate. A GitHub merge pins the head only. Strict
branch rules, before and after reads and the recorded parents protect the base
comparison. After destination verification, the command reconciles the native PR link,
then requests Done through the authenticated product and verifies Linear.
There is no direct dispatch, deployment or branch deletion. Other drafts remain private pending reconciliation.

Offline checks use `python3 -B -m unittest -v test_publish` in this directory.
These use disposable Git repositories and mocked GitHub and destination
responses. They do not establish live permissions, tracker mapping, service
integration or publication.


## Native events on Foo

Use the source watcher path and timer for ordinary staged originals in
review. The separate `uif-publisher-recovery.timer` runs
`finish-document --recover-source-done` through the existing readback-only
receiver. If Linear accepted Done before the local journal settled, the
watcher can no longer see an In Review issue. Each recovery wake checks
up to two outstanding Done sends against the original UIF, ANQR or Cloud
source stage, current Linear state, PR receipt and verified merge. Only an
exact observation can settle that local intent. Missing or changed evidence
holds the original. This unit cannot send, wake publishers or scan for work.
Keep the broader historical scan and legacy document triggers disabled.

Itervox 0.3.3 runs after_run before terminal success and may invoke it on failure.
GitHub auto-merge is disabled and cannot verify Linear ownership or the deployed
destination. Neither is a substitute for reconciliation after tracker delivery.

Each current issue uses the uif-publish@ service with its enrolled Linear identifier. The user manager coalesces concurrent starts for that same unit. Only that issue's pending tracker writes defer it. The unit verifies issuer, latest description editor, current issue and ownership, children, explicit dependencies, stage, author, source, and the exact Git tree. Changed text can span docs, tests and src/uif. There is no required replacement syntax. Whole-tree readback uses a dash for the path and the 40-character tree OID. Preserve older path and SHA-256 inputs solely for original receipts.

CI waits run independently. The local lock covers final stage, permission, Linear and GitHub readback plus expected-head merge. When develop advances after automatic PR creation, only the publisher's own unchanged open PR can use GitHub REBASE with its expected old head. The original stage stays intact. Local writers share the final write lock. GitHub has no base lease for this operation. A changed parent, overlap, conflict, missing binding, ownership change or uncertain response requires reconciliation. Inspect pr-receipts/<number>.json, the original stage, Linear run and both remote refs before recovery. Preserve a pending intent and any observed result. Never resend an uncertain mutation. Revalidate exact file deltas, authorship, isolated checks, CI and destination against the refreshed head before settlement. If develop advances before the first push, only a bound whole-tree run with no public ref, proven ancestry and disjoint file changes may open a PR with the original head. Refresh remains confined to the owned open PR. No historical receipt migration. A clean handoff with no stage requires report review. Successful tests cannot establish semantic completeness of arbitrary work. An existing public CIX evidence-only original can settle without a source stage only after the independently selected CIX reviewer approves the exact immutable report and source revision, with its own trusted model/session and raw verdict. The protected owner retains that proof, delivers the report unchanged through the existing caller-keyed Linear comment operation, verifies exact issue, author, body and key, and settles Done using the same original-effect journal. Unknown sends remain readback-only. This does not confer a source, GitHub, deployment, or new reviewer authority; routes lacking an incumbent reviewer remain unqualified.

Inspect service/logs/publication.log, the linked PR, destination and Linear
before resuming a partial publication. To withdraw the event handler, use
systemctl --user disable --now uif-document.path. Let any existing oneshot
finish and account for its original effects. Keep the operator files, user
unit links and all evidence. This leaves Itervox running and its native
In Review hold intact.


A refused or unconfirmed publication exits the selected issue unit with
failure. Check its issue and run in publication.log, then inspect the
original PR, destination and tracker before any recovery. This does not
restart a write or stop independent units. A successful unit exit can
also mean no matching work remained. Only destination and Linear receipts
establish settlement.

The path unit also watches the native pause snapshot. On Itervox 0.3.3
the first event loop snapshot writes logs/paused.json after loading
history even when no run or tracker write has changed. A pause or resume
can produce the same event. It requests reconciliation only. It cannot
establish tracker freshness, grant work, or prove a pending write completed.
Retain the per-issue outbox, latest-run, live ownership and destination
checks. Check this event again on a scheduler upgrade. Revert the extra
PathChanged entry and reload the user manager to withdraw the startup wake.

## Settled publication metadata

Only after verified Linear settlement, the publisher adds the digest of its
own original PR receipt to the existing private evidence index. The source
revision is the verified destination commit. The provenance is the original
run ID. The uif-publications scope starts with PR 395 and includes only this
publisher's reconciled final receipts. A miss in this scope says nothing
about other publishers, deployments or older work. A receipt is metadata
and cannot authorize a write. Index errors are recorded separately after
settlement. Do not repeat publication to recover a missing index entry.

For recovery, verify the existing after-receipt against the exact commit
and native issue, then use observe_publication on that receipt with its
original issue identity and run. An exact match on PR key, digest, issue, UUID,
revision and originating run returns the current snapshot. A changed receipt
under an existing key leaves the original snapshot intact. Preserve holds or mismatches for
reconciliation. Keep the operator configuration and index private. Use
the installed evidence_lookup.py with Python isolated mode and exact
selectors. It cannot read payloads, enumerate the filesystem or select a
different database from command arguments.

## Failed test feedback

Itervox 0.3.3 invokes the private host command `finish-document --feedback`
as an optional after_run hook. It checks Python changes in the original
unpublished worktree using the same network-isolated verifier as publication.
An identifiable failing unittest returns its qualified name, tree ID and, when matched, the test line number, fixed exception category and innermost changed Python
source location under src/uif to
that running OpenCode session through the Itervox sessions API. The message
is automated. No assertion text, traceback, token or host command is sent.
Itervox owns resume. An identical failure on an unchanged tree does not
request another correction. The normal one-turn limit remains in place.

The hook cannot settle, approve, push or open a PR through this path.
Its success does not substitute for final verification. Missing context,
other check failures and undelivered messages remain subject to existing
publication checks. Check the session delivery status and original revision
before any intervention. Remove hooks.after_run to disable feedback.

Feedback is scoped to the current run and candidate tree. A successful
session message POST only acknowledges submission. The hook reads back the
exact message ID from that same run before returning. Queued means the
message entered the inbox. Delivered can only follow after the hook exits.
Read retries use the native hook timeout. Do not repeat an uncertain POST.

## Lost merge response

A failed merge command or unreadable JSON can follow a successful GitHub write.
The publisher proceeds directly to its existing exact after-read. It sends no
second merge in that operation. Only a verified merged PR with the expected
parents, tree, checks, resolved threads and destination can proceed to settlement.
If verification fails, preserve the original inputs and reconcile GitHub first.
The response error alone proves neither success nor failure.

## Build and security check identity

For new settlements, the existing destination query returns the GitHub
check node ID, app ID, name and conclusion for the verified security and
applicable build checks. After Linear settlement, the publisher records
these fields with the PR number, head and merge in pr-receipts/N.checks.json.
The same evidence manifest indexes both digests. Select the original using
--pr N and the checks using --receipt-key publish-next/pr-receipts/N.checks.json.
Match their issue UUID, run, merge and snapshot. An issue or run can now
return both keys. Never assume the first hit is the PR.

Preserve both original files. If interrupted after the check receipt is
written, reconcile the exact original destination receipt before repeating
the index observation. A missing or changed check record for an indexed
check is unresolved. Do not import a later rerun as original evidence.
Older single-receipt publications stay unchanged. CI indicates neither an
independent review nor a release. Indexing failures cannot replay delivery.

## Recovery after an acknowledged rebase

A pending intent without a durable GitHub acknowledgement remains held.
A subsequent native reconciliation can continue the same open PR after
acknowledgement when the issue binding, owner, expected event actor, old
and new heads, base and any previously observed head match. The publisher
checks the original file delta, authorship, tests and current scope again.
It waits for checks on the refreshed head and verifies the destination.
It never repeats the recorded branch update. A conflicting or missing
event still requires original-operation reconciliation. The existing watch
and startup signals trigger reconciliation. CI completion alone does not
restart a failed publisher unit.

## Recovering PR creation

For full-tree publication the existing writer persists a private
create-<original head>.json record in pr-receipts before sending the
creation request. It binds the run and issue scope digest, branch, source
commit, tree, base, repository, PR text and authenticated owner. Keep the
intent with the original numbered receipt. Never upload it to GitHub.
After a lost response the publisher reads the branch's complete PR state
and resumes only a unique matching open PR. A later event can reconcile
the same operation after an interruption. If the write remains uncertain
or GitHub shows no match, preserve the intent and investigate the original
operation. Do not delete the record or reissue the POST. A changed base
still requires the existing disjoint-path, rebase and verification checks.
Existing numbered receipts do not need retrospective creation records.

## Historical commissioning evidence

The following commissioning notes describe prior grants and receipts.
Their historical identifiers and commands are not enrollment instructions.
The runtime no longer preloads pilots. Only an independently verified
original can populate the publication catalog.

### ANQR existing owner route

The fixed UIF-1646 original (ANQR project, public maldous/anqr-v3 develop)
uses the same enrolled publisher and shared effect custody; its numbered PR,
merge and wake receipts are isolated under `pr-receipts/public/anqr` so PR
numbers cannot collide with UIF. No alternate credential, process or
scheduler is used. The incumbent ANQR qualification is Node 24.16.0, npm
11.13.0, offline lockfile dependency installation with scripts disabled,
typecheck, test and test:conformance. The deployment owner's existing verified
toolchain and dependency cache are installed privately at
`project-checks/anqr/toolchain` and `project-checks/anqr/npm-cache` beside
`publish-next`; the latter needs only npm's cached package data. No credentials,
npm user configuration or logs are required. Qualification materializes the
exact Git tree without candidate checkout hooks and runs tests in an isolated
read-only tree with no network or credential mounts. Existing GitHub rules are
checked normally; changed protection is not bypassed by the source owner.

Only an exact merged original can advance the exact enrolled Linear issue,
and uncertain GitHub/Linear effects use the same shared custody receiver.
Recovery rotates sibling sidecars separately, reads exact remote originals
and can wake an exact reserved merge or verified merge awaiting Linear
settlement. It cannot replace an unknown send or re-run source implementation.
The ordinary CIX and OffMenu source-stage readbacks remain diagnostic; their
incumbent review and integration paths are not silently replaced.

### Public CIX existing owner route

UIF-1647 uses only the exact public `cix-project/cix` repository and its
already-accepted owner record (protected PR #42, merge cb462626). The current
activation record and existing true workflow variable are read-only inputs;
the publisher may not alter them. Existing strict current-base Repository
checks, Gitflow policy and Dependency review must pass for the exact head
from GitHub Actions, and protected conversations must be resolved. The
incumbent independent exact-source review is separately required: its
daemon-owned reviewed head/tree, native review stage/session and successful
verdict must bind the original staged candidate. The native scheduler must
provide that evidence using its existing read-only reviewer before this route
can be enabled; do not infer review from a verdict alone or require a new
formal GitHub approval. Independently reviewed CIX source is not automatically
rebased. Its exact Makefile pilot uses a networkless fake build and temporary
staging prefixes to reproduce parallel ordering and standalone prebuilt
install-only without any real build, installation or release.

ANQR recovery can also wake a prepared original when the exact existing PR
was durably receipted before any merge reservation (for example, when a
provider had not yet calculated mergeability). The original create and numbered
receipt, unchanged staged candidate, exact open PR owner/identity and absence
of an original uncertain effect are required. The wake does not create a new
merge intent or replace a lost result; normal source qualification and protected
merge checks still run at entry. A subsequent reserved/verified sidecar uses
its existing recovery path; an uncertain send or changed source is held.

### Further approved ordinary source pilots

ANQR UIF-1586 and UIF-1527 use exact immutable native route `anqr-next`
and the incumbent ANQR repo receipt namespace, not the old pilot's stage
directory. Their exact two-file scopes and live owner-assignee binding are
independent; assignment remains unchanged. UIF-1646 remains bound to its
original route. Cloud UIF-1653 uses its separate existing owner transport,
unchanged develop rules, exact two export confinement files, project-pinned
local checks and the same original custody protocol; no hosted-site effect.

### CIX correction of a proven no-source original

The native scheduler may elect a single new CIX UIF-1647 correction after
a completed author and independent blocking review with no source-stage
effect. The original launch/session and blocking review remain in the
immutable route and history. The correction's separate stage binds the
first author's run, unchanged original base and base tree, and its own
distinct provider/session. Only its new staged source and an independent
review bound to `review:cix-reviewer:<correction-run>` with the exact staged
head and tree can proceed through the existing CIX owner and protected checks.
The old blocked author, stale review or unknown prior source effect cannot
be substituted. No direct publication, replay, or additional project scope.

### Deterministic ANQR owner-check failure custody

An actual TypeScript typecheck error in an exact changed and approved source
file may now retain its existing failed owner qualification before publication.
Infrastructure/setup/timeout failures remain held without a correction receipt.
The enrolled owner checks exact original stage, Linear ownership, scope and
zero existing public ref/PR/receipts or uncertain effects. It records only
deterministic diagnostic codes, scoped paths and output digest (never raw
untrusted instructions), original immutable stage hash and effect identity.
The failed original remains held. A separately elected native correction
must preserve the old stage intent and Git archive ref, exact owner failure
receipt and historical author session, and qualify its new scoped source
through the existing owner checks and normal protected publication. It may
never overwrite the failed original or replay an unknown external effect.

### UIF retained post-model host recovery

For the exact historical UIF-1652 continuation that completed its model
turn but failed the deterministic host commit before staging, one separate
zero-token host recovery may stage the same retained patch. The original
pre-model disposition, completed model-turn journal, failed continuation,
host proof and one claimed receipt remain immutable. The resulting separate
native stage must preserve the exact binary diff on the original (or a
disjoint advanced) develop base, with no intermediate candidate path
touches. Normal owner source checks and exact publication remain unchanged;
no model is replayed and no failed historical run is reclassified.

### Current-owner ordinary public source

New ordinary ANQR, CIX-public and Cloud claims can supply the native private
immutable `source_authority` with exact owner-authored tracked paths, current
project/team/public repository and description digest. The publisher verifies
that retained authority against the original route, approved owner and current
live tracker, then applies only the original Git delta within those paths.
Archived bindings remain evidence and confer no new publication authority.
No worker-generated scope, repo inference, public/private switching, main,
release or deployment is admitted. Existing pinned ANQR and Cloud checks and
CIX independent review plus strict hosted checks remain in force; specialized
owner probes apply only to their relevant source files. OffMenu Controller
and CQ bootstrap remain independent owner transports, not generic merge.

Periodic recovery reads the existing repo owner receipt namespace rather
than the issue selector name, and uses the existing durable cursor across
registered original selectors so one held issue does not starve later ones.
Only exact original custody observations may be reconciled.

Prepared CIX originals retain their numbered PR across a genuine independent
review block. The owner retains the exact numbered and initial create records
before inviting a fresh source correction. An independently approved private
correction can append one commit to the original public branch
using GitHub's expected-head update. The owner records the original action
before sending and validates the actual acknowledged commit parent, tree,
authenticated PR identity and branch. Unknown effects are never sent again.
The native host adopts the actual observed commit with no model replay, followed
by independent review of that exact source. A newer private-source base may be projected to the retained public parent
only in a disposable Git index, with byte-identical patch and no intervening
source-path change or revert. Every exact linear commit chain is validated
explicitly; the incumbent required checks and original human merge classification
remain in force. A later base advance uses the normal expected-head same-number branch rebase
with separately retained linear chain receipt, original/new ordered commits,
per-step byte-identical patches and independent review of the observed result.
Subsequent semantic blocks retain the same original review and numbered source
lineage, and append further corrections by the same expected-head owner action.
The original single-parent protocol remains unchanged. A demonstrably
unstarted prepared host reservation may be succeeded only by the exact immutable
prior held history and distinct host marker.

Report correction does not create a source stage or PR. A genuine independent
report block retains its original canonical report, reviewed input, raw verdict
and exact role/session/archive. A fresh read-only author may prepare a revised
report followed by a distinct reviewer; an untyped historical block may only
receive a freshly attributed independent review of the same original first.
The final independent approval binds the exact revision. Version 2 of the
protected report acceptance retains the complete ordered original history, so
the same keyed final report comment (and only its confirmed state transition)
survives checkout and rolling-history cleanup. Earlier version 1 receipts remain
valid. The explicitly enrolled ANQR-only report route has zero writable source
paths and its own independent ANQR reviewer; ordinary ANQR sources never borrow
this route or CIX review identity.

A historical report keeps its original immutable launcher and original model
journal. Only a fresh report-specific reviewer, requalification, or read-only
correction role may bind a separately retained reviewed successor transport.
The protected report owner independently verifies the stage marker against the
exact selected launcher bytes, operator companion-config digest, unchanged
route policy, deterministic old-companion-to-new-companion input layout and
the corresponding completed model journal. Earlier model journals remain
bound to the old generation. This does not migrate an ordinary source role,
rewrite an old route or grant source paths. A report's final approval still
requires the exact independently reviewed immutable report body before the
same keyed delivery and state settlement.
