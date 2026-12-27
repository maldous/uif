# Isolated OpenCode delivery

Use the [OpenCode command](../tools/delivery/local/opencode) with a single
[logical provider](../tools/delivery/local/local-provider.json) for normal
UIF work. The command has no default local model or automatic local fallback.
Local models are excluded from this effort, including manual fallback.
Leave their files in custody and their service disabled.

## Which stages use inference?

| Stage | Execution on Foo |
| --- | --- |
| Intake, dependency checks and dispatch | Itervox reads Linear directly. No model ranks issues. |
| Planning, edits, self-review and corrections during a turn | OpenCode uses `pool/uif-tools` for each request. No agent selects a particular deployment. |
| Retry | The same logical route can select another eligible deployment. A new request does not grant permission to replay an external write. |
| Handoff | The worker returns final text through the same route. Itervox records it without a separate summarizer. |
| Host tests, protected publication, destination verification and settlement | Deterministic operations outside the model pool. |

No separate analyst or reviewer runs automatically. A failed host check
does not establish an automatic correction cycle.

The 26 December 2026 Foo gateway starts with an empty model list. An
approved account binding is optional: support for an integration does not
mean an account is enrolled. The gateway discovers and qualifies eligible
models on demand, with no fixed provider priority. A missing binding or
malformed entry must not hide healthy siblings.

Apply these restrictions only to bindings that are present and approved:

- OpenRouter Free deployments, including BYOK, share one zero-budget key.
- Models admitted through the named UIF Workers Free account share its
  allowance, with a hard stop at 10,000 neurons per UTC day.
- The signed-in ChatGPT plan shared with Codex and the direct OpenAI
  Responses API project service identity use distinct credentials and
  allowances, even when they expose the same model name. Direct API models
  must pass linked tool calls and use the linked subscription API grant.

Keep inference at zero spend: no paid fallback, automatic top-up or local
fallback. The prepaid cutoff can lag slightly.
The gateway checks token status, expiry and model availability on demand.
New eligible OpenRouter endpoints receive a public tool check before
selection. If one account family is exhausted, keep the other eligible
accounts available. Preserve unresolved writes; a recovered route may
serve fresh requests without replaying uncertain writes. Keep the title
agent disabled and omit its unused `small_model` override.

## Preserving existing files

OpenCode 2.3.2 uses the same permission for creating and replacing files.
Its native `write` tool can replace the entire document even after a read.
The [worker plugin](../tools/delivery/local/create-only/server.js) changes
the tool description and rejects that call before execution when the path
exists or another creation is in flight. The editor can continue with a
targeted `edit`. New files still use OpenCode's own permission checks and
writer. This does not verify the content of edits.

The launcher mounts the plugin read-only at `/opt/create-only`. Install it
with the matching launcher and provider configuration. Check the hook with
`node --test tests/delivery/create-only.test.mjs` on Node 24. Repeat the
isolated editor check after an upgrade. Retire the plugin when the native
writer can refuse replacement while keeping file creation and edits.

## Dynamic admission

After a new OpenRouter tool check, LiteLLM 1.114.2 uses aapply with ChangeSet refresh_model_info on registration. Concurrent selections share the pending check. The service refreshes metadata from the provider catalogue. Refresh is best effort. Registration alone does not prove usable context, available quota or first live use. Never pin a context limit from the first observation. Keep administrative reads outside the worker.

## Workers Free account exhaustion

When the gateway returns Code 3036 or 4006 with the explicit
"daily free allocation exhausted" message, the entire
Workers Free account is exhausted. This is different from
an unrelated model throttle.

The gateway preserves the exhaustion observation across
restarts and rechecks the account on demand after the native
00:00 UTC reset.

Do not clear the observation, rotate credentials, pay,
manually pick another model, or replay an interrupted
operation. Other eligible accounts continue. A token must
still be valid. Newly discovered Workers AI candidates require
tool capability, no paid-plan requirement, and two successful
synthetic streamed tool calls including continuation before
admission; registration alone does not establish current
availability.

