# White-room validation

This is executable, read-only **preflight comparison**, not a new scheduler,
lease manager, auto-installer, or service recovery mechanism. It implements a
bounded first part of UIF-247 without waiting for portfolio reconciliation.
It does not claim complete dependency discovery or deployed failover.
The root AGENTS.md remains authoritative, with the preserved detailed
[startup/recovery contract](startup-and-recovery.md). Native Linear is the live
intake; historical ledgers remain provenance and custody evidence.
Use the [repository and setup verification checklist](repositories-and-setup.md)
for actual project mounts/baselines, shared storage boundaries, caller-local
plugins/skills and completed task setup. Saved configurations and submitted
restarts do not establish those facts; the existing inventory/comparator (historical fixture) does
not automatically discover or enforce them.

The [14 November checkpoint](recovery-reuse-20261114.md) records the reviewed
comparison and reconstruction sources. Preserve original operations and verify
which stages completed before resuming work.

## Routing

Current setup and preflight readers should follow:
- Maintained startup/recovery contract: [startup-and-recovery.md](startup-and-recovery.md)
- Native Linear intake and capability details: [operations/client-capabilities.md](../operations/client-capabilities.md)
- Receipt verification instructions: [operations/receipt-index.md](../operations/receipt-index.md)

The earlier **comparator** and **Windmill transport** references in the document are historical fixtures or provenance material; they remain relevant for record but are not active startup steps. Preserve the comparator, its fixtures and all operating controls.

## Language and tooling

Python 3.12 standard library matches the observed delivery environment and avoids
new packages, account grants, model calls and shell dependencies in validation.
Git is needed only for optional local inventory and its isolated fixture test.
No credentials are accepted, saved or forwarded. No CI workflow, scheduler or
service unit is added. Run on each executor independently, using its own files.

```
python3 -m unittest discover -s tests/white_room -v
python3 tools/white_room/inventory.py /absolute/checkout
python3 tools/white_room/check.py --contract config/white-room.json \
  --evidence /private/observations.json --profile cloud --project uif \
  --checkout /absolute/checkout
```

Exit 0 means the **supplied** evidence passed comparison; 1 means failed/unknown
preflight, and 2 means invalid input or an inventory error. `execution_authorized`
and `runtime_readiness_verified` are always false. A valid comparison cannot
acquire a lease, fence an old process, authenticate evidence, grant access or
prevent a concurrent writer. Verify ownership and original outcomes separately.
Do not use this command to trigger publication or service start.

## Declaration and observation contract

`config/white-room.json` distinguishes Foo-only prerequisites from isolated cloud
requirements and names exact discovered Windmill interfaces (historical provenance). Null expectations,
unqualified repository mappings and `discovery_complete: false` deliberately
prevent a readiness pass. Fill them only through reviewed, project-specific
source discovery. This is an incomplete inventory, not permission to redefine
requirements to match the running host. A cloud task requiring Foo data or
Windmill (historical) must explicitly include those dependencies in its reviewed cloud profile.
An unrelated cloud task does not inherit them merely because Foo is unavailable.

Every observation is bound to SHA-256 of canonical JSON of the entire declaration
(`check.digest`), target project/profile, timestamp, source reference, state and
exact observed configuration. States are compliant, drifted, failed, blocked,
unknown and not-applicable. Required dependencies cannot be waived as
not-applicable. Changed MCP aliases are drift, not fuzzy matches. Duplicate
observation identities, missing proof, future timestamps and expired observations
fail closed. Freshness defaults to each requirement's declared 300-second window;
this is an observation validity bound, not a scheduler interval or live lease.

Evidence is operator-supplied input, not an authenticated attestation. Keep real
observations private, exclude secret values/raw datasets, and reference original
operation receipts without copying sensitive command output. `source` is a
pointer for an authorized reviewer, not a URL fetched or trusted by this program.
Use `tests/white_room/test_check.py` for a complete **synthetic** input example.

Recovery input requires current accepted and selected commit, repository, issue,
owner and epoch; fresh remote reconstruction, unexpired ownership, isolated
workspace, preserved recoverable work, prior-owner fencing, explicit supersession,
no uncertain operations, checkpoint disposition and verified remote checkpoint.
A resumed checkpoint additionally binds issue/commit/owner/epoch, compatibility
and its original receipt. A missing checkpoint needs verified absence, not silence.
These are necessary comparisons, not proof that supplied assertions are true.

## Reusable operation-scoped alignment

Use the repository-owned [environment alignment skill](../../.agents/skills/uif-environment-alignment/SKILL.md)
at startup and whenever the execution environment changes. It reuses the current
comparison/recovery contracts while collecting actual source, instruction,
capability/authentication, toolchain/dependency, check and project-constraint
evidence for the next operation. Its uniform categories do not require identical
tools or every product to pass before independent work continues. Readable skill
source, installed/discoverable distribution and actual invocation remain separate
from runtime enforcement or full product compliance.

