# Windmill workspace and MCP routing checkpoint

Coordination checkpoint: 2026-11-12, against UIF source
`ecfe399acaf8c013a1fa2a68e2879a1fc330b687`. The existing coordinator reports a
fresh `foo_workspace_list_workspaces` result containing only
`{"id":"foo","name":"Foo"}`. This is the current caller's visible connection
inventory, not a census of every server workspace or proof of host execution.

## Select the actual current route

| Surface | Current scoped guidance |
| --- | --- |
| Generic Foo Workspace connection | Technical workspace ID `foo`, display name `Foo`. Supply `workspace_id: "foo"` to its workspace-scoped tools. |
| MCP endpoint | `https://windmill.aldous.info/api/mcp/w/foo/mcp` |
| Generic root-script invocation | `mcp__codex_apps__foo_workspace_run_script`, with `workspace_id`, `path` and nested `args`. The selected script path is `u/admin/foo_root_jobs`. |
| Fixed legacy wrapper | `mcp__codex_apps__windmill_foo_root_chat_foo_root_jobs` still advertises workspace `offmenu` and a disabled label. It has no workspace argument. Do not invoke it or add an invented workspace parameter. |

Discover each caller's actual tool surface and schema. A successful generic
connection does not retarget the fixed wrapper, change its grant or establish
its availability in another agent. Repair or republication of that wrapper
belongs to its existing owner and is not performed by this guidance.

The generic call shape nests the runner's actual parameters under `args`.
For example, a separately authorized status read uses the original job identity:

```json
{
  "workspace_id": "foo",
  "path": "u/admin/foo_root_jobs",
  "args": {
    "action": "status",
    "job_id": "<original-job-id>"
  }
}
```

The deployed runner protocol declares `action: run | status | cancel`,
`command`, `cwd`, `job_id`, `timeout_seconds` and `receipt_mode:
full | metadata`, as applicable to the selected action. A job ID is a stable
original identity, distinct from the Windmill request or outer run ID. Status
can report `not_found`, `running`, `succeeded`, `failed`, `timed_out`,
`cancelled`, `cancel_requested` or `unknown`. Use the current Foo grant and
deployed schema for the scoped job. The status example reads an existing
original. The schema has no `run_as` or policy-version/hash argument.
it grants no host command, credential placement or persistent access. Follow
current task authority and the discovered schema. Record an admitted operation's
job ID before submission and reconcile that same ID after an uncertain outcome.
A wrapper response alone is not a terminal host receipt.

