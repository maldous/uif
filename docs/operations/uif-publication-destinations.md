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

## Recovery instructions

Review is advisory; self-review suffices. Read existing checks and receipts
without rerunning the original operation.

- **Lost GitHub `develop` merge response** – Read back the develop evidence (reviewed branch head, applicable checks, PR merge, resulting commit, parents and tree). Preserve the original owner and receipt; leave the result unresolved with its original owner if it cannot be confirmed.

- **Uncertain installed revision (Installed software)** – Read the selected version at the actual consumer and compare it with existing build receipts and the previously published version. Preserve the original owner and receipt; leave uncertain results with their original owner.

- **Reviewed source revert vs. restoring a verified prior installation** – A reviewed source revert targets source commits; restoring a verified prior installation targets installed software.

For all cases, consult [Interruption and rollback](../operating-procedure.md#interruption-and-rollback).

UIF-120, UIF-130, UIF-159 and UIF-247 hold earlier integration evidence.
UIF-267 and UIF-268 distinguish project checks from publication. A build
receipt alone establishes no release or deployment. If a response is lost,
reconcile the original at its destination before continuing. This inventory
grants no access, release, rollback or activation.
