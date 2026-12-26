# Exact-branch deterministic checks on Foo

Use any available authorized client with the required capabilities. Windmill
is retired. No current project check depends on a Windmill job.

1. Reconcile the native Linear scope, existing owner, claims and original
   effects. Verify the accepted repository, branch, commit and tree.
2. Run the project's documented checks as the verified checkout owner in
   an isolated workspace. Respect the project's resource and data limits.
   Record the target, source revision, working changes and terminal result.
3. Recheck the exact candidate and base before publication. Use the
   owning project's protected publisher and verify destination evidence.
   A local check alone cannot qualify hosted CI or a deployment.

## Historical Windmill procedure

The following describes earlier receipts only. Do not invoke these steps
or resubmit historical operations. Preserve uncertain results and original
identifiers under their existing owner.

Where the project uses Windmill for checks, inspect the deployed
`u/admin/project_checks` script and schema in workspace `foo`. Use only
the caller’s existing access. The check cannot grant publication rights,
transfer ownership or deploy to production.

### Former source flow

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

## Project source, checks and handoff

The source profiles and project boundaries below identify each project repository and baseline; they do not establish a live check catalog. The only check catalog documented here is the historical UIF catalog in the next section. Treat other projects' targets as unknown until their current helper catalog and project definitions are verified. Do not infer an action from a profile or a repository name.

| Project | Repository | Baseline branch | Declared build/test action | Unsupported or unknown targets | Artifact handoff and documented destination owner |
| --- | --- | --- | --- | --- | --- |
| UIF | `maldous/uif` | `develop` | Historical catalog lists `check`, `test`, `compile`, `build`, `environment`; verify current catalog. | No lint or publication target in the dated catalog; current targets require revalidation. | Shared project-check receipt remains with original custody; Cloud owns the shared helper. A build receipt is not release evidence. |
| OffMenu | `maldous/offmenu` | `develop` | No current project-check action verified in this checkout. | Current targets unknown. The draft `offmenu-native-upgrade-v1` is explicitly disabled and denies; it is not a build/test route. | Keep private reports and transaction records in OffMenu custody; no upgrade artifact or publication handoff is established. |
| ANQR | `maldous/anqr-v3` | `develop` | No current project-check action verified in this checkout. | Current targets unknown. | Preserve ANQR source and project custody; no artifact handoff or destination owner for check outputs is documented here. |
| CircularQuay | `maldous/CircularQuay` | `feature/initial-implementation` (PR1 bootstrap exception; revalidate) | No current project-check action verified in this checkout. | Current targets unknown; retain the documented eight strict checks and code scanning. | Keep branch-specific source selection and review/publication at CircularQuay; no artifact handoff is documented here. |
| CIX | `cix-project/cix`; `cix-project/cix-operations` | `develop` | No current project-check action verified in this checkout. | Current targets unknown; product and private operations stay separate. | Keep private operations isolated with CIX custody; no check artifact handoff is documented here. |
| Cloud infrastructure | `maldous/aldous-info-platform` | `develop` (ordinary source use), `main` (published infrastructure baseline) | Infrastructure assignment only; no project build/test action is declared here. | Check targets unknown; not a project-delivery-matrix member. | Infrastructure destination and grant require separate verification; Cloud owns the shared project-check helper, not other projects' artifacts. |

Profiles and branches: `docs/agents/environment-profiles.json`, `docs/project-integration.md`. Handoff limits: `docs/operations/uif-publication-destinations.md`, `docs/windmill/reviewed-release-contract.md`, and `docs/windmill/qualification.md`. These references do not prove live qualification or authorize changing settings.

### Historical scope of the result

The 16 November 2026 UIF catalog listed `check`, `test`, `compile`, `build`
and `environment` and no lint or publication target. The current deployed
helper still exposes a UIF catalog on `develop` with
`check`/`test`/`compile`/`build`/`environment` as the only supported targets;
lint and publication remain unsupported. For the other projects listed in the
profile table, the helper now returns a deployed-source catalog but no
validated targets in this checkout. Treat OffMenu, ANQR, CircularQuay, CIX and
Cloud helper targets as unqualified until a future run validates their
catalogs against the documented source branches and custody boundaries.

For the current UIF helper, use only declared setup and the caller's existing
access. Test output remains in its original private custody. A passing
result covers only the exact target, commit and tree examined. Preserve
applicable review and publication requirements. A check cannot release an
issue, change its owner or establish live installation, enable a new target
or change a default deployment route.