## Normal configuration

OpenCode 2.3.2 runs inside Bubblewrap with only read, edit and write tools.
The build agent returns its handoff as text. Itervox owns the handoff
directory and can synthesize the file from the session summary. The
title agent is disabled because Linear already supplies the issue title.
On the OpenCode-only daemon, set `agent.max_turns` to `1` in
`.itervox/settings.jsonc`. Itervox 0.3.3 otherwise resumes a finished
standalone session while its issue is still Ready. One invocation can
perform multiple model and tool steps. Native retries and operator replies
remain separate. Reassess this daemon-wide setting before adding another
backend. Check the running daemon’s settings layers and issue history
after changing it. A final stop alone cannot establish acceptance.

Verify the executable against SHA-256
`e6543f6e5c39c40971ba38afd1819ac852c29ac735b5a89065d3d148d47f27ad`
in `SHA256SUMS.opencode` under `$HOME/.local/share/uif/local-inference`.
The worker uses socat to reach the account-owned socket `shared/pool.sock`
inside a mode 0700 directory. Expose only chat completions and liveness.
Keep administrative endpoints and all provider credentials outside the worker.
Use a new OpenCode session when changing provider boundaries.

Configure the approved tool routes under one LiteLLM 1.114.2 model name,
`uif-tools`. Apply zero price limits and a zero-budget key with no alternate
upstream or paid fallback. Treat aliases sharing a key as one quota pool.
Use the native Linear title and description for ordinary work in the
selected project. The workflow requires no special heading, summary or label.
Treat ordinary portfolio work as public for model routing. Keep credentials,
sealed records, other projects' material and prior sessions outside the editor.
Repository visibility, publication rights and project holds remain unchanged.
Reconcile any interrupted operation before resuming the original work.

Leave `routing_strategy` unset for LiteLLM 1.114.2. Its default
`simple-shuffle` picks among healthy, eligible deployments for each request.
With no weights configured, this avoids always picking the first deployment
when all are idle. Provider restrictions, shared quota, pre-call checks and
cooldowns still apply. A fresh pick does not authorize replaying an
interrupted operation or retrying an exhausted account.

Allow OpenCode to
supply reasoning effort. Combining it with a gateway reasoning token limit
can cause OpenRouter to reject the request. Keep automatic local fallback off.

For request attribution, match the gateway’s `session` field to the
OpenCode session-start entry in the Itervox log and its Linear issue UUID.
The client supplies `X-Opencode-Session-Id`. Keep this value in the private
access log alongside the gateway call and generation identifiers. Omit
request bodies, header collections and credentials. A resumed session can
span several turns. Neither timestamps nor a session identifier alone prove
the provider outcome. Reconcile missing generations against original
receipts before retrying.

## Scoped worktrees

Scratch mode rejects Git checkouts. For the managed case, Itervox uses a
dedicated clone with worktrees at `$root/workspaces/worktrees/ISSUE-ID`.
The outside launcher must be under operator control. The assigned worker
must have read authority for the entire clean source tree. The model gets
read-only access to that tree with the Git and agent metadata masked and
writable access limited to `docs`, `src/uif` and `tests` in the isolated worktree.
The launcher checks additions, edits and deletions of regular text files
across those roots. Keep credentials, agent configuration, executable mode
changes and repository metadata outside the patch. The editor still has
only read, edit and write tools. Use write for new files. Both editing
tools share the same edit permission and writable roots. A resumed
session can amend its own unpublished
candidate while the original base remains current. The launcher verifies
the cumulative tree and changed blobs before handing off one private commit.
Keep the entire candidate private
until its paths, content and behavior have been checked against Linear.
Run candidate tests in isolation without operator credentials. A private
commit alone establishes neither public suitability nor delivery.

