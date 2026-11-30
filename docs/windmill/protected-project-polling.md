# Protected project polling for the commissioned Foo package

The [existing Foo installer](foo-installer-workflow.md) selects and reverses
the whole release. Project configuration is not an admission, a permission
grant, a claim or a deployment receipt. Morgan's separately hosted wake and
role are independent of Foo's enabled set and health.

### Assemble the candidate

1. Start with the exact selected immutable native workflow, its current
   declaration order, and reviewed project rows. Source the exact Linear
   project slug and private workspace root from their recorded binding and
   readbacks, not names or guessed paths. Match enabled projects to the
   protected authority and provider policy. Keep each root exclusive; don't
   move issue workspaces or credentials. Use existing resolved Linear
   credentials; don't put a key in a tracker row.
2. Call `render_polling_members(baseline_bytes, approved_roster_bytes,
   enabled_names, exact_prompt_bytes_by_relative_name)` from
   [the workflow renderer](../../tools/delivery/render_protected_polling_workflow.py).
   The roster is a JSON map keyed by approved native project names; values
   are full native project blocks. Use exact `name`, `tracker.kind`,
   `tracker.project_slug`, and `workspace.root`. Explicitly supply
   project-specific prompt references if required. Approve all required
   paths through the existing package review, including the immutable
   prompt closure. This renderer supports the installed inline-state and
   Markdown-prompt format, not a new workflow directory or source format.
   Keep the existing project declarations and global/per-project capacities.
   Every project outside the enabled set is configured paused.
3. Include precisely the returned immutable `workflow/` members in the
   existing detached archive; don't copy unreviewed sibling files. Pass
   `polling={members, ledger_source, ledger_path, enabled}` (a dictionary
   with those four string keys) to the
   [forward launcher composer](../../tools/delivery/compose_forward_normal_launch.py).
   Use the identical workflow members and exact installed `stokowski/ledger.py`
   bytes already in the candidate's package. The existing stable ledger
   path is the one read back from the prior launcher; do not invent a new
   ledger or place it inside either immutable stage. The composer pins the
   supplied inputs, preserves explicit ledger overrides, and passes the
   staged workflow as the normal native argument only after existing startup
   authorization. A paused project owner is visible but never starts native
   cleanup, tracker polling, reconciliation or dispatch from this release.
4. Render the archive, selector and drop-in with the normal recipe, then
   validate effective parser output, first stage, private root, cap, and
   enabled and paused owners using the exact target native package. Exercise
   enabled issue claims and refill with offline synthetic inputs, preserving
   historical results. Verify a configured-but-paused project makes no
   tracker, authority effect, or provider calls. Check that predecessor
   selection keeps the original workflow resolver and same persistent ledger.
   A source test or a matching workflow checksum does not prove production
   selection, authorized writers, or a completed turn.

For live acceptance, observe the existing release authority and same native
runtime. Prove an authorized source-bound admission and shared claim for each
enabled project, not just candidate discovery. Missing private assignment or
authority grant remain separate diagnostic outcomes. Do not promote issues,
issue replacement grants, or replay uncertain originals to make a check pass.
