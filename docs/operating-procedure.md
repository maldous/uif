# Operating procedure

Read [project scope](project-integration.md), [product qualification](stock-products.md)
and [live acceptance](operations/business-as-usual.md). Project eligibility alone
does not establish runtime readiness.

## Native UIF pickup

Native Linear eligibility is standing permission for work in the authorized
UIF team and project. Select eligible `Ready` work directly. `Todo` records
unstarted work and does not dispatch it. Use up to 64 concurrent issues
across the authorized portfolio within actual resource and provider limits. No label is required. Verify the issue UUID,
scope, assignment, dependencies, holds and prior outcomes. Respect explicit
stops, existing ownership and unresolved effects. No separate per-ticket
grant, plan, profile, manual checkout or Git settings are required.

At each pickup fetch fresh `develop` from the verified UIF remote. Start the
issue's feature branch in a clean isolated worktree at that commit. Preserve
existing branches and dirty work. Use the [sandboxed workflow](local-inference.md#scoped-worktrees)
and check the result against the issue. Recheck scope, ownership and holds
before publication. Keep each issue in `In Review` through destination
verification and settlement. Independent issues can proceed in their own
worktrees. Serialize conflicting effects and recheck the base after every
merge. Never publish a stale candidate. Reassess new work from live Linear. Standing permission does not override publication or release
controls or authorize work in other projects.

### Author an ordinary source issue

Before creating a record, check the project's existing issues and prior outcomes.
If an issue already covers the outcome, correct its scope or missing fields there.
Create a linked issue only for genuinely missing work. Link any prior operation
on the issue, name its owner and state which evidence is still outstanding
(for example, the merged revision at the destination). Never use a new record
to repeat an unresolved effect; reconcile it with the original owner.

Example for a fresh issue on the installed ordinary uif-included route in the
UIF project: keep the accountable owner named in the issue context below, but
leave assignee and delegate empty for this route. Its protected publisher requires
both fields to be empty. Other project routes may require an explicit authorized
assignee; verify that route's requirements and never apply this unassigned rule
across projects or remove an existing owner to force pickup. Record dependencies
in Linear.

```text
Repository: maldous/uif
Delivery mode: implementation
Requested tracked files: docs/operating-procedure.md

On current develop, add one example under Client checks showing how to
inspect a pull request's base branch. Verify the example against a known
pull request, run the documentation checks and confirm the merged page
on develop. No dependencies, holds or prior operations apply in this example.
Accountable owner: the issue creator, named here for follow-through; do not set
an assignee or delegate for this fresh ordinary uif-included issue.
```

## Replacing a Legacy Issue (UIF-1759)

A legacy record created under the previous intake format may fail the current intake contract (missing the three-field declaration, wrong route, or stale evidence). Create a **current-format** issue that covers the same outcome and link the prior operation on the new issue, naming its owner and stating which evidence is still outstanding. Leave the legacy issue in `Todo` (or mark it `Blocked`) until the successor is verified ready. This avoids duplicating the effect and keeps a single writer.

When an original operation or an open pull request remains, use a related successor issue for the same outcome. Retain the predecessor in **Blocked** custody and keep its PR on the *original* issue. The native `Duplicate` transition can close the associated GitHub PR and transfer relations; a PR URL on the successor can also create a second PR association. Before moving work to `Ready`, read back both tracker states and links, and the original PR's `headRefOid`, `baseRefName`, status and branch (if applicable). Do not claim restart safety or resume until a real interruption was reconciled without a duplicate effect. Verify source authority, publication history and residual scope before the successor becomes Ready.

- **Avoid duplicates**: never use a new record to repeat an unresolved effect; reconcile with the original owner first.
- **One writer**: keep a single writer; check issue UUID, team, project, creator, assignee/delegate against the intended record; list actual dependencies and holds.
- **Custody**: retain the predecessor in `Blocked` custody, keep its PR on the original issue; require readback of both tracker states and links, plus the original PR head/branch.

This replaces the legacy intake paragraph in the ordinary source issue procedure and documents the safe tracker transition when an original operation or open pull request remains.

For the separate uif-exact-owner route, the authorized owner must match the issue creator, assignee and publishing viewer, with no delegate. List exact paths in Requested tracked files under docs, src/uif or tests, and identify each intended new regular file explicitly.

After creation, copy the issue UUID from Linear and look it up by that UUID.
Confirm the returned identifier, team, project, creator, assignee and delegate
match the intended record and route requirements. The human-readable `UIF-…`
identifier is not the UUID. List actual dependencies and holds rather than
assuming there are none. Before moving work to `Ready`, verify the project,
creator, assignment requirements and dependencies. Creating the issue grants
neither dispatch nor publication authority: `Todo` does not dispatch, and
`Ready` pickup still requires the live eligibility checks above. Automatic pickup
is not verified publication: check the protected publisher's requirements and
confirm the published destination separately. Keep coordination requests separate:
name the decision and its destination instead of requesting tracked edits.

For fresh ordinary owner-scoped implementation work, use exactly one of each
of the three declarations in the example above. The repository must match
the enrolled destination. List only authorized tracked paths. A mention in
prose, a repository root or an inferred companion test cannot supply scope.

If a declaration is missing, check the original operation, issue history and
current owner before editing. When no work has started and the outcome is
unchanged, correct the issue in place using verified facts. Link a successor
only for a distinct outcome. A link alone does not justify closing the
original. If an earlier effect is uncertain, preserve its owner and receipts
and reconcile it at the destination before any retry or replacement.

### Author a report-only issue

A report has a separate intake contract. Verify the project's enrolled report
route, current report grant and route-specific assignment requirements; a source
grant alone cannot authorize a report. Existing ownership, prior-operation
safeguards and project holds still apply. This example grants no new permissions.
Replace the placeholders with two identified public commit revisions and their
source links before marking the issue ready; branch names alone are not pins.

```text
Repository: maldous/aldous-info-platform
Delivery mode: report-only

Compare public revision <BASE_COMMIT_SHA> (<BASE_PUBLIC_SOURCE_URL>) with
public revision <TARGET_COMMIT_SHA> (<TARGET_PUBLIC_SOURCE_URL>), read-only.
Report the source differences with evidence tied to each revision.
Report destination: a comment on this originating Linear issue, identified by
its verified issue UUID. Verify the delivered comment on that same issue.
Before comparison, verify that both exact revisions are accessible to the
authorized worker. Missing or inaccessible revisions, evidence or destination
inputs stay unresolved; identify the gap rather than infer a comparison result.
```

This report example requests no tracked edits. Do not substitute a coordination
request for the report contract or infer report eligibility from repository access.

## Exact document replacements

Use this only after the tracker adapter, launcher and publisher all support
exact document v1. Keep the issue in Todo while any reader is unqualified.
The format applies to a single existing tracked UTF-8 file on a qualified
ordinary source route. Ownership, repository and path checks still apply.

From the reviewed base, save the exact range being replaced and the desired
replacement in separate local files outside the checkout. Include line endings.
For insertion, use a unique neighbouring passage as the old range and include
that passage in the replacement. For deletion, use an empty replacement.
Keep review instructions and worker reporting guidance out of both files.

```sh
python3 tools/delivery/document_edit.py "$base_file" "$old_range" "$replacement"
```

The command reads three files without editing them. It refuses an absent,
empty or repeated range. Review the intended edit, then put the single output
line below the requested tracked file in the owner-authored description.
Provide the intended edit separately from the checks. The two hashes bind
the complete original and resulting files, including otherwise invisible
whitespace. Verify the saved description before admission. If the file
changes, review the new base and edit together. Never derive the expected
hash from a worker result to make a failed check pass.

## Client checks

Use `codex --version` and `codex login status` to check the local client.
Neither proves funding. For a known pull request inspect
`gh pr view NUMBER --repo maldous/uif --json headRefOid,baseRefName,reviews,statusCheckRollup,mergeCommit`.

## Publication checks

Review is advisory. Never wait for a reviewer, model, response, approval or
GitHub approval count. Assess available findings against the current change.
Fix confirmed defects and rerun affected checks. Explain dismissed findings
and verify discussions are resolved. Do not mark a discussion resolved just
to unblock a merge. Handle late findings against the actual published state.

The standing UIF rules on `develop` and `main` require zero approvals and a
strict GitGuardian check from GitHub App `46505`. Verify the current rules,
check source and terminal results on the exact candidate. Inspect review
threads separately from the PR summary. Confirm the branch is up to date,
all applicable checks pass, required threads are resolved and the publisher
has permission. Recheck the base and head after every change and bind merge
to the expected head. Never bypass protections or substitute a similarly
named status. Verify the merged revision and actual destination before
recording settlement. Verify any required release, deployment and runtime
acceptance separately before closing the issue.

[PR #352](https://github.com/maldous/uif/pull/352) reconciled `main` into
`develop` at `ebe5191ed79cd7d68bd29c8dec4a39e0d942ce3b`. That receipt covers
the source merge only.

## Interruption and rollback

- Check if the service is stopped or running with paused intake
- Verify worker status to confirm active processing
- Match the running process and executable digest to the release, verify the loaded workflow, launcher and backend, then record the proposed revision and last verified rollback target
- Confirm pending operations survive restart
- Reconcile uncertain push by referencing the original state before retry

Check the issue-specific publication unit and its original run in the
publication log. A held operation reports failure. A successful unit exit
can mean the issue no longer matched, so verify the destination and the
linked Linear outcome before reporting completion.

Read the product's native status, Linear history, GitHub head and destination
before retrying. Keep uncertain work with its original owner. Stop new admission
through native controls if a grant, account, budget or project binding changes.
Do not claim restart safety until a real interruption was reconciled without
a duplicate effect. Preserve evidence through any rollback.

During outages keep authorized offline checks moving. Preserve queued work
and original receipts. If access, capacity or zero additional cost cannot be
verified, withhold dependent requests, including retries and fallback. Keep
local inference disabled, including manual fallback.
Refresh remote evidence before any dependent publication or settlement.

For a product evaluation, discard only unused isolated downloads after
recording their hashes. Keep standing branch protections in force.
For an authorized rollback, pause intake, reconcile in-flight work, verify
data-format compatibility and restore only the last verified release with
its exact settings and any matching tested integration. If none exists,
leave admission closed. Never restore previously removed automation. Recheck
all grants, holds, destination state and original receipts before resuming.