For UIF, [native Linear eligibility](operating-procedure.md#native-uif-pickup)
is standing project permission. At pickup derive the branch
from the current Linear suggestion and the files and acceptance criteria
from the issue. Start a clean, isolated worktree from fresh remote `develop`.
Use the sandboxed editor. Do not require a separate issue
grant, plan, profile, manual checkout or issue-specific Git configuration.
If scope is ambiguous or conflicts with a hold, preserve the original and
defer that work.

The earlier disposable fixture pinned origin, branch, base and path in
four issue-specific Git settings. Those settings belong to the test record.
Configure the worker clone once with the intended Git author identity,
hooks, remote URL and existing project controls.
For the public UIF repository, leave the fetch URL at
`https://github.com/maldous/uif.git`. Use a private bare repository as the
sole push destination on the dedicated worker clone. Use full history. A
shallow push to an empty bare repository was rejected. With a fresh private
root and an already authorized worker clone, configure it once from that clone.

```sh
umask 077
test ! -e "$root/outgoing.git" &&
  git init --bare "$root/outgoing.git" &&
  git remote set-url --push origin "$root/outgoing.git"
git remote get-url --all origin
git remote get-url --push --all origin
```

Verify both results before admission. Keep GitHub credentials, credential
helpers and the forge CLI out of the daemon environment. Only the publisher
has GitHub write access. A daemon push now stages a candidate privately.
Itervox can report PR creation unavailable. Reconcile the staged branch
with the original issue and current scope before publishing. Never forward the
later worktree handoff commit. On rollback keep the stage in custody and
leave admission off until the verified settings are restored.

Compare the active checkout with the exact remote `develop` revision before
inference and again before committing. A fresh pickup must match the
current remote `develop`. An explicit resume requires the original
private tip on its current sole parent. During an existing turn the
launcher may retain the captured parent after verifying it remains an
ancestor, and it never rebases that stage locally. Missing project
settings, dirty starts, unexpected tool failures, missing stop events
and out-of-scope paths still prevent success. Reconcile failed attempts
in place. A commit receipt alone cannot prove task quality. Do not remove
worktrees or session evidence to clear an error.

On routes with the paired guarded launcher and scheduler, a fresh first edit may
advance to a newer base before commit. The original editing run, active tracker
authority and exact staged patch must still match. The newer tip must descend from
the original base, and no intervening commit may touch a scoped path, even if a
later commit reverted that change. The scheduler rechecks the single-use grant
before commit. Stop on drift, unrelated local changes or another base advance.
Verify the resulting commit has the refreshed tip as its sole parent and preserves
the scoped patch. An interrupted advance requires reconciliation of the original
marker. Never replay inference to clear it.

A clean report can use the native Itervox handoff without a project commit.
The launcher rechecks the source and refuses a pre-existing staged branch.
Itervox skips the push when it resolves the base and verifies there are
no new commits. If either check fails, inspect the private stage. Its local handoff
may still create a metadata commit. Verify the report against the requested
evidence before settlement. An empty diff never proves an implementation
request complete.

## Limits, recovery and rollback

The tested command clears inherited credentials and exposes no external network
interface to the model. It rejects arbitrary client arguments, removes
`--auto`, masks top-level Git and Itervox metadata, and denies shell tools.
Only a constrained worktree can produce a local commit. No push, release
or settlement authority is conveyed. A local edit
still requires actual verification. Self-review is sufficient and advisory.
Record failed or unavailable reviews without delaying eligible deterministic work.

Use an absolute command with no arguments for Itervox. On Foo, Itervox
0.3.3 uses `agent.read_timeout_ms=3600000` and `agent.stall_timeout_ms=0`.
OpenCode can stream a response without emitting a complete JSON event.
The native one-hour turn deadline still applies. Keep the shared 64-issue
ceiling, automatic review off and paid fallback disabled.

Queued OpenCode steering needs a resumed turn. When a run ends, Itervox
drops undelivered messages. A retry starts with a fresh inbox. Check the
original run, message and worktree before acting on missing feedback.

Itervox 0.3.3 can mistake a numbered completion summary that mentions
confirmation for a question. If the run stops at `input_required`, read
the actual question. Keep genuine permission requests with the owner.
Never automatically answer or dismiss them.

Match the Linear issue and worktree to the original OpenCode session and
Itervox run. Compare the unpublished candidate tree with the tree in the
host feedback. Check whether the message was queued, delivered or dropped.
The feedback can include a test identifier, line and error category.
If a summary stopped the run and the matching feedback was dropped, use
native input to return the specific finding to the original session.
Preserve uncertain effects and reconcile any mismatch before acting.
Record a manual response as assisted recovery. Verify the corrected tree,
checks and destination before settlement.

Do not nest Bubblewrap inside another namespace that prevents sandbox startup.
Do not relax isolation to make a failing invocation work.

For live intake verify native eligibility and a clean remote base. Confirm
that changes outside the assigned scope are prevented, a trusted
publisher can bind a commit and PR to the exact issue, and conflicting effects
remain serialized through settlement. Itervox can reuse a stale checkout, finish without
a PR and reset attempt numbers after restart. Its dashboard merge action lacks
an expected-head check. Do not use it for promotion.

To roll back, stop new admissions through the product, reconcile active turns
and retain worktrees and session evidence. Confirm the worker subprocess has
exited and the worktree lock is free. Restore the previous verified command,
configuration and matching artifacts together, or leave the route disabled.
Repeat the scratch edit and interruption checks before reuse. Never enable a
hosted provider as an implicit fallback.

## Recover interrupted edits

With [PR #418](https://github.com/maldous/uif/pull/418) and the matching
workflow, an ordinary OpenCode run that ends with a confirmed
`provider.quota` 429 can leave a private, single-use record for unfinished
edits. The observed OpenCode Zen `provider.free-limit` HTTP 429 is distinct
from `provider.quota`. The current launcher only records `provider.quota`
for partial edits. Respect the returned retry interval.
Itervox owns the retry. The next native attempt starts a fresh
model invocation in the original worktree. It can read the preserved edits
without resuming the failed model session. Zen remains outside the live
pool.

The launcher checks the issue identity and revision, task, provider settings,
branch, base, attempt number and file digests. Changed inputs, a published
branch, steered work or an interruption without a matching record require
reconciliation. A read timeout alone supplies no quota receipt. Preserve the
original files and session store. Preserve existing work and reconcile any
other interruption without manual replay. Never fabricate a record or clear
the tree to trigger another attempt.

For rollback, drain active work and restore the matching workflow and
launcher together. Check the effective command and original run history.
Keep the provider exclusions in force. Installation alone does not establish
live recovery.

## Tracker and interruption observations

An isolated Itervox 0.3.3 local tracker accepted a run with no project commit.
The worktree check rejected a subsequent no-change test. A separate worker
then committed and pushed one document to a disposable local Git remote.
PR creation was deliberately unavailable. Itervox nevertheless released its
worker. Keep the native merge action disabled and require a verified PR and
destination before settlement. Inspect the remote commit directly. A later
local handoff commit can differ from the published candidate.

The local tracker test used one slot, automated review off and
`agent.pause_dispatch_when_any_in_state` including In Review. The daemon
must observe the review state at startup and terminal transitions afterward.
Omitting In Review from the polled states admitted the next test too early.
Omitting Done left the previous pause in memory. Polling both and retaining
Done in `terminal_states` held the waiting fixture and automatically picked
it up after the first fixture's state changed. The ungranted worker was
refused before inference. This tests local admission only. Verify the Linear
filter, state transitions and withdrawal against current Linear state. A label
alone does not establish eligibility.

A controlled shutdown left a status and comment in the native outbox. On
restart the tracker received both, with no duplicate dispatch or push.
A separate forced termination while idle tested systemd recovery. Verify
crashes during publication separately. The attempt counter restarted at
zero in a timeout test, so a process-local retry count cannot establish
a durable launch limit.

## Native publication and destination verification

Use [Linear's GitHub integration](https://linear.app/docs/github) for PR
association and team workflow transitions. Include the issue key in the branch
and verify the linked PR on the issue. For partial work use a non-closing
reference such as `Refs UIF-123` in the PR description. Check the effective
rule for the **target** branch. A merge must leave the issue open wherever
additional destination evidence is required. Preserve existing overrides.
If the link or mapping is unexpected, reconcile it before relying on refill.

When `develop` advances before the first push, the publisher can open a PR
with the original head only for an authenticated whole-tree run with no
existing public ref. It verifies that the pickup base is an ancestor of
the new tip and that the intervening changes leave every candidate path
untouched. Preserve the original private stage.

Only the publisher’s own unchanged open PR can use GitHub’s native rebase.
Supply the expected old head and verify ownership, exact file changes and
the resulting tree again. Repeat isolated validation, required checks and
destination verification against the new head. Hold conflicts, changed
ownership and uncertain outcomes for reconciliation.

Use the protected repository's normal merge path. In a trusted publisher
checkout, compare the current base and remote PR head with the base recorded at pickup
and accepted candidate. Verify the complete diff, links, required checks and
their source apps, resolved threads and applicable holds. Pin the head with
`gh pr merge "$pr" --merge --match-head-commit "$head"` only within the
publication grant. Never bypass protection or enable automatic merging.
On an uncertain response inspect the original PR before any further effect.

For a single commit, verify the destination with GitHub and Git. Use the
trusted repository, PR number and accepted base and head from the original
operation or its verified refresh receipt. Stop on any mismatch or incomplete
read.

```sh
gh pr view "$pr" --repo "$repo" --json state,baseRefName,headRefOid,mergeCommit,files
git fetch origin develop
git show -s --format='%H %P %T' "$merge" "$head"
git diff --exit-code "$head" "$merge"
git merge-base --is-ancestor "$merge" origin/develop
```

Set `merge` from the merged PR's mergeCommit OID after verifying the repository,
develop target, exact head and scoped file. Expect the merge parents in base,
head order and the head's sole parent equal to base. Confirm matching trees
and verify the accepted document at the current destination. Record any
required installation and no-effect probe separately. A branch rule cannot
compare these trees or attest an installation.

Record the destination receipt and settlement under the original operation.
Itervox can release a worker at In Review while publication is pending.
Read back the terminal Linear state and slot release separately. An unavailable PR, missing publisher permission or uncertain outcome
keeps the dependent admission on hold.

## What the disconnected runs established

The initial two-document run needed an operator to merge each edit, refresh
the second base and record settlement. In the next run one Itervox slot and
the local model processed two new issues. A separate, temporary publisher
checked the expected document bytes and Git history, merged into a file-only
destination and verified the result. It bound the next base to that merge
and recorded the first outcome through the native tracker API. Itervox
picked up the waiting issue automatically. Both issues reached Done with
an empty outbox and a free slot. No operator intervened between issues.

The publisher knew each expected document in advance. This run demonstrates
local sequencing. Ordinary work still needs acceptance against the issue,
protected GitHub publication and authoritative Linear readback. Keep the
disposable publisher separate from live credentials and repositories.

## Applying the native settings

- In Itervox 0.3.3 put the team and project together in one
  `tracker.filter` group without a label filter. Omit the standalone `tracker.team` and
  `tracker.project_slug` fields when using that group. Run `itervox doctor`
  in the protected environment and compare its matched set with native
  Linear. A settings display alone missed a conflicting filter.
- Verify the issue UUID, owner, project, current scope and blockers in
  Linear. The operator view lacks the full ownership record. Resolve the
  suggested branch at pickup and verify the issue key. The workspace
  uses `feature/identifier-title`. Never rename an existing
  branch to match a new suggestion.
- Keep the client inside its isolated network namespace. In two disconnected
  attempts, adding an outer Itervox process sandbox prevented the inner
  namespace from starting. Bubblewrap failed at namespace creation and
  Landlock denied the UID mapping. Neither attempt published a change.
  Preserve the original attempt and reconcile the tracker before retrying.
- The native issue state operation triggers a refresh. Capture the verified
  destination and settlement evidence before the transition. Read the
  result from the owning tracker and verify slot release separately.
