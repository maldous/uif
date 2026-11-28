# Authenticated Windmill webhook for guarded Stokowski idle

This runbook covers the temporary guarded-idle bootstrap and its one-shot
start. After the marker is consumed or expires, retain the original and its
receipts for readback. Use the [normal commissioning procedure](foo-installer-workflow.md#commission-the-normal-stokowski-release)
to select the commissioned profile. Routine restarts then use that profile
and its authenticated startup check.

This is an alternative to the existing signed workflow, not a reinterpretation
of a signature. The fixed, private Windmill endpoint's existing execute ACL
is approval. The endpoint has no arguments. Its internal `WM_JOB_ID` is audit
context, not approval or the release deduplication key. Expose no anonymous
trigger or caller-selected Bash. Keep ordinary root-maintenance privilege
separate from the operation's fixed arguments; this does not claim to protect
against an already trusted administrator intentionally selecting generic root.
The alternative uses the existing stopped/idle guards and may not run
inference, alter claims, or publish.

## Before a first install

Use the existing authenticated Foo root maintenance transport and run
only the exact reviewed maintenance invocation. Verify the isolated
interpreter and before execution verify the immutable maintenance
entry source and its two reviewed module bytes in root-controlled,
non-writable, regular single-link custody. Do not import or execute the
UID1000 detached artifact. The root-controlled preparation directory is
`/var/lib/uif-stokowski/idle-bootstrap-input/`:

- `guarded_service_upgrade.py`: exact independently accepted controller bytes.
- `install_guarded_idle_bootstrap.py`: exact independently accepted installer bytes.
- `bootstrap-pins.json`: the fixed reviewed deployment configuration (not a
  webhook request), with the original operation ID and four digests below.
- `bundle.tar`: exact independently accepted idle closure,
  including its fixed launcher, idle config and pinned interpreter.
- `quiescence.json`: existing fresh zero-inflight, children-gone, no
  unresolved-operation witness for the exact parked unit. No credentials.

Execute the exact reviewed `config/windmill/source/launch_guarded_idle_bootstrap.bash`
body in the existing authenticated root maintenance transport, **without
arguments**. Its isolated Python runs from the reviewed launcher body, checks
both fixed leaf paths and ancestor custody, hashes their bytes before import,
compiles the same verified bytes, then calls
`install_guarded_idle_bootstrap.install(BootstrapApproval(...))`. Protected
configuration fields are `operation_id`, `controller_sha256`, `bundle_sha256`,
`launcher_sha256`, and `config_sha256`. The launcher verifies that its own
compiled controller pin matches the protected configuration. Never execute
the root helper from the UID1000 detached stage, pass webhook arguments into
it, or accept arbitrary file paths.

Read-only preflight: observe `systemctl --no-pager cat stokowski-foo.service`
and its exact stopped properties via the current guard's `stopped_unit_sha`
before writing; compare the known parked unit preimage, absence of the
parked and idle markers, and check only exact prepared hashes. These checks
do not write a selector or establish that a start occurred. First protected
write flow: install the fixed loader and lock, preserve parked selector,
seal stage, install fixed drop-in, and verify exact retained bytes. The
installer never reloads or starts. The normally required maintenance reload
and effective unit hash readback follow existing custody procedures. Preserve
the old unit and drop-in. An independent review of the exact effective unit
and stage supplies the existing `review.json`; do not mint it from the
installer output or reuse a stale witness.

## Private guarded-idle invocation

Mount the Windmill entry using `bind_webhook` and a fixed trusted carrier
that invokes the protected Foo composition, never the generic command
argument. The trusted Foo composition binds
`guarded_service_upgrade.bind_private_webhook_idle(FixedWebhookIdleStart(...))`:
stable original operation, reviewed source head, review hash, bundle hash,
and selected-stage hash are pinned in protected configuration. It issues a
distinct Windmill apply receipt, selects the exact idle stage under the
existing selector lock, releases the lock before systemd activation, and
lets the existing systemd prelude consume the protected marker for that
unique invocation. It never makes legacy signed records. Verify original
apply/start/consume receipts, active unit's exact PID/invocation and idle
health status. A new Windmill delivery reads or reconciles the original
effect instead of replaying it. Unknown results remain reconciliation only.

### Existing owner-only carrier

For the protected no-argument Windmill action, compose
`bind_webhook(bind_foo_transport(wmill.Windmill()))` using Windmill's in-job
authenticated SDK. The only supported bridge is the existing owner-only
`u/admin/foo_root_jobs`, called asynchronously with one fixed isolated Python
command; the sole variable is its validated internal audit UUID. The receipt
contains the bridge job IDs and says **submitted**, never active. Inspect those
same original identities after interruption or lost acknowledgement. The
canonical root-side operation is the one already pinned in private config,
not the variable Windmill ID.

Maintenance must install and verify exact reviewed receiver bytes as a
root-owned regular single-link, non-group-writable file at the fixed
`/var/lib/uif-stokowski/idle-upgrade/private_windmill_idle_receiver.py` path,
and place `private-windmill-idle-pins.json` in the same custody. Its fixed
fields are original operation ID, reviewed source head, review/bundle hashes,
and selected-stage hash; no approval or command is accepted from the caller.
The receiver hashes its protected controller before compiling its same exact
bytes, and calls only the private guarded idle controller. Never put a
different actor in the bridge ACL; this transport does not isolate against
the same trusted administrator intentionally invoking root directly.

### Mount the Windmill SDK at module scope

Build the deployed Python body by keeping the exact reviewed
`config/windmill/source/guarded_idle_webhook.py` first and appending
`config/windmill/source/guarded_idle_webhook_mount.py` as the module-level
mount fragment. The fragment is not a standalone runnable. Its module-level
`import wmill` enables dependency discovery before running the no-argument
`main()`. Do not move the import inside `main`: Foo's first mount failed with
`ModuleNotFoundError` before submitting any host job. The corrected owner-only,
no-argument mount retained the same fixed carrier and successfully submitted
its original guarded idle operation. This is a dependency-loading correction,
not a change to the webhook ACL, runtime approval, or start semantics.

On an import failure, confirm no child/host submission for that original
before treating the failure as pre-effect. In every other uncertainty, inspect
the same original Windmill/host receipts rather than creating another
operation. A submitted receipt is not a verified idle result.
