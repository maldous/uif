# Bounded source accounts

See [evidence index writes](evidence-index.md), [Git inventory](git-inventory.md), [Linear scope](linear-scope-and-cli.md),
[policy and migration](policy-installation-and-migration-audit.md),
[publication handoff](publication-handoff.md) and
[Windmill transport](windmill-recreation-and-transport.md). These dated
observations apply only to the versions each account cites. Use the
[current architecture](../../architecture.md) for delivery requirements.

## Delivery boundary rules

For [UIF-1370](https://linear.app/maldous/issue/UIF-1370), join each rule ID
to the [receipt index](../../operations/receipt-index.md#delivery-boundary-evidence).
The edition identifies the inspected source. Verify the running version separately.
The current rows follow [the delivery diagram](../../architecture.md#delivery-through-one-queue).
Each row counts one decision, including separate ways to refuse a resume.

| Edition | Commit in maldous/uif | Native | UIF-added | Historical | Total |
| --- | --- | --- | --- | --- | --- |
| D1 | 387c09675fdab3e282901d0ad10fdea509ac18e2 | 2 | 11 | 0 | 13 |
| H1 | 43fa5e645e1cdb91ec75136a7509b8c88c085ab9 | 0 | 0 | 11 | 11 |

D1 uses **native** for the product intake or refill path and
**UIF-added** for the launcher or publisher that combines product checks.
For publication, the edition pins the documented contract. It cannot
identify the separately installed publisher binary. The source column names a repository
path and a function or section in that edition. H1 counts the historical
`UIF-*` decision headings in the four linked accounts above, once each.
Their guards, source pins and evidence limits stay with those headings.
The accounts cover Git inventory (1), Linear scope (1), policy and migration
(4) and Windmill transport (5). The two totals have different scopes and
cannot measure a change in coverage across editions.

| Rule ID | Edition | Route | Applicable state | Guard | Observable effect | Source |
| --- | --- | --- | --- | --- | --- | --- |
| UIF-INTAKE | D1 | native | Ready issue | UIF team and project match, ownership and dependencies permit pickup, no hold | Claim the eligible issue from fresh develop. Todo stays unstarted. | docs/operating-procedure.md#Native UIF pickup |
| UIF-EDIT | D1 | UIF-added | Pending text changes | Regular files under docs, src/uif or tests pass path, mode and content checks | Additions, edits and deletions enter one private commit. | tools/delivery/local/opencode#commit_patch |
| UIF-MODE | D1 | UIF-added | Modified tracked file | Executable mode changes | Reject the entire candidate before commit. | tools/delivery/local/opencode#check_candidate |
| UIF-STREAM | D1 | UIF-added | Worker output ends | One session ends with a stop event and no trailing event | Accept the complete stream. An interrupted stream fails. | tools/delivery/local/opencode#finished |
| UIF-RESUME | D1 | UIF-added | Unpublished private tip | Explicit resume, correct issue, current sole parent, matching identity and message, valid cumulative tree | Amend the private tip on change, preserving earlier edits. | tools/delivery/local/opencode#commit_patch |
| UIF-FOREIGN | D1 | UIF-added | Private tip offered for resume | Author or commit message differs from the expected identity | Refuse to amend another candidate. | tools/delivery/local/opencode#patch_scope |
| UIF-STALE | D1 | UIF-added | Private tip offered for resume | Parent differs from current develop | Refuse resume and preserve the original tip. | tools/delivery/local/opencode#patch_scope |
| UIF-PUBLISHED | D1 | UIF-added | No staged branch | Upstream already has the feature branch | Refuse resume even with an empty private stage. | tools/delivery/local/opencode#patch_scope |
| UIF-TREE | D1 | UIF-added | Matching private commit identity | Earlier candidate contains an out-of-scope path | Reject the cumulative tree before amendment. | tools/delivery/local/opencode#patch_scope |
| UIF-PUBLISH | D1 | UIF-added | PR awaiting merge | Publisher authorized, base current, trusted checks pass and required threads resolved | Merge only the accepted head. Reconcile an uncertain response against that PR. | docs/local-inference.md#Native publication and destination verification |
| UIF-DESTINATION | D1 | UIF-added | Single-commit PR merged | Target, parent order, head tree, ancestry and accepted content all match | Record the verified destination. Hold settlement on mismatch. | docs/local-inference.md#Native publication and destination verification |
| UIF-SETTLE | D1 | UIF-added | Destination verified | Required release and runtime evidence also available where applicable | Record the original outcome and verify terminal Linear state separately from slot release. | docs/operations/business-as-usual.md#Trace a handoff |
| UIF-REFILL | D1 | native | Eligible waiting issue | Free slot and eligible independent issue | Claim fresh work. Check whether prior settlement preceded pickup separately. | docs/operations/business-as-usual.md#Check automatic refill |

From the repository root, compare the private amendment with the published
branch refusal. The second query lists the historical decision headings.

```sh
git grep -E '^\| UIF-(RESUME|PUBLISHED) ' -- docs/architecture/state-machines/README.md docs/operations/receipt-index.md
git grep '^## `UIF-' -- docs/architecture/state-machines
```

## Resuming after develop advances

The UIF-STALE row records edition D1. At `6e2fe262`, the
[launcher](../../../tools/delivery/local/opencode) checks the paths that
changed as well as the parent commit. In `patch_scope`, an explicit
`--session` resume can retain an unpublished candidate on its original
parent when that parent remains an ancestor of `develop` and upstream
changes are disjoint. The worker does not rebase the candidate.

If upstream touches a candidate path, stop and reconcile the original.
The same applies if a pending edit introduces an overlap before
`commit_patch` amends the candidate. Preserve the tip and the edits.
The [source tests](../../../tests/delivery/test_scoped_patch.py) cover
these cases in `test_resume_keeps_parent_across_disjoint_merge`,
`test_resume_refuses_changed_upstream` and
`test_resume_refuses_new_overlap_before_amendment`.

A [quota retry](../../local-inference.md) starts a fresh invocation.
A matching single-use receipt can identify unfinished edits in the original
worktree. It does not resume the failed model session or prove publication.

## Before a claim reservation

At Itervox revision `3d5ae8232b0719e7be48ed7b1fb93411900dcfa5`, a Ready row can pass eligibility and still have no claim result. Trace one poll and its matching claim batch by issue UUID.

1. In `internal/orchestrator/event_loop.go`, check remaining slots, eligibility, a run ending during the poll and pending task creation. Then inspect `mayHaveOriginalRoute` before counting reservations.
2. In `internal/workspace/routed_manager.go`, a retained original or unknown route identity passes this preliminary check. A known fresh identity needs a matching route available for fresh work. Passing this check grants no authority.
3. In `internal/tracker/store/store.go` and `internal/tracker/linear/source_authority.go`, follow `SourceCandidateImpossible`. A current matching observation can rule out a source candidate. A stale or incomplete observation alone cannot do so. Check the current issue description against the enrolled source policy.
4. A row excluded here consumes no claim reservation. Check the next poll after correcting the issue or qualifying its route. A difference between fetched and picked counts alone cannot identify which check excluded a row.

## Claim results and recovery

This separate source observation covers Itervox revision `3d5ae8232b0719e7be48ed7b1fb93411900dcfa5`, function `applyClaimBatch` in `internal/orchestrator/claim_async.go`. Verify the installed revision separately.

1. Ignore a result if the reservation is gone or its generation differs. Remove a matching reservation before considering the result for dispatch.
2. Check available slots and eligibility again. A completed read can lose its slot or become ineligible.
3. Compare a recovery probe with the current retained token. An unchanged token counts toward `recovery_only` and does not launch a worker. Changed custody requires a fresh claim check before dispatch.
4. Read `picked` as the number of matching claim results in this batch. Use `dispatched` for launches and `running` for the active count. None of these counters establishes publication or settlement.
