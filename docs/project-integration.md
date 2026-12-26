# Project boundaries

For the reviewed single-native-scheduler candidate, exact tracker IDs, source revisions and retained owner holds, see [shared native scheduler](operations/shared-itervox-scheduler.md). That candidate is not an activation.

Source baselines come from the [environment profiles](agents/environment-profiles.json).
Revalidate the exact Linear project, repository, branch and current grants at
selection. Select one or more project IDs in the Linear tracker filter for team UIF. Each repository needs its own branch, permissions, provider quota and stop controls. Selection alone does not activate a project. For the documented client surfaces, configuration, lifecycle, consent and verification boundaries by product, see [Client integration boundaries by product](operations/client-capabilities.md).

| Linear project | Repository | Baseline | Outstanding evidence |
| --- | --- | --- | --- |
| P-UIF-16 UIF | maldous/uif | develop | Automatic document publication, settlement and refill observed on PRs #371 and #372. Verify source changes separately. |
| P-UIF-18 ANQR | maldous/anqr-v3 | develop | Preserve holds. No retry exception or verified stock intake. |
| P-UIF-14 OffMenu | maldous/offmenu | develop | Project custody and protected publication remain separate. No qualified replacement target or stock release receipt. |
| P-UIF-17 CircularQuay | maldous/CircularQuay | feature/initial-implementation | Revalidate the documented branch exception before any checkout or publication. |
| P-UIF-15 CIX | cix-project/cix and cix-project/cix-operations | develop | Keep current state. No pause, start, restart, dispatch or transfer. Keep private operations isolated. |
| P-UIF-19 Cloud | maldous/aldous-info-platform | current remote develop for ordinary source work; main remains the published infrastructure baseline | Infrastructure assignment only. Historical `project_checks` receipts cover only lint, build and test. Verify separately scoped destination, publisher grant, Site source and activation before publication. |

The five project roles and assigned infrastructure role remain distinct.
No Foo host capability confers project permissions. Treat historical statuses
as evidence only. Review is advisory. Apply [UIF publication checks](operating-procedure.md#publication-checks)
only to UIF. CircularQuay ruleset `26444118` has zero required approvals and
no latest-push approval requirement. Keep its eight strict checks and code
scanning in force. Verify current rules, resolved threads, grants and release
conditions separately for every destination.
