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

## Historical Windmill receipts

The following describes earlier receipts only. Do not submit or retry retired
jobs. Preserve uncertain results and original operation and job identifiers
under their existing owner. The historical helper was `u/admin/project_checks`
in workspace `foo`; this identifier does not establish current availability.
The check could not grant publication rights, transfer ownership or deploy
to production.

Earlier receipts recorded isolated project branches, accepted source and
verified remote commit/tree. They distinguished native HTTPS Git credentials
from the connected GitHub app; connector publication did not prove native push
access. The helper's observed `catalog`, `discover`, `run`, `get_run` and
`status` operations were historical only. A source branch named a branch in the
allowlisted project repository, and a recorded run paired it with an immutable
commit and an explicitly supported target; a moved branch refused the run.
Discovery was source metadata, not a build or readiness result. Receipts
preserved uncertain outcomes and original operation/job identifiers without
resubmission. Distinguish wrapper status from the inner target's recorded
terminal result, commit/tree, steps and retained receipt; where evidence was
incomplete, leave the outcome unknown.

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
and `environment`, but no lint or publication target. Later observations
also listed only those UIF targets on `develop`. For OffMenu, ANQR,
CircularQuay, CIX and Cloud, former deployed-source catalogs had no validated
targets in this checkout. These observations do not establish current catalog
availability or qualify any other project's targets. Keep their documented
source branches and custody boundaries separate.

Test output remains in its original private custody. A recorded passing
result covered only the exact target, commit and tree examined. Review and
publication requirements remained with the owning project: a check could not
release an issue, change its owner, establish live installation, enable a new
target or change a default deployment route.
