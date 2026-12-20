# Exact-branch deterministic checks on Foo

Where the project uses Windmill for checks, inspect the deployed
`u/admin/project_checks` script and schema in workspace `foo`. Use only
the caller’s existing access. The check cannot grant publication rights,
transfer ownership or deploy to production.

## Normal source flow

1. Reconcile current Linear scope, owned paths, active claims and original effects.
   Work on an isolated project branch based on the selected accepted source.
   Preserve dirty or divergent owner checkouts and accepted test receipts.
2. Commit the bounded change to the correct GitHub project branch and verify the
   remote commit/tree. Native HTTPS Git credentials and the connected GitHub app
   are separate capabilities. An authenticated connector may publish source when
   native push authentication is unavailable; do not borrow credentials or claim
   that a connector commit proves native push access.
3. Read the deployed helper's `catalog` for the selected project. Then call
   `discover` with the exact `source_branch` and a new `operation_id`. Inspect its
   returned Windmill operation with `get_run`. Discovery is source metadata, not
   a successful build or readiness pass.
4. Call `run` with the same selected branch, the discovered full immutable
   `expected_commit`, an explicitly supported `target` and a new operation ID.
   `source_branch` names a branch in the helper's allowlisted project repository,
   not a local path, arbitrary repository or unpinned revision. A moved branch
   refuses the run rather than silently testing different source.
5. Inspect the returned `windmill_job_id` using Foo `get_run`. If the host outcome
   is not terminal, call `status` with the same project and original operation ID,
   then inspect its returned Windmill job. Never resubmit `run` after uncertainty.
   Report the inner target result and its commit/tree, steps and retained receipt,
   not merely a successful wrapper or a running root job.

For the generic connected route, supply `workspace_id: "foo"`,
`path: "u/admin/project_checks"` and put the script parameters under `args`:

```json
{
  "action": "run",
  "project": "uif",
  "source_branch": "docs/example-bounded-change",
  "expected_commit": "FULL_40_CHARACTER_REMOTE_COMMIT_SHA",
  "target": "check",
  "operation_id": "unique-bounded-check"
}
```

The example is a template, not a submitted or reusable operation. Use the actual
full hexadecimal commit, an existing branch and an unused operation identity.
For `status`, omit `source_branch`, target and setup arguments.

## Scope of the result

The 16 November 2026 catalog listed `check`, `test`, `compile`, `build` and
`environment`. It listed no lint or publication target. Verify the current
catalog before relying on any of these operations. Use only declared setup
and existing access. Test output remains in its original private custody.

A passing result covers the exact target, commit and tree examined. Preserve
applicable review and publication requirements. A check cannot release an
issue, change its owner or establish live installation.
