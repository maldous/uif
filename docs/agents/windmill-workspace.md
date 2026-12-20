# Windmill workspace and access boundaries

Before Foo access, verify the current caller's supported tools, workspace,
schema, target host, actual operating-system account and task-specific grant.
Use only an authorized product interface. Workspace visibility alone establishes
neither host access nor permission to run a job. Keep privileged host operations
within their specific authorization. Run repository Git, setup, builds and tests
as the verified checkout owner. Preserve shared resource limits and project holds.

## Workspace identity

On 2026-11-12 at UIF source `ecfe399acaf8c013a1fa2a68e2879a1fc330b687`,
the observed caller saw one workspace, technical ID `foo` and display name
`Foo`. Confirm the binding before using a workspace-scoped tool. The historical
`offmenu` workspace and the `offmenu-wm` account observation remain provenance.
A connection bound to another workspace cannot be retargeted by changing a
display label. Never bypass missing permissions through another account.

Keep offline recreation separate. Preserve the unselected `workspace.id: null`
and `requires-explicit-target` declarations where applicable. Keep `foo`,
`offmenu` and `admins` protected. Do not infer a workspace rename, repository
transfer, account mapping, SSH identity or credential placement. Retain the
original 2026-11-09 observation, dispositions and source provenance in their
existing custody. Revalidate actual deployment, permissions, capacity and
dependencies for each selected operation.

## Reading historical receipts

Preserve the original operation identity separately from the outer request or
run ID. A successful submission alone cannot establish a terminal result.
After a timeout, inspect the same original and the destination independently
before any retry. A missing record leaves the outcome uncertain. A validation
receipt covers only its declared source and checks. A privileged file read
does not prove access by the intended runtime user.

The following references preserve the scope of earlier observations. They
grant no current access, state change or replay.

- 3 December status and validation — [Root-job receipt](https://windmill.aldous.info/run/01a23ded-1151-63f6-e138-b1249133d380?workspace=foo) · [Project-check receipt](https://windmill.aldous.info/run/01a23dd7-475c-f3e7-2fe8-a4c2a89fbcb1?workspace=foo)
- Earlier activation and separate readback — [Activation](https://windmill.aldous.info/run/01a239b0-00f7-6afa-e801-8cfd36dc89d2?workspace=foo) · [Service readback](https://windmill.aldous.info/run/01a239b3-c9ea-5487-04e2-a3be4adc8762?workspace=foo)
- PR 300 timeout and subsequent verification — [Activation status](https://windmill.aldous.info/run/01a23a40-842e-7bca-5329-a10d505bb154?workspace=foo) · [Native receipt](https://linear.app/maldous/issue/UIF-93#comment-e0fc2aa0-b6c0-42c7-9598-68a9aa11fb2a)
- PR 303 timeout and independent verification — [Original activation outcome](https://windmill.aldous.info/run/01a23b40-3ad5-7561-8a1d-4181f06fcdbc?workspace=foo) · [Independent live readback](https://windmill.aldous.info/run/01a23b43-866f-891c-8bfe-f8a56ad92bc3?workspace=foo)
- PR 297 drain, activation and access correction — [First drain receipt](https://windmill.aldous.info/run/01a239e2-7f48-4402-5f05-814ac43ca6d0?workspace=foo) · [Activation receipt](https://windmill.aldous.info/run/01a239e6-5c61-3744-1867-f60283d8465d?workspace=foo) · [Permission receipt](https://windmill.aldous.info/run/01a239e6-6145-a7ab-c4f3-6cf46b5e9a31?workspace=foo)

The PR 297 records include originals
`uif93-native-source-activate-drained-20261203-v2` and
`uif93-native-source-traverse-20261203-v1`. The first drain timed out.
A later permission correction and process readback were separate observations.
The PR 300 and PR 303 observations likewise distinguished timed-out requests
from later verified results. The original receipts retain the full detail.
