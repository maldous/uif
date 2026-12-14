# Protected project polling for the commissioned Foo package

The [existing Foo installer](foo-installer-rollout-evidence.md) selects and reverses
the whole release. Project configuration is not an admission, a permission
grant, a claim or a deployment receipt. Morgan's separately hosted wake and
role are independent of Foo's enabled set and health.

### Assemble the candidate

1. Start with the exact selected immutable native workflow, its current
   declaration order, and reviewed project rows. Source the exact Linear
   project slug and private workspace root from their recorded binding and
   readbacks, not names or guessed paths. Match enabled projects to the
   protected authority and provider policy. Keep each root exclusive; don't
   move issue workspaces or credentials. Use existing resolved Linear
   credentials; don't put a key in a tracker row.
2. Call `render_polling_members(baseline_bytes, approved_roster_bytes,
   enabled_names, exact_prompt_bytes_by_relative_name)` from
   [the workflow renderer](../../../tools/delivery/render_protected_polling_workflow.py).
   The roster is a JSON map keyed by approved native project names; values
   are full native project blocks. Use exact `name`, `tracker.kind`,
   `tracker.project_slug`, and `workspace.root`. Explicitly supply
   project-specific prompt references if required. Approve all required
   paths through the existing package review, including the immutable
   prompt closure. This renderer supports the installed inline-state and
   Markdown-prompt format, not a new workflow directory or source format.
   Keep the existing project declarations and capacities unless the release
   explicitly changes capacity. The pinned polling manifest can set
   `max_concurrent_agents` for Foo's shared pool, within its existing
   64-session ceiling. It does not confer provider capacity, bypass shared
   host limits or change per-project limits. Morgan's ChatGPT collaborative
   subtask ceiling is six and is separate from this workflow setting.
   Every project outside the enabled set is configured paused.
3. Include precisely the returned immutable `workflow/` members in the
   existing detached archive; don't copy unreviewed sibling files. Pass
   `polling={members, ledger_source, ledger_path, enabled}` (a dictionary
   with those four string keys) to the
   [forward launcher composer](../../../tools/delivery/compose_forward_normal_launch.py).
   Use the identical workflow members and exact installed `stokowski/ledger.py`
   bytes already in the candidate's package. The existing stable ledger
   path is the one read back from the prior launcher; do not invent a new
   ledger or place it inside either immutable stage. The composer pins the
   supplied inputs, preserves explicit ledger overrides, and passes the
   staged workflow as the normal native argument only after existing startup
   authorization. A paused project owner is visible but never starts native
   cleanup, tracker polling, reconciliation or dispatch from this release.
4. Render the archive, selector and drop-in with the normal recipe, then
   validate effective parser output, first stage, private root, cap, and
   enabled and paused owners using the exact target native package. Exercise
   enabled issue claims and refill with offline synthetic inputs, preserving
   historical results. Verify a configured-but-paused project makes no
   tracker, authority effect, or provider calls. Check that predecessor
   selection keeps the original workflow resolver and same persistent ledger.
   A source test or a matching workflow checksum does not prove production
   selection, authorized writers, or a completed turn.

### Reconcile the selected parser, not just authority enrolment

A project can be registered in shared authority while the selected native
workflow still uses its legacy tracker, or the replacement can be rendered
but unselected. Read the selected launcher's actual workflow with the
installed native parser. Compare the effective project tracker slug,
workspace root and paused flag against the approved roster, and record the
selected source, workflow digest and observed project set separately from the
staged artifact. Never borrow another project's tracker or treat its poll as
proof for the missing project.

If the selected parser omits a reviewed active project, keep that project's
native admission unproven. Re-render the protected candidate from the
approved roster and current enabled list, verify it with the target parser,
then use the existing paired upgrade. Read back the effective selected
configuration and each enabled poll after selection. Keep paused projects
present without starting them. Future projects use the same data path: add
their approved tracker and workspace row, set the intended activation in the
approved configuration, and re-render. No per-project code or hard-coded list
is needed; an unapproved project is not auto-enrolled. This clarifies existing
package qualification and runtime evidence, not a new approval gate.

### Connect standing owner actions

Reuse the existing protected release review and paired installer. Provide
the reviewed client-only `ordinary_owner_ports.py` member through
`--ordinary-owner-ports` and `--ordinary-owner-ports-sha256` alongside the
protected polling inputs. Its `build_ports(unit=..., stage=...)` returns the
async admission notification and synchronous completion notification clients
for that exact release. The native launcher verifies the installed member
before executing it. Leave Control credentials and privileged owners outside
this member; it sends typed hints, not grants, workspace paths or decisions.
The legacy rendering path remains unchanged when no member is supplied.

