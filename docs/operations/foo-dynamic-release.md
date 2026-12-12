# Foo Native dynamic release overlay

`tools/delivery/render_foo_dynamic_release.py` renders from the exact current
protected launcher, selected Assess owner site, selector, and installed package
preimages. It does not reconstruct installation from the dated source snapshot.
It emits private forward payloads, rollback bytes and an immutable effect manifest.
It neither installs nor invokes an owner, model, claim or publication.

Use an independently reviewed input JSON. Every input object uses
`{"path":"/existing/input","expected":"<independently recorded SHA-256>"}`.
Required fields are `launcher`, `selection`, `assess_predecessor`, and `modules`.
Each module has `relative`, the exact fixed-stage `target`, `installed` (an input
object, or null only for observed absence), and `successor` (an input object).
The renderer retains installed-only files and never copies the complete repository
package over the live installation. Changed package pins in the protected Assess
site and guarded launcher are rebound through their specific reviewed assertions.

Optional independently pinned inputs are:

- `project_scope`: the independently pinned existing three public project fields
  `workspace_id`, `project_id`, `repository`. It is passed separately to the site
  before provider callbacks; it remains usable if both lineage and stock setup
  fail, and confers no account rights.
- `stock_scope`: the existing predecessor's three public projection fields
  `workspace_id`, `project_id`, `repository`. Check these against current Native
  project/workspace readback and Linear. The real stock account, entitlement,
  original and isolation checks remain in the installed owner helper. Missing
  independent scope holds only this stock route; it never causes a runtime
  OpenRouter account read to establish stock project scope.
- `stage_declarations`: schema `uif.native-stage-policies/1`, with `states` mapping
  state names to `role`, `required_capabilities` array and `legacy:false`. Roles
  are `assess`, `author`, `review`, `publish`. These declarations reach the actual
  selected site's workflow-loader policy. Omission retains explicit managed
  defaults, which must cover every actual parsed agent state.
- `delivery_owner`: protected owner source defining one
  `build_foo_delivery_ports(*, composition, orchestration, publication, release)`.
  The final selected site embeds and verifies these exact bytes, requires an exact
  `FooDeliveryPorts`, and joins them before the mixed runtime binds. This is the
  production loader seam for existing independent review, publisher and terminal
  ports. It creates no credentials, publisher custody or Linear authority.
- `normal_with_assess:true`: explicitly selects the source-bound normal lifecycle
  with `allow_assess_admission=True`. Genuine no-write Assess admission remains
  separate from writable Author admission. Default false preserves the accepted
  Assess-only selection. No Author owner is inferred from this option.

```sh
python3 tools/delivery/render_foo_dynamic_release.py \
  --inputs /private/reviewed-inputs.json --output /private/new-candidate
```

`tools/delivery/apply_foo_dynamic_release.py` is a separately reviewed bounded
Native-only bootstrap installer. Before mutation the host owner installs its
exact reviewed bytes under protected root custody. It accepts only the existing
fixed Native stage, selector, protected Assess directory and UIF Python package;
it cannot change service units, Control, local authority, credentials or databases.
The generic deployed Foo `u/admin/foo_root_jobs` runner in workspace `foo` can
invoke that protected installer under the owner's existing scoped authorization.
Use the supported `run_script` transport and preserve its original job identity;
the disabled legacy fixed wrapper is not the route.

Capture an independently pinned `uif.foo-dynamic-baseline/1` record from the
actual current operation using the installer's read-only `live()`, `unit()`,
`workflows()`, `startup_witness()` and `roster_readback()` functions. Its keys are
`holds`, `unit`, `workflows`, `startup`, `roster`. Hold and retry originals appear
only as digests, never copied private identifiers. Native status is tied to the
actual kernel listener and systemd PID/InvocationID; startup journal evidence and
the existing roster reader are independently process-bound. Roster candidates
and observed readers remain distinct from per-attempt eligibility.

```sh
python3 tools/delivery/apply_foo_dynamic_release.py --action preflight \
  --bundle /private/new-candidate --manifest-sha256 "$reviewed_manifest" \
  --baseline /private/current-baseline.json --baseline-sha256 "$reviewed_baseline" \
  --operation-id "$original_release_operation"
```

Preflight is read-only, including for a stopped Native. It checks the immutable
payloads, protected startup/member pins, effective unit and UID, actual loaded
workflow, exact held-original digests, paused controls, zero actual pool
reservations and zero tracked tasks. A stopped preflight reports no live readiness.

After independent review, the sole rollout writer uses the same arguments and
original with the protected installer and `--action apply`. It takes an exclusive
protected installation lock, journals the original, stops only Native, rechecks
custody, installs the complete closure and paired selector, restarts that unit and
verifies selected bytes, process, workflow, original holds and existing provider
sources. Existing POSIX owner/group/mode/access ACL are preserved. New protected
Assess sites use root:user 0440 with no inherited access ACL.

`--action rollback` uses the same original operation and pinned bundle/baseline.
It restores exact predecessor bytes and metadata and restores recorded absence
of new files only after matching their exact postimage/custody. Unknown or changed
bytes are never deleted. Cold rollback after a broken boot requires the same
original's recorded intent and acknowledged stop; it checks protected persisted
workflow/checkpoint hashes before any restart. It does not require the broken
successor's UI. Lost stop acknowledgment or contradictory current state requires
same-original reconciliation. Phase receipts and originals survive failure.
A repeated terminal read validates the baseline and actual selected bytes before
returning the original receipt.

Focused tests include renderer pin/owner/policy negatives, target bounds, changed
originals and pool reservations, partial-write cold rollback after simulated boot
failure, and receipt-only repeated observation. They do not prove live rollout,
full Author delivery, reboot survival or autonomous BAU. Preserve all project
holds and owner publication requirements during qualification.

