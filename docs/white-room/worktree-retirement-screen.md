# Worktree retirement screening

This is a dry run for a trusted Git checkout. It reads the registry and checks
only candidate worktrees beneath the explicitly supplied project placement root.
It never moves or deletes worktrees or refs. Run the standalone synthetic tests:

    python3 -m unittest discover -s tests/delivery -p test_screen_worktree_retirement.py -v

For a separately approved read-only audit, provide an independently verified
accepted commit and the actual project placement root:

    python3 tools/delivery/screen_worktree_retirement.py --repo /path/to/repo --placement /path/to/project-feature-root --accepted-commit FULL_COMMIT

Repeat --shared-path for known consumers that must remain in place and
--live-ref for each resolved full Git ref. The report holds canonical,
out-of-placement, shared Git stores or known paths, live or locked refs, dirty
or untracked content, ignored evidence, absent registrations and commits
outside locally observed accepted ancestry. It also holds assume-unchanged,
skip-worktree, sparse-index/worktree state, and gitlinks without traversing
their independent object stores. Local accepted ancestry is not proof of
independent recovery. A detached unaccepted object not covered by a named branch or tag
is specially flagged. An accepted, otherwise clear result is only a candidate
for independent review.

An ambient object-directory override or a noncanonical effective object store
is held separately from configured alternates. A linked candidate needs its
own matching per-worktree metadata backlink, not just the expected common
Git directory.

Before any separately authorized retirement, independently verify canonical
remote reachability, acceptance or supersession, object-store custody,
process/mount/service/deployment references, ignored or external evidence,
and the restore path. UI absence or Git's prunable annotation proves none of
these. Recheck immediately before an effect. Never use this report to drive
automatic deletion, branch pruning, or garbage collection.