## Non-destructive sequence

1. Discover current remote GitHub and Linear, existing ownership and original
   operation receipts. Do not infer remote freshness from local tracking refs.
2. Run inventory as the checkout owner, never root merely because transport is
   root. It reads tracked filenames, local refs, HEAD,
   branch, the common Git directory and the worktree registry. Each registration
   includes its recorded HEAD, branch or detached state, and lock/prune flags.
   Dirtiness stays explicitly unknown;
   never reads file bodies or remotes containing credentials, and never
   fetches/resets/cleans. Status/diff are excluded because Git filters can execute
   arbitrary commands; hooks, fsmonitor and inherited Git overrides are disabled.
   Detached or partial/promisor checkouts return an explicit inventory error;
   lazy fetch is disabled and promisor configuration is refused for portability. This bounded
   discovery helper lists registrations without visiting sibling checkout files.
   Reconcile their status, custody and unpushed work separately.
3. Resolve project-specific declarations and all undiscovered entries. Obtain
   permitted live health/configuration observations. Compare deployed script
   source and schema, not only Windmill names or misleading summary labels.
4. Reconcile uncertain effects under their original IDs. Retain dirty/local-only
   work; choose a separate clean task checkout rather than rewriting it.
5. Compare evidence with this tool using `--checkout` on the selected checkout
   before editing. This checks its observed HEAD and worktree registration against
   the selected commit in the evidence. Verify dirtiness, repository identity and
   remote acceptance through their own observations. Carry gaps to the current owner.
   Respect the existing project’s rules for
   ownership and effect reconciliation.

## First run on Foo

Run this procedure for UIF before using it for another project. Attach observations
and original operation receipts to the existing task record. Record
the declaration revision, observed time, state, evidence source and responsible
owner for each applicable dependency.

| Check | Evidence to collect |
| --- | --- |
| Agent and checkout | Agent acknowledgment of the parent and project policy hashes, selected repository, accepted remote ref and commit, task worktree and branch, owner, clean status, and disposition of recoverable work. Use the project's accepted baseline when it has an explicit branch exception. |
| Host and toolchain | Actual Foo account and paths, required mounts and access, storage and measured capacity, runtime binaries and versions from the path each service uses, and current provider availability for any selected reasoning route. |
| Windmill transport (historical fixture/provenance) | Effective workspace, deployed script/source/schema/dependencies, eligible worker tags and health, target host and execution identity, and terminal readback under the original job ID. Check project-specific scripts only when the workflow calls them. |
| Prior operations | Verify the current owner, original job IDs, published commits and remaining uncertain outcomes. |
| Publication | Check the exact reviewed revision and the existing publisher’s authority. Verify any published result at its original destination. |

Keep the current operational decision and unresolved dependencies with the existing
owner. A failed shared dependency applies to the projects that use it. Each
project still requires its own accepted source, storage, service, lease and
operation evidence before recovery or admission.

## Recovery test boundary

Unit scenarios cover unavailable Foo while cloud continues, renamed Windmill
(historical), source supersession, owner/epoch conflicts, unresolved ownership,
uncertain original operations, unpublished work, dirty-work preservation,
checkpoint schema mismatch and bound resume. These are pure synthetic comparisons.
An isolated temporary Git fixture verifies inventory preserves file bytes, reports unknown dirtiness, and
never runs configured fsmonitor/clean filters or returns file contents. Running these tests on Foo proves interpreter and
logic compatibility on Foo, **not** actual reboot recovery or distributed fencing.

## Evidence structures

`remote_evidence.ProjectScope` extends the retained UIF/cloud default only through
reviewed repository/ref/project/executor and native Linear UUID bindings. It is
configuration supplied by the integrating owner, not authority inferred from a
task or arbitrary connector response. See the [reader contract](remote-evidence.md).

`tools.white_room.transition.WhiteRoomVerifier` composes that reader with this
unchanged evaluator and a registered `CheckpointRead` at the supported ownership
boundary. It binds current source/issue/owner/generation and verifies the latest
registered checkpoint, compatible metadata/wire version and no unresolved pending
writes. Origin-bound checkpoints retain their original evidence; successor resume
requires an explicit reconciled origin-to-successor handoff, never rewritten
historical ownership. Verify the owner and outstanding operations separately.
`uif.quota_handoff.LinearKey.from_record` and `RecoveryContext` enforce identity
shape and lane/generation validation only: canonical workspace/project/issue UUIDs
are required, malformed or non-canonical UUID text is rejected, boolean
`generation` values are refused, and only `local` or `cloud` lanes are accepted.
`LinearKey.identity` tracks the full workspace/project/issue tuple, while
`claim_identity` keeps the workspace/issue claim boundary; a project change may
alter identity without changing claim ownership. These checks validate the recovery
identity contract, not actual claim possession or authorization. A comparison or
JSON report cannot grant permission to proceed.