Where the existing authenticated route between same-host owners is a Linux
Unix socket, the client member can call `native_owner_ports` with the
approved admission and completion endpoints and an independently retained
release binding digest. Use separate listeners and the existing role-owned
resolver for each action. The server's `owner_ingress` only decodes the typed
notification after checking the native peer identity and matching release.
The client checks the server's expected identity. Use a protected listener
location from the current owner record, not a path read from Linear. The
transport acknowledgement is not grant, review or completion evidence; the
existing protected records and authority remain authoritative. A loopback
fixture does not verify that a production listener or resolver is installed.

Mount the existing role-side workspace, provisioning and completion actions
behind the respective already authorized receiver interfaces. Resolve inputs
from protected owner evidence rather than accepting them from native. A
missing or mismatched resolution cannot substitute another issue. A
completion notification is not independent review or an acceptance receipt;
after a lost reply, reconcile the exact retained signal and original with
the existing observe-only completion action. Do not resubmit to recover it.
If the current owner handoff has no verified receiver or resolver, record
that missing interface; do not present a client-only archive as deployable
unattended intake or substitute a generic host command.

When effective readback confirms no standing attachment, or identifies only
a historical one-shot, keep the predecessor selected and follow
[owner-route recovery](../source/agents/ordinary-issue-pickup.md#recover-a-confirmed-unbound-route-before-cutover).
The existing release writer coordinates the native custodian, Control issuer
and independent reviewer to complete only the missing release-bound resolver
and authenticated receiver. Qualify the generated launcher and the exact
proposed authority build together: verify the approved roster and pins, the
owner identity and callable receiver, the exact protected assignment and
grant, the single scoped claim and independent same-original completion
observation without a new send.

Record route qualification before treating the pair as ready. Use the
existing paired registration and upgrade for the accepted archive digest and
authority build, retaining exact predecessor, upgrade original and verified
rollback. Keep detached source qualification, attached route qualification,
pair registration, effective selection and live acceptance separate. This
reuses existing controls and adds no approval or per-poll gate.

### Supply evidence from the existing owner runtimes

Render the Native client member from the reviewed owner/roster/source
binding using the [owner client renderer](../../../tools/delivery/render_ordinary_owner_ports.py).
Pass the protected binding path and independently retained digest, and a
new detached output path. The renderer returns the member pin for
`compose_forward_normal_launch.py --ordinary-owner-ports` and
`--ordinary-owner-ports-sha256`. The binding digest pins the record, not
the self-referential digest of the final archive. The forward composer
consumes its own known, separately pinned launcher preimage; do not
substitute the selected running launcher or patch it in place. A rendered
member is not a mounted owner listener. Use the existing owner
listener and `serve_inherited_connection` for an accepted connection only
where live kernel peer credentials already match the enrolled role. A
socket path owner is not the listener's kernel identity. Where the existing
owner process opens the listener itself, use `open_enrolled_listener` inside
that role, with the protected directory, enrolled group and private process
umask supplied by its host owner. Do not replace stale or foreign sockets.
Fixture listeners cannot establish production custody.

- Native custodian: `bind_evidenced_workspace` uses the approved source and
  exact current Linear/authority scope. `bind_evidenced_workspace_observer`
  returns original workspace evidence without preparing a second checkout.
- Control admission: `bind_refreshing_protected_control_admission` consumes
  authenticated Native evidence together with the current approved policy
  head, scope and claim disposition. Refresh must use the enrolled approval
  authority's durable, rollback-protected head, not a digest calculated from
  the file being admitted. Retain the installed baseline floor across
  restart. A missing head or plan stays unapproved; never mint approval from
  a tracker state or fall back to an older envelope. The transport reply is
  not assignment evidence. For a lost grant response followed by an exact
  live claim, use `mount_claimed_provisioning_observer` in the existing
  enrolled Control recovery path to verify that original without fresh
  admission, grant or publication.
  Use `OrdinaryAdmissionEvidence.from_owner_observations` to join the
  authenticated native scope receipt to the independent current authority
  issue observation. The reader's digest cannot supply eligibility, the
  claim disposition, or the epoch. The native callback observes a retained
  original receipt; do not wire the async native reader into the synchronous
  admission check or accept evidence from the notification.

- Control completion: `bind_evidenced_completion` reads the independently
  authenticated reviewer verdict. Obtain the protected original from the
  existing native custodian, using `read_only_completion_inputs` with the
  exact retained signal. Keep private files under the native identity.
  Read the original owner receipt after an uncertain attestation.
  Connect each enrolled owner's existing tick to the separate
  `bind_reviewer_completion_recovery` and `bind_control_completion_recovery`
  actions. Read retained originals from
  `bind_native_completion_recovery_source` over the Native page inlet/client
  (`bind_native_completion_page_ingress` and `bind_native_completion_page_client`).
  Use one inlet per enrolled peer, a request page limit no greater than
  `COMPLETION_READ_LIMIT`, and carry the returned cursor. This limits a
  transport reply, not the agent pool. A held row stays held; the same
  attempt can be observed without replaying its notification, starting
  another evaluator run, or reissuing a reserved Control effect.

Verify the approved native mount and effective project workspace root before
preparation. A prepare ACK is transport only: Control must consume the
authenticated exact custody receipt from the native observation action,
bound to source, issue, attempt and workspace identity. A retained local
result notice likewise does not show delivery to an independent reviewer.
Recover the original notice and result without resending, and read back a
late verdict only from the distinct enrolled reviewer. Verify distinct
effective OS principals and protected custody; role aliases under the same
principal cannot qualify independence. Apply the same proof distinctions to
the existing hosted owner interfaces without depending on Foo-local
transport. See [handoff evidence](../source/agents/ordinary-issue-pickup.md#distinguish-handoff-evidence-and-independent-verdict).

The installed providers must have explicit custody and scope readbacks.
Adapter construction, a working socket and a test result do not authorize
an issue, certify a result or prove that the production providers are bound.
Do not add another queue, approval or hosted dependency on Foo.

### Commission the existing independent reviewer

Finding a separate service account is not finding a standing review service.
Read the current protected role-launch record and verify the role's permitted
input, execution profile, effective principal, supported invocation and
write custody. A finite historical review or a profile that requires an
already written report is not a no-write completion route. Record a distinct
principal with unverified or absent standing authorization separately from an
identity that is missing, aliased, or shares the executor's write custody.

Where the current owner record already permits the standing role, bind the
existing principal to the protected exact-result reader, independent
evaluation and immutable verdict journal. Connect the existing Control
lifecycle to that verdict and verify the actual role and original receipt
under the exact release binding. Reuse these same operation-scoped actions
after restart. If the role record is historical-only or lacks required
authority, preserve it and identify the exact unsupported input or role
authority. Do not create another identity, widen credentials, reuse a
historical approval, or substitute a self-review to unblock selection.

Use `bind_ordinary_review_worker` within the installed independent
reviewer. Give it the existing authenticated exact-result and evaluator
submit/observe interfaces, pinned to the reviewed evaluator profile. It
reserves a stable run identity before the first submission. On replacement
it reads the same run or the retained receipt, never launches a second run.
A verified positive or negative evaluator result is retained separately
before the verdict writer advances. Do not bind a fixture evaluator or infer
a positive verdict from an acknowledgement.

If the protected role registry points only to the historical written-report
profile, keep that profile and its originals intact. Register a separate
no-write profile under the existing enrolled reviewer and its pinned guard,
privilege dropper, runtime and resource controls. Use the fixed
`register_guarded_profile` action in that role's private custody with the
canonical reviewed bytes and separately retained approved fingerprint. The
action creates no role, performs no evaluation and does not replace a prior
profile; reconcile an interrupted invocation with the same bytes and pin.
Independently use `read_registered_guarded_profile` to confirm it. For a fixed
carrier, invoke `python -I -m uif.stokowski_cloudflare.review_profile_bootstrap`
with `register` or `verify` and the owner-controlled `--config` and
`--config-sha256`. The protected `uif.review-profile-bootstrap/1` envelope
binds the enrolled reviewer identity and UID, distinct native UID, private
review custody directory, canonical profile and profile pin. The carrier
pins the configuration separately; no issue or notification supplies it.
This action writes or confirms only the profile and does not run a provider
or produce an evaluation receipt. Bind the existing host
runner in `read-only` mode through
`bind_registered_guarded_review_worker`. It reads the canonical
`ordinary-no-write-profile.json` from the existing private reviewer custody
and checks its fingerprint against the separate protected commissioning
record before binding. Merely binding the worker does not run an evaluator
or create a receipt. Preserve the exact approved workspace and attempt roots,
model and effort; the existing guard prepares the exact
request, and the authenticated evaluator observer reads the same original.
A runner return code or transient reply is not review evidence. Only the
verified matching evaluator receipt can become the independent verdict.
This is a new use of the existing protected role, not another identity,
scheduler or approval gate.

For live acceptance, observe the existing release authority and same native
runtime. Prove an authorized source-bound admission and shared claim for each
enabled project, not just candidate discovery. Missing private assignment or
authority grant remain separate diagnostic outcomes. Do not promote issues,
issue replacement grants, or replay uncertain originals to make a check pass.
