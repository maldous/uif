# Windmill workspace and MCP routing

Verify workspace visibility, tool schema and current grants in the calling
session. Keep current routing separate from service and host readiness.

## Select the actual current route

| Surface | Current scoped guidance |
| --- | --- |
| Generic Foo Workspace connection | Technical workspace ID `foo`, display name `Foo`. Supply `workspace_id: "foo"` to its workspace-scoped tools. |
| MCP endpoint | `https://windmill.aldous.info/api/mcp/w/foo/mcp` |
| Generic root-script invocation | `mcp__codex_apps__foo_workspace_run_script`, with `workspace_id`, `path` and nested `args`. The selected script path is `u/admin/foo_root_jobs`. |
| Fixed wrapper | `mcp__codex_apps__windmill_foo_root_chat_foo_root_jobs` still advertises workspace `offmenu` and a disabled label. It has no workspace argument. Do not invoke it or add an invented workspace parameter. |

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
It grants no host command, credential placement or persistent access. Follow
current task authority and the discovered schema. Record an admitted operation's
job ID before submission and reconcile that same ID after an uncertain outcome.
A wrapper response alone is not a terminal host receipt.

Read the existing job through its supported interface. Project validation,
transport success and service status require distinct receipts.

## Deterministic operations

Verify each script in the selected workspace before use.
`u/admin/foo_root_jobs` carries bounded root jobs with the protocol above.
`u/admin/project_checks` runs its fixed project validation catalog and does
not publish, deploy, select a release or grant authority. The fixed
`u/admin/uif1313_guarded_stokowski_idle`, `u/admin/uif_status_preview` and
`u/admin/publication_handoff` scripts remain limited to their specific
receiver, preview or metadata-validation purposes. They are not a normal
Stokowski scheduler, a live service status source, a publisher, or recovery
automation. The disabled OffMenu health schedule is not a native health loop.

For any supported operation, verify its input contract and terminal receipt.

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
result.

The diagnostic `pool.projects` view lists projects with a recorded slot,
configured cap or pause. Enabled idle projects can be absent. Read the manager,
selected release and authoritative top-level `projects` roster before
classifying startup. After a restart, read the durable Linear hold and native
dashboard separately. The dashboard repopulates as intake examines candidates.

Reserve separate bounded observation windows for drain, the unit's configured
systemd stop/start timeout, and post-start service readback. On a helper
timeout, reconcile the exact invocation, old and new PID, ready endpoint, and
original effects before deciding whether to continue or hold the same original.

Use top-level `state.projects` for the effective project pause roster.
`state.pool` supplies active reservations and the shared cap. Its project
list includes projects with reservations, a per-project cap, or a pause.

Before selecting a reviewed release, resolve the unit's effective service UID.
Check that this UID can traverse each parent directory and read the selected
launcher, runtime modules, workflow and other files the launcher needs. Check
execute access for invoked binaries and scripts. Root can verify the same
digests while the service UID still gets `EACCES`. Apply the required access
only to the reviewed release paths and recheck as the service UID. This is a
runtime dependency of the existing activation path.

A drain records the exact prior enabled lanes, lets admitted tasks and their
effects settle, and restores those lanes precisely if the pre-switch path
fails. It preserves retained report-unknown history without manufacturing an
active reservation. Restart and rollback keep the shared 64-slot accounting,
keep currently paused projects paused, and leave claim, review, publisher and
Linear authority with their existing owners. The routines add no intake queue,
provider, paid fallback, Cloudflare Durable Object claim path, old recovery
timer, blanket eligibility rule or new approval gate.

## Keep the different identities separate

- The connected routing workspace is `foo`. Preserve workspace `offmenu` and
  original job and receipt identities. Do not rewrite those events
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

## Source and runtime checks

Compare the selected workspace to the declared transport in the reviewed
configuration. Escalate drift to the existing integrator. Do not substitute
workspace names in an OffMenu-only bridge or alter original observations.
Verify account, runtime, source, permissions, capacity and recovery readiness
independently for each selected operation. A connection listing proves only
what the caller can see.
