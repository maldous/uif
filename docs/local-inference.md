# Local inference during hosted quota outages

The [local OpenCode command](../tools/delivery/local/opencode) provides isolated
CPU inference for editing and advisory review. It uses no paid
tokens and requires no host model service. Electricity and CPU time are still
consumed. Keep independent deterministic checks running if the model is unavailable.
Preserve any incomplete work and reconcile it before retrying.

## Supported test configuration

| Component | Tested input |
| --- | --- |
| [Qwen3 4B](https://huggingface.co/Qwen/Qwen3-4B-GGUF/tree/bc640142c66e1fdd12af0bd68f40445458f3869b) | Apache 2.0, Q4_K_M GGUF, SHA-256 `7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5` |
| [Ollama 0.40.25](https://github.com/ollama/ollama/releases/tag/v0.40.25) | Linux amd64 tar.zst, SHA-256 `48dae470e2cf4a5d42d36dcf8a9364facef4bd277bf2a7a5e7518a9991d4ef99` |
| OpenCode 2.3.2 | Linux executable SHA-256 `e6543f6e5c39c40971ba38afd1819ac852c29ac735b5a89065d3d148d47f27ad` |
| Bubblewrap 0.9.0 | Ubuntu x86-64, Python 3.12, coreutils, curl and jq |
| [Itervox 0.3.3](https://github.com/vnovick/itervox/releases/tag/v0.3.3) | OpenCode backend, self-review permitted, automatic reviewer off |

OpenCode uses [one local provider](../tools/delivery/local/local-provider.json).
The [entry command](../tools/delivery/local/entry) starts the llama-server
bundled in Ollama on namespace-local loopback. That internal binary is a
version-specific dependency. Recheck it with every upgrade. The regular
Ollama endpoint exceeded the 180-second test deadline. Loading the bundled
server directly allows explicit CPU, context and reasoning settings.
The 4B model used about 5.2 GiB resident at 8,192 context tokens. Allow additional
memory for the client and other users of the machine. Check available memory,
pressure and swap activity before admission.

## Local coding configuration

The shared server can use [Qwen3 Coder 30B A3B Q4_K_M](https://huggingface.co/unsloth/Qwen3-Coder-30B-A3B-Instruct-GGUF/tree/b17cb02dd882d5b6ab62fc777ad2995f19668350).
Verify SHA-256 `fadc3e5f8d42bf7e894a785b05082e47daee4df26680389817e2093056f088ad`
before loading the file as the sole model. On Foo it used about 31 GiB
resident at 8,192 tokens. Reading an implementation and its tests together
triggered automatic compaction and repeated reads at that size. Configure
both OpenCode and the server for 16,384 tokens so both files fit alongside
the tool definitions and output. Confirm actual memory pressure and the
server's reported context after changing either side.

## Sharing a local model

For concurrent worktrees use the same verified model server with a Unix
socket in `$root/shared/qwen.sock`. Keep that directory private to the service
account (mode 0700). Run the server in its own network namespace with
`--offline --no-webui --no-slots --reasoning off --parallel 1 --kv-unified-per-slot 16384`,
alias `qwen` and the socket path as `--host`. Keep the model lock for the
server lifetime. Set `UIF_SHARED_MODEL=1` on the worker service and install
`socat`. Each isolated client mounts only the socket and relays its local
loopback requests to it. The model server queues requests for one inference slot.
Workspaces and session directories remain separate. A shared server does
not create another provider or an independent quota pool.

Without the shared setting the local command still starts its own
single-session server under the same exclusive model lock. Use one mode at
a time. Native turn limits apply to managed work. An individual edit error
can be corrected in the same turn. Only a clean final stop and verified
nonempty change can produce a candidate.

## Provision an isolated evaluation

Use a dedicated unprivileged account and a trusted, immutable checkout of the
launcher outside all candidate workspaces. Preserve previous versions separately.
Set `root=$HOME/.local/share/uif/local-inference`. Create the private root
and its `workspaces`, `empty` and `sessions` directories with mode 0700.
Keep `empty` empty. Verify the three input hashes above against trusted
distributions **before** extracting or executing anything. Put the model at
`$root/qwen.gguf`, OpenCode at `$root/opencode`, and extract the Ollama
archive to `$root/ollama` retaining the bundled CPU libraries and license files.
The test excluded the cuda and vulkan library directories. In the root, record
a trusted installation manifest and protect it from candidate writes.

```sh
umask 077
find ollama -type f -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS
sha256sum opencode qwen.gguf >> SHA256SUMS
sha256sum --strict --quiet -c SHA256SUMS
```

This manifest detects drift of listed files. Preserve the original manifest.
Do not regenerate it after an unexplained change. Retain the trusted release
revision and verify executable permissions and symlink targets separately.

From the trusted checkout, set `runner=$PWD/tools/delivery/local/opencode`.
With an unused scratch directory under `$root/workspaces`, run

```sh
"$runner" --version
mkdir -m 700 "$root/workspaces/example"
cd "$root/workspaces/example"
printf 'Delivery is pendng.\n' > example.txt
printf '%s\n' 'Fix the spelling error in example.txt.' | "$runner" run --format json
cat example.txt
```

Check for completed read and edit events, the actual file contents and no
unrelated changes. A new invocation with `--session SESSION_ID` uses the
same workspace's private OpenCode store. Never infer successful delivery
from the process exit code. Preserve the workspace and original JSONL when
a timeout occurs. A recreated workspace must start with a new session.
Never run two workers in a shared directory. Test only with trusted,
credential-free inputs. Exclude secrets and unrelated source before mounting.
Review the host's read-only /usr content before use.

## Scoped document worktrees

Scratch mode rejects Git checkouts. For the managed case, Itervox uses a
dedicated clone with worktrees at `$root/workspaces/worktrees/ISSUE-ID`.
The outside launcher must be under operator control. The assigned worker
must have read authority for the entire clean source tree. The model gets
read-only access to that tree with the Git and agent metadata masked and
writable access limited to `docs`, `src/uif` and `tests` in the isolated worktree.
The launcher can commit related edits to existing Markdown documents under
`docs` and Python files under `src/uif` and `tests`. It refuses additions,
deletions and mode changes. The parent verifies the remote and every changed
blob before handing off one private commit. Keep the entire candidate private
until its paths, content and behavior have been checked against Linear.
Run candidate tests in isolation without operator credentials. A private
commit alone establishes neither public suitability nor delivery.

For the UIF trial, [native Linear eligibility](operating-procedure.md#native-uif-pickup)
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
inference and again before committing. Missing project settings,
dirty starts, changed upstream, unexpected tool failures, missing stop
events, extra files and lost final newlines prevent success. Reconcile
failed attempts in place. A commit receipt alone cannot prove task quality.
Do not remove worktrees or session evidence to clear an error.

## Limits, recovery and rollback

The tested command clears inherited credentials and exposes no external network
interface to the model. It rejects arbitrary client arguments, removes
`--auto`, masks top-level Git and Itervox metadata, and denies shell tools.
Only a constrained worktree can produce a local commit. No push, release
or settlement authority is conveyed. A local edit
still requires actual verification. Self-review is sufficient and advisory.
Record failed or unavailable reviews without delaying eligible deterministic work.

Use an absolute command with no arguments for Itervox. Set the native read
timeout above cold-start latency (tested setting 240000 ms), one concurrent
worker, no automatic reviewer and no automatic provider retries to paid routes.
Do not nest Bubblewrap inside another namespace that prevents sandbox startup.
Do not relax isolation to make a failing invocation work.

For live intake verify native eligibility and a clean remote base. Confirm
that changes outside the assigned scope are prevented, a trusted
publisher can bind a commit and PR to the exact issue, and the next admission
cannot precede settlement. Itervox can reuse a stale checkout, finish without
a PR and reset attempt numbers after restart. Its dashboard merge action lacks
an expected-head check. Do not use it for promotion.

To roll back, stop new admissions through the product, reconcile active turns
and retain worktrees and session evidence. Confirm the child model exited and
the private slot lock is free. Restore the previous verified command,
configuration and matching artifacts together, or leave the route disabled.
Repeat the scratch edit and interruption checks before reuse. Never enable a
hosted provider as an implicit fallback.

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

Use the protected repository's normal merge path. In a trusted publisher
checkout, compare the current base and remote PR head with the base recorded at pickup
and accepted candidate. Verify the complete diff, links, required checks and
their source apps, resolved threads and applicable holds. Pin the head with
`gh pr merge "$pr" --merge --match-head-commit "$head"` only within the
publication grant. Never bypass protection or enable automatic merging.
On an uncertain response inspect the original PR before any further effect.

For a single commit on the base recorded at pickup, use GitHub and Git to verify the
destination. Supply the trusted repository, PR number, base and head from
the original operation. Stop on any mismatch or incomplete read.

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

Record the destination receipt and settlement under the original operation
before releasing the slot. Read back the terminal Linear state and slot
release separately. An unavailable PR, missing publisher permission or uncertain outcome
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
- Keep the model inside its isolated network namespace. In two disconnected
  attempts, adding an outer Itervox process sandbox prevented the inner
  namespace from starting. Bubblewrap failed at namespace creation and
  Landlock denied the UID mapping. Neither attempt published a change.
  Preserve the original attempt and reconcile the tracker before retrying.
- The native issue state operation triggers a refresh. Capture the verified
  destination and settlement evidence before the transition. Read the
  result from the owning tracker and verify slot release separately.