On 3 December, the supported Foo connection exposed `list_workspace_items`,
`read_workspace_item`, `list_runs`, and `get_run`. A same-original
`foo_root_jobs(action=status)` call succeeded through Windmill while a
host-direct status attempt exited 1; those are distinct command surfaces, not
interchangeable service readback. The fixed-target `project_checks` readback is
likewise a project-validation receipt, not a service-status or release result.
[Root-job receipt](https://windmill.aldous.info/run/01a23ded-1151-63f6-e138-b1249133d380?workspace=foo)
· [Project-check receipt](https://windmill.aldous.info/run/01a23dd7-475c-f3e7-2fe8-a4c2a89fbcb1?workspace=foo)

## Present and planned deterministic operations

The presently deployed administrative surface is deliberately small.
`u/admin/foo_root_jobs` carries bounded root jobs with the protocol above.
`u/admin/project_checks` runs its fixed project validation catalog and does
not publish, deploy, select a release or grant authority. The historical
`u/admin/uif1313_guarded_stokowski_idle`, `u/admin/uif_status_preview` and
`u/admin/publication_handoff` scripts remain limited to their fixed historical
receiver, preview or metadata-validation purposes. They are not a normal
Stokowski scheduler, a live service status source, a publisher, or recovery
automation. The disabled OffMenu health schedule is not a native health loop.

The following routines are planned for the Foo Windmill MCP. Check deployed
tool inventory before invoking them.

| Routine | Fixed inputs | Required terminal receipt |
| --- | --- | --- |
| Read service | recognized unit and original read ID | effective unit and selected release, PID/restart count, loaded workflow/roster, enabled and paused projects, cap and actual reservations |
| Drain | recognized unit, original drain ID and current release readback | prior enabled lanes, settled active reservations and unresolved original effects, without treating retained report-unknown history as active capacity |
| Restart reviewed release | immutable reviewed release pin, recognized unit, original release operation and completed drain receipt | prior and effective release, queued/reconciled restart, then systemd and application readback |
| Reconcile or roll back | original operation, verified predecessor where applicable and readback target | retained mismatch or uncertainty, selected effective release and a durable terminal disposition |

These routines take fixed recognized targets. They preserve one writer for a
service transition and reuse the same
original ID after an uncertain response. A status or transport timeout requires
readback of that original and the effective service before retry, rollback or
another write. Check both the terminal host action and the live application
result. For example, the separate prepared-author activation and readback
identified the exact service and selected release. [Activation](https://windmill.aldous.info/run/01a239b0-00f7-6afa-e801-8cfd36dc89d2?workspace=foo) · [Service readback](https://windmill.aldous.info/run/01a239b3-c9ea-5487-04e2-a3be4adc8762?workspace=foo)

The diagnostic `pool.projects` view lists projects with a recorded slot,
configured cap or pause. Enabled idle projects can be absent. Read the manager,
selected release and authoritative top-level `projects` roster before
classifying startup. After a restart, read the durable Linear hold and native
dashboard separately. The dashboard repopulates as intake examines candidates.

Reserve separate bounded observation windows for drain, the unit's configured
systemd stop/start timeout, and post-start service readback. On a helper
timeout, reconcile the exact invocation, old and new PID, ready endpoint, and
original effects before deciding whether to continue or hold the same original.

For PR #300, the helper began its 34-second health wait after queuing an
asynchronous restart. The unit's stop timeout was 90 seconds. The helper
timed out, and direct readback verified the replacement as PID `2974281` with
zero restarts. Native Core posted its receiving record once. SHA-256 readback
matched the prior report and review binding and all eight historical
settlements. [Activation status](https://windmill.aldous.info/run/01a23a40-842e-7bca-5329-a10d505bb154?workspace=foo) · [Native receipt](https://linear.app/maldous/issue/UIF-93#comment-e0fc2aa0-b6c0-42c7-9598-68a9aa11fb2a)

Use top-level `state.projects` for the effective project pause roster.
`state.pool` supplies active reservations and the shared cap. Its project
list includes projects with reservations, a per-project cap, or a pause.
The PR #303 activation helper timed out while looking for enabled idle UIF
and OffMenu in that list. The independent readback verified the effective
systemd command and PID, installed revision, six project states, and eight
retained settlement records.
[Original activation outcome](https://windmill.aldous.info/run/01a23b40-3ad5-7561-8a1d-4181f06fcdbc?workspace=foo) ·
[Independent live readback](https://windmill.aldous.info/run/01a23b43-866f-891c-8bfe-f8a56ad92bc3?workspace=foo)

Before selecting a reviewed release, resolve the unit's effective service UID.
Check that this UID can traverse each parent directory and read the selected
launcher, runtime modules, workflow and other files the launcher needs. Check
execute access for invoked binaries and scripts. Root can verify the same
digests while the service UID still gets `EACCES`. Apply the required access
only to the reviewed release paths and recheck as the service UID. This is a
runtime dependency of the existing activation path.

The first PR #297 drain timed out with admitted reservations and restored the
previous intake. The service stayed on its prior PID. The subsequent activation
`uif93-native-source-activate-drained-20261203-v2` queued the restart. The
journal then showed permission denied opening the selected launcher. The new
release directory had been created with mode `0700` under the root job's
effective umask. Original
permission repair `uif93-native-source-traverse-20261203-v1` verified the launcher
digest while systemd still reported `activating`. The later service readback
observed the PR #297 launcher running as `user` with PID `2729572` and zero
restarts. Preserve each original and verify application behavior separately.
[First drain receipt](https://windmill.aldous.info/run/01a239e2-7f48-4402-5f05-814ac43ca6d0?workspace=foo) · [Activation receipt](https://windmill.aldous.info/run/01a239e6-5c61-3744-1867-f60283d8465d?workspace=foo) · [Permission receipt](https://windmill.aldous.info/run/01a239e6-6145-a7ab-c4f3-6cf46b5e9a31?workspace=foo)

A drain records the exact prior enabled lanes, lets admitted tasks and their
effects settle, and restores those lanes precisely if the pre-switch path
fails. It preserves retained report-unknown history without manufacturing an
active reservation. Restart and rollback keep the shared 64-slot accounting,
keep currently paused projects paused, and leave claim, review, publisher and
Linear authority with their existing owners. The routines add no intake queue,
provider, paid fallback, Cloudflare Durable Object claim path, old recovery
timer, blanket eligibility rule or new approval gate.

## Keep the different identities separate

- The connected routing workspace is `foo`. Historical workspace `offmenu` and
  original job/receipt identities remain provenance; do not rewrite those events
  or use the fixed wrapper as an automatic fallback for new work.
- The desired offline `workspace.id: null` and `requires-explicit-target` state
  describe a separately selected isolated recreation target. They are not the
  connected workspace ID and must not be filled with `foo` to match branding.
  The accepted recreation guard preserves `foo`, `offmenu` and `admins`.
- OffMenu product repositories, scripts, data and compatibility service names
  have their own owners. Workspace branding does not select a rename or transfer
  their ownership. Separately, the current UIF requirement makes active shared
  infrastructure filenames and service/runtime bindings project-neutral. That
  source/deployment migration remains with its existing integrator; product
  identities may remain within explicit optional product boundaries.
- Historical `offmenu-wm` and credential-destination observations do not qualify
  the current Foo execution account, credential placement or native roots.
  Verify those bindings through their existing owner and permitted evidence;
  do not infer a renamed SSH account or a new credential grant.

## Source alignment and qualification remain separate

At the stated source baseline, `config/windmill/desired.json`, its offline
validator and the root-interface expectation in `config/white-room.json` still
contain the older transport tuple. The existing recovery coordinator/integrator
owns their migration assessment, source changes, tests and integration. This
checkpoint does not change or accept those declarations and does not qualify
the OffMenu-only bridge through a generic workspace-name substitution.

`services/morgan-monitor` is absent from this accepted baseline. Its candidate
guidance correction remains with the existing PR21 writer through Morgan; do
not copy that candidate source into this checkout or describe PR21 as adopted.

Preserve the original bytes of `config/windmill/observed-2026-11-09.json`,
`config/windmill/dispositions.json`, `config/windmill/source-provenance.json`
and the dated receipts. Historical exports alone do not qualify active use.
New current evidence belongs in its own reviewed observation; older observations are not
rewritten to claim they captured `foo`. The dated
[white-room discovery](../../technical/white-room/discovery-2026-11.md) and
[instruction-reference feasibility](windmill-instruction-feasibility.md) retain
their historical scope and now point to this checkpoint.

The current connection inventory does not establish the actual Foo credential
binding, native roots, host protocol, runtime state, lock closure, permissions,
execution capacity or recovery readiness. Those checks remain scoped to the
selected operation and existing owner; unrelated authorized cloud work can
continue. No service, backend source, security control, grant, deployment or
live invocation is changed by this documentation.
