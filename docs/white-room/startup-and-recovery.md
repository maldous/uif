# UIF white-room startup and recovery

Reconstruct the minimum facts needed for the selected action, from a clean
destination where possible. Use the [startup template](../agents/startup-template.md)
for the record and the [environment alignment skill](../../.agents/skills/uif-environment-alignment/SKILL.md)
for scoped checks. Start with the [project instructions](../../AGENTS.md),
installed policy and selected project overlay.

## Before dependent work

- Verify the task, live issue identity if applicable, current owner, pending
  effects, holds and acceptance destinations. Use the existing reconstruction
  ledger for source-only reconstruction and keep historical intake closed.
- Verify repository identity, accepted ref, exact commit/tree and authenticated
  remote ancestry through an authorized read. Preserve dirty, untracked,
  divergent and otherwise unique source. Use a separate checkout for recovery.
- Verify the installed policy manifest and digest, actual executor, task-scoped
  authentication and rights, supported toolchain and dependencies, and resource
  headroom. Use the [setup checklist](repositories-and-setup.md) for the chosen
  environment. Test dependencies before relying on them.
- Verify each affected destination separately. Record missing, failed and
  uncertain checks with their precise scope and owner. Continue unaffected
  authorized work.

## After interruption

Use surviving intent, operation and destination receipts to determine the first
unaccepted stage. Reconcile unknown effects under the original identity. A
missing session, timeout or empty local process list establishes no release of
ownership. Before any authorized handoff, exclude conflicting writers and
verify receiving acknowledgment. Keep explicit stops and custody boundaries.

Distinguish exhausted entitlement, authentication failure, transient rate limit,
unreachable dependencies, resource pressure and task failures. A predicted
quota reset establishes no capacity. Preserve checkpoints and resume affected
stages after verifying fresh admission and compatible inputs. Keep the observed
CIX control state and the separate proof programme and Lean hold in force.

Verify installation, idle runtime readiness, real delivery and interrupted
recovery as separate observations. Use the [operating procedure](../operating-procedure.md)
for supported service actions and destination evidence.