## Continuing from the selected optional-provider edition

After the incremental release, use `assess_transform:"preserve-selected"` with
independent pins for the actual selected launcher, selector and optional-provider
site. The renderer validates their exact pairing and existing literal project/stock
scope projections. It preserves selected owner source and recovery wiring without
replaying the original private v8 migration. Original v8 inputs stay in custody.

The default successor basename becomes `ordinary_assessment_site.normal-v10.py`;
its predecessor remains untouched and its exact launcher/selector/site bytes are
retained for rollback. Explicit package checks in the selected site can change
only when their exact installed module preimage and reviewed successor are both
supplied. Unknown, mismatched or ambiguous scope/protection anchors are refused.

For a selected site with a duplicate OpenRouter Assess descriptor literal, set
`shared_openrouter_review_owner:true` in the preserve-selected renderer input
and choose an unused successor basename. Independently verify the actual
selected lineage member, its enrolled owner descriptor digest and the existing
Assess worker archive before rendering. The rendered Assess constructor reads
the protected descriptor from the same path and expected digest used by the
already pinned lineage member; it does not use the digest of whichever bytes
happen to be on disk as approval. The worker-archive and credential-epoch
checks remain unchanged. This requires no changes to the reviewer, Author or
the configured free-cost policy.

After a separately authorized selection, read the actual Native invocation,
selected member hashes, and the existing authenticated Assess owner readback.
Check that ordinary OpenRouter Assess no longer reports an owner-descriptor
hold and that fresh exact free offers, if present, appear as Assess candidates.
Use no inference to qualify the mounting itself. An empty catalogue or a held
account is not a usable route, and a fresh roster entry does not prove an
individual dispatch.

Set `normal_with_assess:true` only in the target source/preconfiguration artifact.
An already-normal selected launcher may retain its exact normal lifecycle
anchor in preserve-selected mode. This is not a conversion of a canary intake
or protected owner package. Check the rendered role bindings separately.

To render normal intake, supply the protected `normal_intake` project and
workflow aliases, the reviewed replacement delivery owner package, and the
paired Native launcher and intake-selection module. The renderer replaces
only the known outer issue filter and preserves the selected retained-startup
mount. Core still owns eligibility, dispatch and retry; the new cleanup guard
preserves a workspace when its retained settlement or effects are present.
Do not take out the outer filter while leaving a canary-only owner package
selected.
The resulting source selection preserves genuine Assess admission, while fresh
Author and terminal authority remain runtime prerequisites. A rendered target is
not a coupled Control/receiver/engine installation or full-delivery qualification;
assemble those components under their exact separate manifest and original
operation before any normal selection.

## Coordinated Native, Control, and admission Publisher changes

The Native installer above is not a combined installer. Its rollback restores
Native only. The commissioned normal upgrade commits the stopped Native
selector and drop-in and reports disk/manager observations; its receipt does
not prove Control, Publisher, or startup. Do not use either result as a
combined release receipt.

For the existing Foo-local release and its existing owner path, keep one
operation original and an exact forward and rollback inventory:

| Component | Forward selection | Rollback evidence |
| --- | --- | --- |
| Native | Guarded launcher, selector, protected site and exact module closure | Prior bytes, custody and effective selected unit |
| Control | Enrolled role, protected launcher, pinned site and module closure | Prior bytes, custody, effective drop-ins and enrolled unit |
| Admission Publisher | Protected entry and site, service and socket, scoped Control access | Prior bytes and custody, or verified absence, plus previous socket selection |
| Shared configuration | One protected release/configuration pin for all three roles | Prior configuration bytes and custody, or verified absence |

Preserve the authority database, claims, workspace originals and recovery
journals. They are not rollback payloads. Record the exact current preimage,
including old socket bindings and active release selection. Stage each new
member separately before selection. Qualify the same original and every
rollback member before applying that release. A lost acknowledgment is
reconciled from that original and actual selected state, not from an attempt
to run the operation again with a new identity. An unexpected file or socket
is not safe to replace or remove.

Verify the detached bindings offline. A process running only as the Control
UID cannot qualify Author settlement: that check also requires the actual
enrolled Control service PID. Do not override it in a rehearsal. At service
startup verify the effective selected release on all three roles, Control's
access to the Publisher socket, and Publisher's authenticated read-only
access to Control and Native. Check independent Review and the original
terminal Linear receipt before treating a delivery as complete. Verify the
first exact claim release and automatic pickup of a distinct waiting issue;
the two issues are acceptance evidence, not a production allowlist.

`tools/delivery/rehearse_foo_combined_rollback.py` is an offline file-state
model. It exercises every forward prefix and its reverse continuation,
including creation of previously absent files, and refuses unknown or
non-prefix observations. Its input pins cover file bytes and custody; it
does not capture them or change services. Unchanged anchors or provisional
staged files are not evidence for a missing final replacement.

For the normal terminal port, bind the enrolled effect owner through
`bind_foo_control_scoped_terminal`. It resolves the exact Native-held
Control continuation and verified current Publish claim for the request,
instead of selecting from a fixed issue list. It preserves the enrolled
owner's own guarded mutation and original-operation receipt lookup. The
read-only retired-result site is separate; neither adapter is a Linear
writer or permission to reuse a canary effect grant.

Use `render_foo_control_scoped_delivery_owner.render` to wrap the
independently pinned **normal** effect-owner factory, then pin the returned
bytes as `delivery_owner` for the existing Native renderer. The bridge
preserves the enrolled Review, release-refill and receipt-read ports and
applies per-issue Control validation to Git custody and terminal submit.
Do not pass the canary factory as the normal owner: its separate fixed
grants still apply and it cannot authorize ordinary issues.
