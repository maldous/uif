# Pinned Native terminal cleanup port

This is a source preparation for the Python behavior in OpenAI Symphony
[`7cf29df6101706b4348f9194074dc991d51f4fb5`](https://github.com/openai/symphony/commit/7cf29df6101706b4348f9194074dc991d51f4fb5).
The retained Foo Core is externally installed, so the change uses the repository's
existing versioned patch form rather than editing installed files or introducing
a second orchestrator.

`tools/delivery/stokowski-terminal-cleanup.patch` and its SHA-256 manifest target
exact original `orchestrator.py`, `workspace.py` and `runner.py` bytes. The pure
preparer refuses changed, partial or already transformed sources and verifies
all postimages and Python syntax. The companion UIF launcher prologue accepts
only the two exact reviewed Core revisions, including paired workspace/runner
module hashes. Mixed closures are refused. The existing release owner must
include all three Core files and the companion UIF launcher, then update the
complete reviewed closure before selection. Nothing
here installs, starts, changes claims or changes a project pause.

```sh
python3 -B tools/delivery/prepare_native_terminal_cleanup.py \
  --source-directory /private/exact-core-originals \
  --output-directory /private/new-cleanup-candidate
```

The generic Native reconciliation branch is reachable for non-retained attempts.
It now holds that exact attempt, task, claim and slot while cancellation drains;
a replaced task, pending settlement, unverified drain or missing original cleanup
context holds its own reconciliation. The existing retained-recipient branch is
unchanged. The worker callback cannot free the joining reconciler's custody.

Cleanup uses the dispatch's recorded workspace root, actual/prospective workspace
and copied hook configuration. It never chooses a new root after config reload.
The original child and parent device/inode/mode/UID/GID are captured at setup.
Cleanup must match those recorded identities before its hook, then recheck them
afterward. A real directory replaced during worker lifetime is not adopted as
the original. The recorded direct child must be canonical. Removal is relative to the pinned original directory FD;
symlink escapes, replaced directories, changed ownership and superseded attempts
are refused. Failed hooks preserve the directory and custody.

Cancellation of a published legacy runner or hook joins its known dedicated
process group and stream readers. Both pipes are drained concurrently with
process termination, including when stderr was saturated. A timed-out setup
hook also drains before failed-setup workspace removal. Repeated cancellation cannot interrupt that
drain. If a process group remains observable, the outcome stays held rather than
being treated as stopped. This is intentionally conservative for descendants and
unreaped processes. This port is not a complete audit of subprocess creation,
all other legacy timeout/error paths or executor controls.

## Qualification

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:tests/delivery \
  python3 -m unittest test_native_terminal_cleanup_port -v
```

The tests load only selected AST methods from the exact pinned Core source into
an offline namespace, never a live owner or service. They require those original
Foo source files; another environment explicitly skips when unavailable. They
use temporary workspaces and one harmless local Python child, with no models,
credentials, remote services or real issue mutations.

Coverage includes configured Native prologue/dispatch on both reviewed revisions
and rejection of mixed workspace/runner closures; no hash guards are mocked to
obtain a pass. Cleanup coverage includes stop-before-hook/removal/release, original root and hooks after
reload, retained claim during drain, canceled reconciler continuation, replaced
owner, settlement/drain failures, unknown cleanup context, directory replacement
and symlink escape. Existing stale/missing retry behavior is tested without
changing its deliberate reconciliation holds.

The canceled-reconciler test does not qualify hard coordinator process death,
crash reconstruction or a service restart. Those require the existing supervisor
and original receipt boundary; a synthetic Python task cancellation cannot prove
them. No durable authority or automatic replacement is added by this port.
