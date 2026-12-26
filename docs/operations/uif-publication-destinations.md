# UIF publication destinations

[UIF-268](https://linear.app/maldous/issue/UIF-268) records the dated inventory.
Verify only the destinations required by the current issue. Preserve the
publisher, operation identifier and original receipt for each. Keep private
artifacts and observations with their owners.

| Destination | Evidence for that destination |
| --- | --- |
| GitHub `develop` | Confirm the reviewed branch head, applicable checks, PR merge, resulting commit, parents and tree. |
| GitHub `main`, release or immutable tag | Check the selected release candidate, authorized publisher and remote release or tag under UIF-160, UIF-127 and UIF-218. |
| Private wheel | Match source, built bytes, digest and build receipt. Verify registry publication separately when requested. |
| Installed software | Read the selected version at the actual consumer. Preserve the previous version, current ownership and pending operations. |
| Instruction bundle | Check the selected manifest, installed files and evidence that the intended consumer loaded them. |
| Shared project checks | Verify the [exact source and target](project-checks-source-branch.md) and retain the original result. Cloud owns the shared helper. |
| Private plugin | Reconcile source and package identity with the actual installed connection and grants under UIF-211. |

## Per-channel evidence record

Record one entry for each destination channel in scope; mark other known channels unselected. Use only non-secret environment details. Mark a channel or field **observed** only when its value is supported by destination evidence; use **unknown** when it has not been confirmed, **unsupported** when the destination does not expose that evidence, and **unselected** when the issue does not require that destination. Record the value alongside any observed status. Mark a digest not applicable when there is no applicable artifact. Do not treat unknown or unsupported as success.

For each channel capture: status; non-secret environment; exact publisher identity; observed timestamp (with timezone); destination identity; source revision; artifact digest when applicable; and evidence locator (for example, the original receipt or destination record). Preserve the original receipt and owner; do not substitute a build receipt for destination evidence.

Illustrative incomplete example — no deployment result asserted:

| Channel | Status | Non-secret environment | Exact publisher | Observed timestamp | Destination identity | Source revision | Artifact digest | Evidence locator |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Installed software | unknown | `<environment not recorded>` | `<unknown>` | `<unknown>` | `<consumer not identified>` | `<unknown>` | `<not recorded>` | `<receipt locator not supplied>` |

## Recovery instructions

Review is advisory; self-review suffices. Read existing checks and receipts
without rerunning the original operation.

- **Successful run in In Review with no source stage** – Match the original
  issue, delivery mode, run, branch and requested paths. A report delivered
  for report-only work needs no source stage. A worker report that all requested
  paths were outside its writable scope does not make implementation report-only.
  1. Compare the run's committed tree with its base at the requested paths.
     Look for a `publicationPending` stage receipt that matches the run, branch
     and committed revision. Neither worker success nor In Review establishes Done.
  2. Before any correction, check pending writes, the remote branch head and
     the PR for that branch. Leave uncertain writes or conflicting evidence
     unresolved with the original owner; never repeat an uncertain write or
     invent a stage.
  3. If those checks confirm no committed delta at the requested paths, no
     matching stage and no pending or published change, preserve the original
     issue, run and evidence. Keep settlement closed and route a linked
     correction through the existing qualified owner for those paths, subject
     to existing holds.

- **Lost GitHub `develop` merge response** – Read back the develop evidence (reviewed branch head, applicable checks, PR merge, resulting commit, parents and tree). Preserve the original owner and receipt; leave the result unresolved with its original owner if it cannot be confirmed.

- **Uncertain installed revision (Installed software)** – Read the selected version at the actual consumer and compare it with existing build receipts and the previously published version. Preserve the original owner and receipt; leave uncertain results with their original owner.

- **Reviewed source revert vs. restoring a verified prior installation** – A reviewed source revert targets source commits; restoring a verified prior installation targets installed software.

For all cases, consult [Interruption and rollback](../operating-procedure.md#interruption-and-rollback).

UIF-120, UIF-130, UIF-159 and UIF-247 hold earlier integration evidence.
UIF-267 and UIF-268 distinguish project checks from publication. A build
receipt alone establishes no release or deployment. If a response is lost,
reconcile the original at its destination before continuing. This inventory
grants no access, release, rollback or activation.
