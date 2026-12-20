# Foo installer workflow

Use this runbook to resume an existing Foo release without confusing a staged
artifact, a maintenance receipt and an installed application. It documents the
existing boundaries; it adds no approval or runtime condition.


## Start here: first install, routine restart, or cold recovery

| State on Foo | Procedure |
| --- | --- |
| No prior installation or retained service state | Use [normal commissioning](#commission-the-normal-stokowski-release) with the complete runtime and the verified first-install action. A checkout or a built wheel alone is not an installed service. |
| The intended release is already commissioned and its observer answers the authenticated read | Use the [routine restart contract](../operations/business-as-usual.md#commissioning-and-routine-restarts). Verify the selected release and the new invocation's startup receipt. |
| A prior installation or retained state exists, but the observer or its dependent services cannot start | Use [cold recovery](#cold-recovery). A removed unit is not proof that the prior state is gone. Do not attempt a fresh install over retained originals. |

### Cold recovery

The [18 December incident](https://linear.app/maldous/issue/UIF-1348#comment-548163a1-794d-4e7f-9017-825838672020)
showed Control and Probe unable to read the observer, Native unable to
start, and the ordinary Installer waiting on dependent services. The normal
installer procedure is not a recovery route for that state.

- Record the exact selected release, observed service failures and existing
  holds. Keep dispatch paused. Read the terminal result of any uncertain
  original instead of retrying it.
- Verify that the installed release has a documented recovery action and
  that the observer can answer an authenticated read for the current boot
  while Control, Probe and Native are stopped. A prepared wheel, an idle
  instance or a listening socket is not that proof. If no recovery action
  can be verified, record **cold recovery unavailable**; this guide does not
  assert that a cold installer is installed or operational.
- Verify Control and Probe against the observer, then Native after both
  authenticated readbacks, then the ordinary Installer. Reconcile retained
  receipts before dispatch: preserve terminal results and leave unresolved
  originals held rather than replaying them.
- For the UIF-only incident scope, restore only UIF. Preserve sibling
  project holds. Record an eligible UIF job completing and the next eligible
  job being picked up automatically before reporting recovery. The
  historical combined hosted and OffMenu rollout is a separate scope.

## Select and reconcile the exact operation

1. Read [current Windmill routing](../agents/windmill-workspace.md). Discover
   the deployed schema and authenticated operator in the current generic
   **`foo` workspace**. The historical `offmenu` workspace, a direct shell or a
   Foo-local coding session is not a fallback for a denied or unknown action.
2. Name the actual target (guarded idle, verifier shelf, application
   replacement or service start), the sole writer, the original operation
   and reviewed source head/tree. Bind the reviewed artifact/release digest,
   the destination and the actual approved invocation to that target. Do
   not reuse a dated reference as current authority.
3. If an exact original was submitted, reconcile it in its original
   workspace. Check the inner terminal disposition and target readback, not
   just wrapper success. An unresolved acknowledgement, partial write or
   mismatch is a reconciliation case, not a reason to run a new original.
   For a genuinely new, authorized create-only operation, verify that its
   original identifier and fixed destination are unused.

## Choose the existing release path

- **Guarded idle:** [UIF #130](https://github.com/maldous/uif/pull/130)
  documents the established private, authenticated, fixed Windmill carrier
  for guarded idle. Follow the [guarded-idle workflow](guarded-idle-webhook.md)
  and its scoped apply/start receipts. The generic Foo runner transports the
  reviewed maintenance operation; neither its login nor job ID is an approval
  for arbitrary input. Guarded idle is not normal scheduling or delivery.
- **Verifier shelf:** [UIF #129](https://github.com/maldous/uif/pull/129)
  is the prior verifier bootstrap and pinning example. Select the exact
  reviewed fixed maintenance profile: its protected descriptor identifies
  the source manifest, complete closure, fixed destination and release
  digest. Reconcile or confirm an unused original as above. For a new V2
  shelf, use the existing owner-only Foo maintenance transport to invoke
  only the reviewed digest-bound launcher and fixed create-only helper.
  Read back the destination custody, complete closure and installed release
  digest against that same descriptor and original. Retain V1 and prior
  receipts. Never run the ordinary-owner stage as root, overwrite a prior
  shelf or infer a selector or application action. On a lost
  acknowledgement, read back the same original; do not resubmit merely
  because the application is still absent.
- **Application:** Follow the
  [OffMenu native runtime release runbook](https://github.com/maldous/offmenu/blob/develop/docs/development/native-runtime-release-runbook.md)
  and its existing protected ingress. Resolve the actual role custodians,
  exact five-role package, recognized independent review and typed
  `PackageAcceptance` in the already authorized process. The reviewer is
  distinct from the author and package owner. The accepted package, original
  operation, preflight, quiescence, locks, rollback and release/request pins
  must remain joined through the established installer. Neither a working
  maintenance carrier, create-only verifier readback, staged archive nor
  source approval supplies the independent application acceptance.

### Reuse the route, not the original authorization

Previous Foo work established three separate routes. Use their receipts to
identify the right owner, command family and readback. Do not rediscover a
workspace, run a different tool, or rerun a completed operation because a
different target is unavailable.

| Target | Proven route and readback | What to do next time |
| --- | --- | --- |
| Guarded-idle start | The fixed authenticated Windmill mount submitted the [original start](https://windmill.aldous.info/run/01a21437-ea55-94ca-37ae-8c784ee3aad2?workspace=foo); the [host original](https://windmill.aldous.info/run/01a21437-eab1-9f96-6377-3424489d2b81?workspace=foo) belongs to that same operation. The [same-original terminal readback](https://windmill.aldous.info/run/01a21a53-9d93-77ba-2226-19b78ef7da1e?workspace=foo) verified the historical one-shot start, not normal scheduling. Follow apply, start and consumption through the existing [guarded-idle workflow](guarded-idle-webhook.md). | Reconcile an uncertain delivery on its original. A later [failed invocation](https://windmill.aldous.info/run/01a21961-6ba7-dbdd-33f0-4e6176141b62?workspace=foo) and [readback](https://windmill.aldous.info/run/01a21964-6614-4fc3-cb59-43d65b2a686f?workspace=foo) show why a consumed or expired one-shot marker is not a restart path. Do not repeat the parked bootstrap on a selected stage. |
| Verifier maintenance | The [V2 terminal readback](https://windmill.aldous.info/run/01a2193c-5eff-7d43-cb2b-e7a3fd9e1932?workspace=foo) verified both immutable shelves via the fixed create-only maintenance helper. | Reuse the existing maintenance route for a distinct reviewed verifier release; do not treat its receipt as permission to select or start an application. |
| OffMenu application | The [historical installed receipt](https://windmill.aldous.info/run/01a20d73-afb5-a077-96cb-dc15cb247ef6?workspace=foo) verifies the original through the protected package preparation and upgrade flow. The [newer projection](https://windmill.aldous.info/run/01a217a4-8a35-3593-6940-734266fede54?workspace=foo) is not installed evidence. | Match the current selection to its own installed original and role digests through the existing owner-side observer. Do not rebuild or reinstall a confirmed current release solely to obtain a receipt. |

When a receipt is lost, the existing owner inspects that original and its
destination before deciding the next action. Keep this exact route and
readback with the release. If the route no longer accepts the actual
installed state, record the first incompatible step and identify the
reviewed recovery release; do not search for an alternative command that
can bypass the current selector. For a routine restart, use the normal
commissioning path below, not the one-shot bootstrap.

## Stage recovery beside a previously selected guarded-idle release

The parked bootstrap and the old fixed start action are not staging actions.
For an already selected stage, the recovery staging receiver takes **no
caller arguments**. It belongs only in the existing protected maintenance
release, with the reviewed controller and installer siblings that it
checks against fixed source digests. Its protected deployment configuration
identifies the stage-only original, exact current drop-in and selector
digests, and the five reviewed package member digests. The release owner
supplies those inputs through existing custody, never via generic job
arguments. Source presence does not mean this receiver is installed on Foo.

Read back the same original on an uncertain response. A verified
`staged_not_activated` result means the sibling package is complete and
durable; the selected release and effective unit are unchanged. Staging
does not supply the separate recovery host adapter, startup evidence, or
release authority. Do not reuse the old activation original to stage or
start the new release.

## Commission the normal Stokowski release

This is a different operation from a guarded-idle start, verifier maintenance,
or replacing the OffMenu application. Use the [normal operating contract](../operations/business-as-usual.md#commissioning-and-routine-restarts).
The [normal profile renderer](../../tools/delivery/commissioned_normal_service.py)
in [UIF #152](https://github.com/maldous/uif/pull/152) and [#153](https://github.com/maldous/uif/pull/153)
produces launcher and unit inputs only. It does not build the installed
runtime closure, authorize selection, or commission the service.

Use the existing release handoff, recording its current callable actions and receipts:

1. **Release owner and independent acceptance.** Identify the exact accepted
   normal Stokowski runtime closure, including the interpreter, UIF
   wheel, native core and web dependencies. If reusing an installed dependency
   shelf, compare its observed files with the original build and dependency
   manifest through the existing owner and reviewer. A historical launcher
   hash, current inventory, or verified wheel alone does not establish the
   complete release.
2. **Protected installer.** Identify the existing authorized installer action
   for the normal release. Keep its exact original and terminal receipt.
   Verify the installed stage and effective service profile, including any
   inherited hooks, credential input, and service identity. The generic Foo
   transport and the OffMenu verifier shelf do not qualify this action.
   The offline [fixed receiver renderer](../../tools/delivery/render_normal_install_receiver.py)
   pins the reviewed installer siblings and the independently retained digest
   of the canonical selection original. The protected release layout uses
   `/var/lib/uif-stokowski/idle-upgrade/normal-install-v1` with its reviewed
   Python source siblings, `selection-original.json`, `bundle.tar`,
   `selection.json`, and `90-uif-commissioned-normal.conf`. This directory
   and its contents require root custody with no group or world write access.
   The mounted receiver uses `/usr/bin/python3` with isolated flags
   `-I -S -B` and takes no caller arguments. The original pins all three
   artifacts. A detached receiver proves prepared source only. The owner
   must verify the mounted action and retain its same-original result before
   moving to the manager and authority operations.
3. **Shared authority control.** Identify the existing authenticated
   `control` caller for
   [`/v1/control`](../../services/shared-authority/README.md#wire-contract).
   When normal activation is intended, use that action to bind the installed
   stage, native session and commissioning evidence at the resulting epoch.
   Compare the epoch with the installed authority configuration and take the
   prior activation ID from the authenticated control readback.
   Retain the original receipt. The commissioned selection stays eligible for
   routine restarts at that epoch. Each start obtains its own fresh native
   receipt and respects the durable stop state.
4. **Read back normal operation.** Verify the installed revision, process and
   authenticated startup result, then exercise unattended restart and the
   separately authorized work lifecycle. A running process without
   authenticated startup proof is not dispatch-ready.

If an owner reference, callable action, or original receipt cannot be verified,
record the exact missing item and keep unrelated authorized work moving. This
section links existing actions; it creates no role, approval step, or bypass.

### Rebuild Foo with local-only claim authority

Foo's commissioned Native path uses the protected local Unix receiver for
claim and startup authority. Keep that path local when rebuilding; the current
selector filename, `selector-v1/remote-authority.json`, is historical and does
not identify the transport.

1. Resolve the current installed authority record and receiver through the same
   protected owner and selection. For a local-authority rebuild, supply
   `--local-authority-socket PATH PEER_UID DIRECTORY_UID` to the
   [forward launcher renderer](../../tools/delivery/compose_forward_normal_launch.py)
   (also accepted by the [normal commissioning renderer](../../tools/delivery/compose_remote_native_launch.py)).
   The values are the reviewed absolute socket path, receiver peer UID, and
   socket directory owner UID. Read them from the exact enrolled selection;
   don't infer them from a service name or copy them from another installation.
2. Verify the rendered entry selects `uif.stokowski-local-authority/1` and
   passes the exact tuple into `load_guarded_startup`. The local authority
   record carries those same values in `local_socket` and carries neither
   `origin` nor `access_credential`. A missing or mismatched pin, changed
   configuration, or unavailable local receiver is an unsuccessful local
   startup; there is no HTTPS or Cloudflare fallback for that installation.
   Retain only exact digests and approved interfaces in the release record.
   Root-protected enrollment artifacts, account identifiers in generated
   owner members, and credentials remain with their existing custodians and
   must not be put in Git or substituted with test values.
3. Build the closure with the source's local authority and dedicated Codex
   Assess wiring. When any pinned member changes, include its exact new hash
   in the rendered launcher and refresh the commissioned selection and
   release digests through the existing installer procedure. Keep rollback on
   the accepted local-authority closure, not an older remote-authority shelf.
4. Read back the selected digests, the effective Native launcher and its fresh
   authenticated startup receipt over the exact Unix receiver. Reconcile the
   intake state and retained work before and after rollout. Verify a wrong
   pin or missing local receiver does not fall back in a detached test; do not
   disrupt the live authority to test failure. Startup and roster readback do
   not establish that any provider route or Author enrollment has completed
   an end-to-end attempt.

Cloudflare Workers AI is an optional model-inference provider. It is separate
from Native claim issuance, settlement, startup, and recovery, none of which
should require Cloudflare Durable Objects or a Cloudflare Access credential on
Foo's local-authority installation.

### Arm Author on an already selected Foo Assess release

Use `tools/delivery/render_foo_author_overlay.py --arm-existing` against the exact
current commissioned launcher, selector and selected Assess module bytes.
Supply each input's verified digest and the independently pinned Author site
and bridge digests. The renderer follows the single mixed Assess selection in
the launcher (not the historical baseline Assess site), preserves the selected
Assess bytes, and emits a candidate launcher, updated selection and manifest.
Rendering does not install or activate Author.

Generate the private `ordinary_author_runtime_site.py` with
`tools/delivery/render_foo_author_site.py` using the independently selected
enrollment manifest and exact owner callback source. The owner source exports
`build_enrolled_author_inputs` for the selected installation and supplies the
Control decision reader, Native workspace observer, and typed Author sender
ports. The generator is not a producer of those records and cannot convert an
Assess or Review sender to Author. Keep both protected inputs and the rendered
site in existing owner custody, not in Git. Independently verify the rendered
site digest before using the existing arming procedure.

Separately verify the enrolled site's owner callbacks and Author sender
bindings. Keep paused intent and the current local authority. Confirm the
selected launcher and Author receiver from the replacement process before
reporting Author enabled. A later actual attempt still needs its own exact
writable workspace and Control grant; no test invocation is implied by arming.

### Provision the fixed normal installer

The [fixed provisioner renderer](../../tools/delivery/render_normal_installer_provisioner.py)
prepares the installer closure for the existing protected release action.
Supply the exact reviewed installer source siblings, a distinct provisioning
original ID, an absolute input directory, the independently retained SHA-256 of
the owner's canonical `SelectionOriginal`, and the hashes of its three named
artifacts: `bundle.tar`, `selection.json` and
`90-uif-commissioned-normal.conf`. The input directory also contains the source
siblings and exact `selection-original.json`. Rendering embeds the fixed
receiver and its digest; it does not originate or approve the selection original.

The existing authorized root carrier verifies the rendered action's exact
bytes and executes it with `/usr/bin/python3.12 -I -S -B`, with no caller
arguments. The action requires real, effective and saved UID 0, an already
protected parent directory and root custody. It checks the pinned inputs,
canonical selection and archive membership, then creates only the fixed
`/var/lib/uif-stokowski/idle-upgrade/normal-install-v1` closure under its
existing parent lock. It never replaces an existing closure. An identical
retry verifies the retained original and destination and can finish a missing
receipt after directory publication. Conflicting evidence stays held for
reconciliation of that same original.

Read back `.normal-install-v1.provision-intent.json` and
`.normal-install-v1.provision-receipt.json` in the parent directory together
with the exact installed member hashes. `provisioned_not_selected` proves
provisioning only. It neither invokes the installer nor changes the selector,
unit or service, and it issues no activation marker. Continue through the
fixed receiver under the independent canonical selection original, then carry
its separate install receipt and effective unit readback to the existing
control/start handoff below. Provisioning, selection and startup retain their
own originals and receipts.

A `normal_pair_committed_on_disk` result with
`disk_matches_manager_reload_needed` records successful disk selection with a
pending manager action. Preserve that immutable install receipt; use the
existing authorized manager reload/readback path, then retain the independent
`effective_normal_stopped_same_original_observation` for the same selection
original. Same-original manager observation or replay reconciles that committed
selection; it is not a second install transaction. Carry both observations to
control without reprovisioning, creating another install original or starting
the service to refresh a receipt. Effective normal stopped readback remains
separate from activation acknowledgment and native startup.

When the installer returns its verified terminal result, the installation owner
hands the exact release, unit and stage plus the original install receipt and
effective unit readback to the existing control owner. The
[`render_normal_selection`](../../tools/delivery/commissioned_normal_service.py)
output is the on-host selector input. The selector records the absolute stage
path. The normal activation names the stage basename and native runtime session.
The control owner uses the full commissioning evidence to prepare the
[immutable normal activation original](../../src/uif/stokowski_cloudflare/startup_control_original.py).
If the action and its inputs are ready, advance the handoff in the same work cycle instead
of waiting for another status poll. If a separate owner holds the next action,
deliver the exact evidence through the existing release handoff and track the
same original to its terminal result. The installer itself never lifts a stop.

The [fixed normal activation caller](../../src/uif/stokowski_cloudflare/normal_activation_caller.py)
uses the existing control owner's protected Access transport and trusted
installation resolver. The resolver supplies the verified on-disk install
receipt and independent effective-manager stopped readback for the exact
native binding. The caller durably reserves that activation original before
its first submit. After reservation, every invocation only reads the same
original acknowledgment, including recovery from a crash before the send;
an unknown acknowledgment does not reopen submission. The library does not
locate credentials or mount itself into the owner runtime. Verify that actual
mount separately, and distinguish the activation acknowledgment from native
startup and useful service readback.

### Admit the first ordinary issue independently of startup

Archive selection and useful service readback do not admit work. In parallel
with the release writer, the enrolled Control owner prepares one fresh,
eligible read-only attempt from the exact project, immutable issue, source
revision and reconstruction. The native runtime must also have the existing
matching explicit ordinary plan admission with no write roots. The activation
caller and the typed Windmill job dispatcher do not issue issue grants.
For a second project, [verify its exact authority enrollment and issue
fence](../agents/morgan-peer-transition.md#establish-scope-and-fence-separately).
For an ordinary grant that denies comments and uploads, [reconcile the supported no-write
completion separately](../agents/morgan-peer-transition.md#reconcile-a-result-under-a-no-write-grant).

Start from the current release handoff, not a machine inventory. The Control
owner records the supported invocation locator and bound package revision,
the role/commissioned installation readback, the private original directory
locator, and the original receipt locator when issued. Record references,
never credentials or private request contents. The Foo release writer records
the accepted archive and digest, supported installer action, and effective
service and listener readback in the same handoff. Use the existing owners
and receipts; this is not an additional approval or deployment gate.

[The first ordinary grant action](../../src/uif/stokowski_cloudflare/ordinary_grant_caller.py)
is a library, not a CLI. Inside the existing Control runtime, bind the already
authenticated `AccessTransport`, verified Control identity, commissioned
installation digest, and one existing private 0700 operation directory. The
owner supplies an immutable `FirstOrdinaryGrant` from reviewed admission
evidence, including the authorized worker, attempt, expiry and result
retention. The owner-side invocation is:

```python
from uif.stokowski_cloudflare.ordinary_grant_caller import FixedOrdinaryGrantCaller

call_grant = FixedOrdinaryGrantCaller(
    control_transport,
    control_identity=control_identity,
    installation_sha256=installation_sha256,
    original_directory=original_directory,
)
receipt = call_grant(original)
```

This caller only creates an initial grant for one worker and attempt, with
bounded result retention and no comment or upload permission. The authority
validates source scope and refuses to overwrite an existing grant. Do not use
this action for renewals or replacements. Do not move Control credentials
into Windmill, the native launcher, or a peer session.

Retain the original and matching `grant_sha256`. After a durable reservation,
an absent receipt is not proof that no request was sent; observe the same
original in the same directory, including after runtime replacement. Never
remove the reservation or mint another ID to retry. The grant receipt is not
a claim. Separately read the current native ownership through the shared
authority and match the mounted route to that exact attempt before dispatch.

If the handoff provides source, a package, or a historical activation but no
callable Control binding, reconcile the original receipt and its recorded
runtime once. A vanished transient activation is not an invocation locator.
If no supported mount is verified, record **Control action unmounted** and
the missing owner-bound invocation in the existing handoff. The corrective
action is for the enrolled Control owner to mount and verify the action with
the retained transport and durable original directory. Resume from its live
identity and package readback. Do not keep scanning for administrative
details, replay activation, or assume root access is Control authority.
Continue independent release preparation and listener verification in parallel.

### Find or create an enrolled commissioning action

Start with the current accepted install/selection original and its verified
manager readback, then the protected release handoff for the **target**
candidate. Match source/tree, proposed authority build, enrolled project
scope and the independently held owner/source/roster fingerprint. Do not
use the final TAR digest as the input to its own rendered owner member.

1. **Locate.** From that handoff follow the current role manifest and original
   commissioning receipt to the callable invocation. For each native,
   Control and reviewer action compare the installed member/closure pin,
   effective principal, operation scope and candidate to the same record.
   Use verify-only or same-original observe first. A role name, process,
   historical receipt, filesystem root, socket name, or generic Foo carrier
   is not a callable for the new scope. Classify an inaccessible record or
   denied read as unknown/denied, not absence.
   - If the pinned owner registration points to an owner-managed runtime
     catalogue, check its declared runtime root, owner, custody and file type
     before reading it. Use the coordinator's read-only interface, or a
     bounded read as that runtime account when the installation exposes no
     such interface. A root-owned configuration check rejecting an
     owner-managed file calls for the runtime read, not weaker protection on
     the configuration or a new install.
   - A work catalogue describes jobs and can point to historical receipts.
     It is not the registry of enrolled commissioning actions. A catalogue
     without an exact callable cannot prove the action absent. Resolve that
     from the protected role handoff or effective binding readback keyed to
     the candidate and purpose. Record which authority is missing if neither
     source establishes it.
2. **Create if confirmed absent or historical-only.** Under the existing
   scoped maintenance authorization, use a fresh private operation and
   independently pinned envelope. The generic host carrier may place
   reviewed bytes in create-only custody and execute the fixed action under
   the verified enrolled principal; it must not supply or impersonate that
   principal, extract credentials, or issue a role approval. Obtain input
   references from the authoritative owner table in
   [ordinary issue pickup](../agents/ordinary-issue-pickup.md#resolve-the-authoritative-commissioning-inputs).
   - Native: bind the reviewed tracker and immutable issue scope to
     `NativeScopeReadback` inside the enrolled native runtime; use the
     existing authenticated `fetch_issue` and workspace observer. Verify the
     candidate tracker and approved workspace before readback. Do not borrow
     another project's configuration.
   - Control: use the fixed
     [Control bootstrap launcher](../../src/uif/stokowski_cloudflare/control_bootstrap_launcher.py)
     with its independently pinned fresh original; use `register`, then
     `verify`. This provides fixed-original preflight, not standing
     admission by itself. Verify the standing source and workspace resolvers
     under the actual enrolled Control action separately before release.
   - Review: use the fixed
     [reviewer profile bootstrap](../../src/uif/stokowski_cloudflare/review_profile_bootstrap.py)
     with the exact approved no-write profile; use `register`, then `verify`.
     Bind the guarded preparation and authenticated same-original observer
     beneath the existing enrolled reviewer. Profile readback is not
     observer readback or an evaluation verdict.
   - SOURCE: if the one-time first-source original has already committed but
     no normal publication has released, follow the
     [standing-source maintenance procedure](../operations/standing-source-maintenance.md).
     A generic carrier, historical approval, merge, or raw protected-file
     replacement cannot substitute for the enrolled SOURCE action.
3. **Record and verify.** Put the role, approved candidate and scope,
   protected callable locator, module/configuration fingerprints, original
   ID and terminal and independent readback receipt references into the
   protected handoff. Record references only; never expose credentials or
   private envelope contents. If submission is uncertain, inspect the same
   original and actual role binding; only a verified terminal no-effect plus
   unchanged readback permits a fresh operation. Do not run a grant, a
   provider or a production switch to prove commissioning.
4. **Resume the pair.** Match all three exact role readbacks to the same
   candidate, then use the existing paired preparation, registration and
   installer. Verify actual verdicts and queue refill separately after
   cutover. If a role, input pin, or supported carrier is unavailable, record
   precisely which one, its authoritative producer, and the evidence
   needed to resume. Continue unrelated authorized work. This records the
   existing maintenance and verification sequence, not a new deployment gate.

### Commission built producers when there is no existing live service

**Context.** The exact candidate contains reviewed producer code, but an
enrolled role has no installed caller, actual source binding, or recovery
tick. This is **ProducerBuildOnly**, not a live binding or a reason to keep
searching for a pre-existing endpoint. A historical-only action is a
different observation from missing access. Do not restage identical wheels
while the blocked transition is host commissioning.

**Action.** Use the existing approved owner-maintenance path to create a
side-by-side, candidate-bound commissioning original. Assemble the actual
enrolled launcher, protected config and non-secret invocation locator for
the missing role, not just another library function. For each role record
the effective principal, candidate/authority, artifact and config pins,
the authoritative input reference, exact create/verify invocation, and the
same-original recovery and rollback action. The available implementation is:

| Role | Connect under the enrolled role | Verify without selecting the pair |
| --- | --- | --- |
| Native | `bind_evidenced_native_workspace_read`, the existing native tracker and workspace journal, and `bind_native_completion_recovery_source` over a separately authenticated inlet for each enrolled reader. | Exact enabled roster and project root, kernel peer on the actual listener, and read-only disposition for an original or a bounded empty read. |
| Control | `bind_refreshing_protected_control_admission` with the enrolled approval authority's durable current head, independently pinned plan envelope, current authority issue/source readers and the authenticated Native observer. Attach same-original claimed-grant observation and the Control recovery tick to the enrolled service. | Matching installation and authority epoch, approved head and enrolled peer, and running readback of the real tick. No live grant is needed to prove the connection. |
| Reviewer | `bind_commissioned_independent_review` with the approved no-write profile, independent reviewer identity, and `bind_guarded_no_write_runtime` under the enrolled evaluator. Bind the actual guarded reservation and terminal-decision readers and authenticated Native page reader; attach the reviewer recovery tick. | Exact profile and guarded execution scope, real peer roles and invocation, authenticated reservation and terminal-source route, and effective tick readback. A test verdict and the legacy report reader cannot prove this. |

Use the [owner-wiring runbook](protected-project-polling.md#supply-evidence-from-the-existing-owner-runtimes)
for the role-owned listener, page limit, and same-original behavior.
For a reviewed host launcher, invoke `drive_enrolled_role` under its
installed UID/GID. It reads the independently pinned root-protected manifest,
drives the distinct listener loops, and runs bounded recovery at the
existing owner-approved cadence. Bind `make_ports` to the role's fixed,
reviewed source adapter, not a callable or module supplied by the manifest.
Wire the host's stop event and safe status callbacks. For the split
Control topology use role assembly schema `uif.ordinary-role-assembly/3` for the
endpoint-specific ACL plan. Each endpoint records its exact path and
approved caller UID. The launcher applies and reads back only that ACL
before listening; the handler still checks the actual kernel peer.
Prepare each directory's approved traverse permissions separately.
Native serves four endpoints, non-root Control serves two, the distinct
reviewer uses `build_reviewer_role_ports` for notice, terminal receipt and
verdict read, and the privileged file-only writer serves assignment
publication with no grant or recovery tick. In particular, the reviewer
notice handler may wait for a receipt, so the terminal receipt listener
must remain independently runnable. Record the exact
installed command and in-role readback. The driver's bound notification
does not establish the authenticity of the upstream authority inputs.
If a launcher, unit or tick is missing, build and qualify that executable
integration under the retained role; do not substitute an automation that
only checks status. If the role's authoritative input is absent, build the
connector but obtain the actual input from its enrolled authority. If it
has no approved current decision, do not manufacture one. Record exactly
which input, its authority, tested action and what can proceed meanwhile.

For split roles the installed entry point is
`python3.12 -I -B -m uif.stokowski_cloudflare.ordinary_role_launch`.
Use the selected candidate interpreter and pass the enrolled role
(`native`, `control`, `reviewer` or `writer`), its protected assembly path
and pin with `--manifest` and `--manifest-sha256`, the protected owner
adapter with `--site` and `--site-sha256`, and the approved interval in
seconds with `--recovery-interval`. The installed unit runs as the enrolled
UID/GID with umask `0007`. The site source supplies
`get_inputs(assembly=..., stop=...)`, returning the fixed role builder's
arguments from the existing owner sources. Keep references to protected
credentials in that custody. A launch manifest or an incoming request
cannot choose code. The entry point stops on SIGTERM, logs the candidate
and role once the listeners are bound, and leaves authenticated role and
recovery readbacks to their existing owner interfaces.

#### Plan a new binding before its services exist

Do not require an already listening peer to prepare the binding for that
peer. This creates a circular dependency: the composer needs the pinned
binding before it can render the client, while the listener cannot be read
back until the owner starts the candidate service.

1. **Prepare the planned binding.** From the enrolled role manifests and the
   reviewed candidate and roster, pin the intended side-by-side unit, endpoint
   paths, caller/receiver UIDs and counterpart relationships. Verify the
   principals and reserved path custody separately. Record only planned
   addresses, never report them as listening. If one role is missing from the
   enrolled records, prepare the confirmed roles and keep that role unresolved;
   never use root, a historical grant principal, or a fixture as a replacement.
2. **Independently pin the plan and render.** Use the existing enrolled owner
   record to approve the exact proposed binding bytes. Render the client member
   and its pin with the detached [owner client renderer](../../tools/delivery/render_ordinary_owner_ports.py).
   Use the existing separately pinned launcher preimage. This step needs the
   approved topology, not a live grant, reviewer verdict, or ready issue.
3. **Start and verify in the existing commissioning sequence.** When the
   real source adapters and independently approved policy inputs are
   available, apply the candidate-only launchers alongside the predecessor.
   Independently read back kernel peer credentials, live source bindings and
   recovery ticks for the exact plan. Reconcile conflicts through the same
   original; do not rewrite the planned pin to match whichever peer answered.
   Continue the existing paired install only on its established evidence.

For a historical root-only Control action, retain the existing logical
Control authority but do not inherit its maintenance UID as a standing
listener. Prepare a dedicated non-login, non-root host service mapping
with no sudo or broad filesystem groups; the enrolled owner confirms its
assigned UID/GID, protected socket group and approved credential handoff.
An authorized maintenance operator can create the inactive local system
account and its empty private candidate journals before that authority
handoff. Verify from the actual account that it can traverse the newly
prepared parent and write only its own journals; record assigned IDs
rather than hard-coding them. If a restrictive umask makes the new empty
parent inaccessible, reconcile that same preparation once, verifying the
exact parent and children before correcting only the parent mode. Never
relax journal modes or existing production custody. Host preparation
does not enroll authority, add credentials or start services.
Keep Native workspace and reviewer journal custody private. Prefer
per-endpoint ACLs for the exact counterpart over giving a role global
supplementary access. Verify both the actual listener's kernel peer
identity and the named caller's reachability; exercise a denied unrelated
caller without sending any authority request. A disposable cross-account
socket check qualifies the permissions pattern only. The enrolled launcher
still applies and verifies the approved ACL on the actual socket before
listening. Mount the reviewer's `bind_reviewer_verdict_read_ingress`
under the reviewer, and
connect its pinned peer with `bind_reviewer_verdict_read_client` in Control's
existing completion resolver. Preserve absent and rejected verdicts. Do
not change reviewer directory modes so Control can read them directly.
If assignment publication still requires the root-owned provisioning store,
bind that one fixed, enrolled writer separately with
`bind_protected_assignment_writer`. Its privileged process resolves the
exact approved plan independently, reads the already-retained grant and
verifies the Native workspace before writing the existing protected store.
It cannot request a grant and accepts neither a caller path nor publication
bytes. Use `bind_split_control_admission` for the standing non-root process. Its
Control lane sends the enrolled grant through the existing fixed original,
reserves one `bind_assignment_publication_hint`, and reads the actual
same-original assignment from the protected store. A socket ACK is not an
assignment receipt; a lost reply is resolved by observation, not another
grant or a blind publication retry.
Do not elevate standing Control or reuse a historical fixed grant for that
write.

The planned topology pin names the intended release interface. It does not
approve an issue, supply a reviewer decision, or replace live commissioning.

#### Resolve each missing piece of the commissioning handoff

Work through these dispositions for each enrolled role; do not classify the
entire candidate as waiting if an independent action remains possible.

| Observed disposition | Next concrete action | Record before continuing |
| --- | --- | --- |
| Reviewed driver exists, site adapter absent | In the release issue, make the enrolled host launcher and its fixed site adapter the engineering deliverable. Start from the currently effective owner's protected registration and reviewed role source. Wire the calls in the role table above to the site's authenticated sources, not environment-selected imports. Qualify the real launch command in an isolated candidate installation. | Exact source and installation ref, fixed command and role, counterpart endpoints, independent verification command and how to remove only the candidate assembly. Do not qualify a driver test as a launcher test. |
| Adapter and approved inputs exist, but the manifest or unit is absent | The enrolled installer prepares and pins the role manifest and side-by-side service invocation; run COM-04 using the existing authorized carrier. Keep the predecessor active. | Exact manifest and executable pins, fixed enrolled process identity, terminal registration result and separate peer/cadence readback. |
| Site source exists, but authentication or verification is denied | Use the enrolled producer's supported verify/read-only operation to restore its exact permitted route. If no authorized callable is visible, submit the existing release handoff to the enrolled owner with the missing operation and the expected receipt. | Source and role, denied/unknown scope, original operation identity if one exists, and the evidence required to resume. Do not interpret denial as absence or reissue uncertain work. |
| No independently approved plan or no authenticated result exists | Finish the adapters, side-by-side layout and read-only reachability checks without generating decisions. The assigned authority must publish the approved plan or, for review, the real guarded evaluator must generate its own terminal verdict when eligible work runs. If the live producer interface itself is absent, implement it inside that enrolled owner runtime rather than ask for a verdict on an unrun case. | The exact missing decision or source interface, owner, and unaffected work completed. Distinguish source reachability from an actual decision and empty queue from broken commissioning. |

Verification should be read-only until real role inputs and the current
maintenance original are known. A useful independent preflight checks the
candidate artifact and the **effective host service, enrolled role and tick**
readback for the exact release; it neither creates a signed decision nor
starts a test issue. A bounded absence of a matching handoff returns to the
appropriate action above, not a new wheel build or blind installer retry.

#### Continue an unanswered commissioning handoff

An exact topology draft without an independent pin is **DraftOwnerTopology**,
not **PlannedOwnerBinding**. Apply COM-21 or COM-22 per role when the exact
pin or authoritative source is unverified. Track handoff delivery or
acknowledgement separately from the producer's authenticated source, and
never infer source absence or no effect from silence.

The current release writer owns follow-through (COM-23). On a response or
the next existing observation, read the same protected handoff and the
same-original enrolled source/receipt locator if known. If no locator is
visible, retain that specific unresolved input in the existing handoff; do
not create another request, replace the original, or repeat a historical
invocation. The enrolled producer owns the authenticated input, not the
release writer. Record the exact candidate and role, original handoff
reference, delivery and source dispositions, missing input, responsible
producer and next observation trigger. Continue unaffected work and leave
the predecessor selected. Resume COM-15 when the exact current input is
independently visible; if it was a topology pin, use COM-24 to complete
the COM-18 rendering and COM-19 for actual role-source and launcher readback.

#### Recover delivery of an existing Control credential

**Context (COM-25).** The existing Control identity matches both the installed
and target authority, but the candidate runtime cannot use a supported
credential delivery route. Distinguish this from an unenrolled identity, a
missing approval source, a rejected profile, and an unrun evaluator. A host
account, token name, and root carrier do not establish credential custody.

**Action.** Begin with token metadata and the effective installed and target
role pins. Prefer the original custodian's delegated, protected delivery of
the retained credential; do not read or copy its contents. If replacement
is needed, verify the provider's same-identity rotation, the authorized
operator, and a provider-to-protected-store transfer that never returns
the secret to this session, in job arguments, or in logs. Confirm the
destination is usable only by the enrolled role. Verify the store's rollback
operation and, when supported, retain the previous secret for a bounded
overlap long enough for in-role verification. A rotate action may revoke the
old secret immediately by default. If overlap, protected transfer, or safe
recovery cannot be verified, keep the existing credential and reconcile
with its enrolled custodian (COM-26); do not use the production role as a
probe for discovering the missing route.

**Response.** On original rotation uncertainty, reconcile the provider
operation and actual credential-store version before any retry (COM-27).
Using the candidate runtime's supported, read-only status invocation, verify
the same authenticated role, installation and expected epoch; separately
verify that the predecessor can still authenticate (COM-28). On failure
during overlap, restore the previously bound credential reference through
the existing store and verify it in-role. If the old secret has expired,
use the documented custodian recovery operation rather than assuming a
file rollback restores authentication. Leave the predecessor selected and
do not revoke or expire a working credential based on an unverified result.
Candidate credential readback resumes COM-15; it does not supply a fresh
approval plan, grant, no-write reviewer profile, or verdict.

**Evidence.** Record the provider operation/custodian, non-secret role and
installation pins, protected store and version references, overlap deadline
where relevant, and the in-role Control and predecessor status receipts.
Never log a secret or its bytes. If same-identity recovery is genuinely
unavailable, document a separate authority migration with its own reviewed
reconstruction, retention, and rollback rehearsal. The existing
[commission route](../../services/shared-authority/README.md#wire-contract)
preserves state under the same trust anchor; it is not a lost-Control or
changed-trust-anchor bootstrap. Recover the independent reviewer through
its own enrolled profile/guard path, never by reusing Control authority.

#### Provide a standing Control approval source when none is installed

Use the [standing policy publisher](../../src/uif/stokowski_cloudflare/standing_policy_store.py)
under the existing approval custodian. It publishes one atomic snapshot
containing an installation-bound, monotonically numbered head and the exact
independently approved envelope. The runtime can bind this file via
`standing_policy_snapshot` rather than a separate policy file and observer.
Never configure both sources. Use an owner-controlled root directory with
mode 0750 and the designated read-only Control group. No other service may
write its snapshot, lock or parent. The approved publisher is the only writer.

Initialize generation one with an empty envelope for the exact installation,
not a fabricated issue plan. Verify the head in the actual Control account;
this is successful source commissioning with **zero approvals**, not a
grant or evidence of eligibility. To publish a successor, the existing
approver supplies the protected reviewed record and independently retained
digest; the owner publishes with the expected current snapshot digest.
Compare installation, allowed enrolled projects, exact reviewed pins and
contiguous generation. Exact retries are idempotent; wrong scope, stale
heads and changes in the middle of admission hold. Never promote Linear
status into an approval or manufacture a reviewed digest from unchecked
input. Read-back uses the current atomic snapshot, including after restart.
Do not restore an old snapshot from backup as current: reconcile the last
accepted generation and exact evidence under the approval custodian first.
No deployment, new identity or credential rotation is implied by the store.

#### Reuse standing commissioning between releases

Do not make operator identity, credential rotation, or independent reviewer
setup a routine task for every build. The release writer carries forward the
verified standing role capabilities and reconciles only changed bindings.
Before a rollout, use the existing handoff and active readbacks to classify
each lane. This table routes existing operations; it adds no release gate.

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| Identity, protected credential binding, role policy and custody are unchanged | Reuse the enrolled route with fresh read-only candidate and predecessor status. Recheck only pins the new release changes (COM-29). | Reuse the capability, not an old issue approval, verdict, or install receipt. No rotation. | Exact role/installation readbacks and list of unchanged and changed pins. |
| Transport tested only with synthetic data | Keep transport qualification separate. Have the enrolled custodian approve the exact receiver key and destination and use its protected value-delivery operation; verify actual authentication (COM-30). | A decrypted sample and correct file ownership do not prove live credentials or grant authority. | Fixture receipt, independently pinned receiver, provider original, destination version and in-role status, each at its own scope. |
| Rotation or delivery result unknown | Observe the same provider operation and protected-store version (COM-27). Compare runtime readback without exposing values. | Unknown is not failure, no effect, or safe to retry. | Original issuer request, effective store version, candidate and predecessor status. |
| Known replacement failure or conflicting versions | Preserve both records. If the previous secret is still valid, restore its existing reference and verify predecessor authentication (COM-31). | Restore only that binding; selecting the old software does not reverse a credential change. | Terminal failure or precise conflict, verified overlap and actual predecessor authentication. |
| Prior credential expired or predecessor authentication fails | Invoke the enrolled custodian's incident recovery (COM-32). If unavailable, retain the exact affected scope and plan recovery separately from this release. | Report impaired service, not successful rollback. Do not repeat rotations. | Provider expiry or revoked status matched to runtime, named custodian, original and recovery disposition. |
| Candidate, authority, roster or role pin changes mid-flight | Reconcile outstanding effects for the old candidate first, including late receipts; retain them at their old scope. Rebind only the affected inputs to the successor (COM-33). | A late old receipt never qualifies the successor; no duplicate original while the old effect is unresolved. | Exact old and new pins, prior disposition and new review references. |
| Selection partially applied, authentication fails, or effective config differs | Observe the same install original, selected Foo stage, effective unit, authority version and per-project poll; recover or reselect using the existing installer (OPS-05). | Do not infer service recovery from a process, a selector, or an empty queue. Verify the actual restored pair, authentication and polling. | Terminal installer or recovery original, manager/authentication receipts, per-project poll and eligibility. |
| Independent evaluator returned no usable verdict | Observe the same reserved run; distinguish pending or inaccessible evidence (REV-16) from an authenticated negative or a conflict (REV-15). Reconcile the reviewer verdict independently of Control consuming it (REV-17). | No new evaluator run because a receipt or delivery acknowledgment is missing. Only an exact affirmative verdict can settle as accepted. | Profile and reservation pins, guarded terminal result, verdict disposition and separate Control readback. |

If a route exists only on paper, the work belongs to the owner-side connector
or credential custodian, not the artifact builder. If the handoff has no
verified recipient or callable action, record the exact missing role and
permission once. The release writer retains the original and observes on a
new response or the existing watch schedule. Do not rebundle unchanged
software or repeatedly request the same authorization.

**Response.** Create or mount only the independently authorized, exact
candidate bindings alongside the predecessor. If a write is uncertain,
observe the same commissioning original and its effective binding before
retry. When the role readbacks match, continue the existing paired installer
and independent activation readback. No eligible issue is not missing
commissioning and must not trigger reuse of a settled issue. If the normal
cutover acceptance permits idle operation, report cutover and empty work
separately; the first-live and refill evidence stays pending until a fresh
eligible original exists. Do not widen project or effect scope to force a result.

**Evidence.** Report source qualification, candidate-bound host assembly,
mutual authenticated role readback, pair selection, and fresh-issue operation
separately. These are descriptions of the existing controls, not new gates.

### Recover a registered reviewer with no live verdict connection

Use this existing commissioning path when the independent role is enrolled but
the installed launcher is finite or written-report-only, or the candidate
has an evaluator adapter with no production caller. Treat registration,
invocability, and verdict as different observations. Do not assemble the
paired archive based on registration alone.

| Context | Action | Response | Evidence |
| --- | --- | --- | --- |
| Reviewer role exists but its no-write profile is missing | Resolve the currently invoked role manifest and the approved no-write policy. Prepare canonical bytes using that one guard, dropper, runner and policy closure. The enrolled reviewer maintainer supplies the independently held profile pin; register and verify with the fixed bootstrap. | A verified profile is not an evaluation. If the approved policy or pin is unavailable, record the precise input and enrolled producer in the handoff; do not invent model or effort. | Protected profile pin and candidate-scoped enrolled register/verify receipts. |
| Profile is verified but there is no live caller, or the launcher is historical-only | The enrolled reviewer maintainer composes the reviewed reviewer-side entry point with `bind_registered_guarded_review_worker`. Supply the enrolled guard's preparation function, the supported authenticated runner's same-original observer, and the protected current-result resolver. Reuse the existing read-only runner, role custody, limits and identity. If the installed runner does not expose a supported observer, implement and review an adapter against its authenticated run record and retain it under that same reviewer role; do not wire the historical worker as a substitute. | Verify the entry point from its enrolled runtime. A process exit, written report, self-issued pin, or fixture is not production proof. An absent capability is an owner-side engineering item with an exact named producer, not a request to search the work catalogue again. | Candidate-bound launcher and profile pins, effective reviewer identity, enrolled submit and read-only observation locators. |
| The qualified live path receives an authorized no-write result | Resolve the native original; reserve a single evaluator run under the reviewer. Recover an uncertain response by observing that same run. Have Control consume the custodied verdict through its distinct identity; it must not issue the verdict. | Reject mismatched original or unavailable authentication. No new run while the original is unresolved. Only the authenticated exact verdict proves live review. | Native original ID; reviewer identity, same evaluator run ID, result and evidence digests, accepted or rejected verdict, and Control's matching readback. |

For the paired candidate with the enrolled producer code, compose
`bind_commissioned_independent_review` in the existing reviewer role. Bind
its native notice inlet to the separately enrolled reviewer endpoint and
its terminal receipt inlet to the enrolled evaluator peer. The evaluator
calls `publish_guarded_evaluator_terminal` only from its authoritative
terminal decision callback; the reviewer independently resolves the
guard's retained reservation for the same stable original and evaluator run.
An ACK on either inlet proves delivery or retention only. The native notice
must not substitute for the evaluator's decision.

In parallel, reconcile the fresh Control assignment from the enrolled
admission authority, not from Linear status, the runtime work catalogue or a
prior grant. Compose `bind_protected_control_admission` under the enrolled
Control identity. Use the independently pinned, installation-bound approved
plan envelope and the existing current issue, source, and authority readers.
On the Native side, `bind_evidenced_native_workspace_read` exposes read-only
observation to the pinned Control peer. Both peers verify OS identity; a
missing reply cannot be converted into typed absence. Control records the
exact decision after placement in its protected journal and does not issue a
grant merely by reading or recording this decision. Do not infer task approval
from a checkout, branch, status, test fixture or freshly calculated digest. The authority supplies the approved issue, source, worker, attempt
and reconstruction. Native custody supplies the exact tracker and workspace
readback. Prepare and verify the protected Control bootstrap without issuing
a grant. A found-but-mismatched assignment holds that original; an unavailable
producer calls for restoring its supported owner route, not creating its evidence
with the installer. Once all three existing role connections are verified,
resume the paired installer and verify real UIF and OffMenu polling, settlement
and refill within the approved shared concurrency scope.

### Register the first Control bootstrap when standing intake is unavailable

If the project is enrolled, the repair issue has no claim, and the standing
receiver is itself being repaired, do not use normal intake to authorize its
own repair. First resolve a separate supported owner-maintenance route for
the existing enrolled Control identity. If the route or its exact inputs are
unavailable, record the missing capability in the protected handoff and keep
the predecessor. The release archive provisioner is not that route.

For a reviewed **first ordinary no-write grant** only, the existing Control
runtime can use [the fixed registration action](../../src/uif/stokowski_cloudflare/control_bootstrap.py).
Use a fresh private 0700 operation directory in the current enrolled owner's
custody; do not use a retained or occupied historical operation directory.
The current owner supplies the reviewed original (exact project, scope,
source, worker, attempt, reconstruction and retention), Control identity,
epoch and commissioning digest, and the independently pinned launcher and
registration bytes. Nothing in the issue or caller-supplied network input
selects those values. No credentials are embedded in the launcher.

Call `register_control_bootstrap` through the approved maintenance route,
then read back the installed launcher and original and independently call
`FixedControlBootstrap.verify()` through the enrolled runtime. Registration
writes only the two pinned private files; verify only reads the authenticated
status and project binding. If registration interrupted between the files,
reconnect only the same exact registration, not a new original. Only the
separate scoped `grant()` call can issue a grant; use `observe()` to
reconcile a lost reply without reissuing. Use the existing worker claim
protocol separately and verify ownership. This does not open author,
publication or general dispatch permissions, or replace the permanent receiver.
The [fixed launcher](../../src/uif/stokowski_cloudflare/control_bootstrap_launcher.py)
is available in the verified owner wheel. Invoke it in the enrolled runtime
with `-I -m uif.stokowski_cloudflare.control_bootstrap_launcher`, one of
`register`, `verify`, `grant` or `observe`, and the owner-controlled
`--config` and independent canonical `--config-sha256` operands.
The protected configuration schema `uif.control-bootstrap-carrier/1`
binds the existing HTTPS authority and credential-file reference, exact
private directory and UID, reviewed registration pin and original. It
contains no credential values. Pin the installed launcher source bytes
in the reviewed original rather than attempting to embed a self-hash in
the launcher. The launcher does not enroll an operator or install the
owner maintenance carrier; verify that route separately before live use.

If preparing the fresh original needs the exact native issue scope, the
enrolled native owner may bind
[`NativeScopeReadback`](../../src/uif/stokowski_cloudflare/native_scope_readback.py)
to the protected issue UUID, identifier, tracker project and its existing
authenticated `fetch_issue` method. The resulting callable accepts no request
parameters and returns only the issue identity and the installed runtime's
`stokowski.publication.scope` digest. A missing or mismatched issue is a hold.
Retain the authenticated native receipt and compare the digest with the
reviewed assignment and reconstruction; a connector-rendered issue or a
fixture response is not that receipt. The reader does not prove eligibility,
approve an assignment, register a Control action or grant a claim. The
native runtime owner must expose and verify the callable in its existing
protected execution path; this source adapter does not mount it.



### Fix forward from an existing normal selection

The first selection receiver verifies the guarded predecessor. To change
an already selected normal release, the
[normal upgrade transaction](../../tools/delivery/commit_commissioned_normal_upgrade.py)
uses a canonical `UpgradeOriginal` (`uif.foo-normal-upgrade-original/1`) that
pins the exact predecessor selection original, selector, drop-in and stopped
manager observation, plus the accepted target stage and normal pair. Its
[protected owner adapter](../../tools/delivery/install_commissioned_normal_upgrade.py)
requires both exact release closures and their original provenance from the
existing trusted owner resolver.

The [fixed upgrade receiver renderer](../../tools/delivery/render_normal_upgrade_receiver.py)
pins the reviewed modules and the upgrade original. Mount the generated
receiver and exact prior and target inputs under the protected
`normal-upgrades-v1/<operation_id>` directory. Verify the rendered receiver
digest in the existing authorized carrier and run it with
`/usr/bin/python3 -I -S -B` and no caller arguments.

Reuse an already staged target under its immutable stage approval and receipt,
verifying the complete closure without restaging it. A target originally staged
against a guarded anchor must already exist with that exact approval; do not
rewrite it to describe the current normal predecessor. A new stage approved
against the current normal pair can be materialized create-only. Preserve the
predecessor's stage and `.normal-select` or `.normal-upgrade` original and
receipt. The upgrade retains its separate `.normal-upgrade-intent.json` and
`.normal-upgrade-committed.json` under the existing receipt directory.

Under the existing selector lock, the transaction accepts only the exact old
pair, its journal-bound new-selector/old-drop-in intermediate, or the exact new
pair. It rechecks the stopped predecessor manager and immutable closures before
replacement. Recover interruption under the same upgrade original through the
retained intent, pair and receipt; a foreign pair or changed history remains
held. A completed disk selection retains the same stopped-package status and
separate manager readback described above. The adapter performs no manager
reload, service start or control activation; continue those existing actions
and their separate receipts after the verified upgrade handoff.

### Emergency recovery when a combined overlay is active

The commissioned base selection is not the effective runtime after a
coordinated overlay. A base selector or wheel cannot stand in for the
deployed Native, Source, Control, Publisher and Authority members. The
ordinary release-preparation service consumes an already reviewed Publish
continuation; do not use it to bootstrap a platform repair with no Publish
original.

1. Identify the last successful combined rollout from the incident ledger.
   Read that exact original's terminal receipt through its existing Foo
   transport, without resubmitting. Compare the selector, effective role
   entries, installation, invocations and current holds. Use the verified
   combined receipt and its manifest as the predecessor evidence. Do not
   conclude the predecessor is missing merely because the standalone
   normal-upgrade directory has no selector match.
2. If a failed reservation prevents quiescence, preserve its exact claim,
   admitted checkout and fence. Recover the original worker failure from
   the service invocation, match it to the pinned implementation and verify
   the ordering before the runner. Separately re-read the admitted workspace
   baseline. A matching forensic record is input to, not a replacement for,
   the enrolled [stopped-Author disposition](../operations/stopped-author-recovery.md).
   Enrolled Control and Authority record the exact disposition; enrolled
   Native verifies it, releases that original and reads back the release.
   Neither lease expiry nor a dashboard status supplies a release.
3. Prepare the entire candidate relative to the effective combined predecessor.
   Recheck canonical source, protected role configuration, split owner
   identities, rollback bytes and all affected members under the existing
   review process. Run the protected owner checks without effects first.
   Qualify any [Source maintenance](../operations/standing-source-maintenance.md)
   against the exact selection using its enrolled verify-only action. If the
   stopped-Author ports are absent from the live closure, qualify and enroll
   the narrowly scoped recovery handler through the existing maintenance
   owner before a combined switch; do not try to use the switch itself to
   clear the reservation it requires to be absent.
4. With the exact release reconciled, run the existing paused and rollback
   preflight, then one coordinated switch. A failed effect-feed epoch must
   be reconstructed with fresh Native and probe invocations; restarting
   only the feed does not reattach those clients. Confirm the selected
   package, observer connections and all retained originals before resuming
   only the intended project. Verify genuine independent Review,
   publication and deployment readback, exact claim release and automatic
   pickup of a distinct eligible issue. In publication-only mode, report
   Linear Done separately.

Record the actual candidate, original operation and terminal receipts in the
incident ledger. These steps choose between existing paths and checks; they
do not grant a role or add a deployment gate.

### Verify archive pins and recovery evidence

The release owner provides an installer-readable custody locator and
independently retained digest for each approved archive. Put both in the
handoff. A digest without a locator, a path on another agent's machine, or an
archive generated from observed live files is not a retrievable approved
release. Compare bytes to the retained pins; never calculate a new expected
digest from the bytes being verified.

For the normal upgrade receiver, distinguish the two sets of protected files:

| Set | Files under `normal-upgrades-v1/<operation_id>` |
| --- | --- |
| Target | `upgrade-original.json`, `bundle.tar`, `selection.json`, `90-uif-commissioned-normal.conf` |
| Predecessor | `prior-selection-original.json`, `prior-bundle.tar`, `prior-selection.json`, `prior-90-uif-commissioned-normal.conf` |

Use the independently retained upgrade-original pin and the reviewed Python
siblings already required by the renderer. The owner resolves the currently
selected predecessor, its matching original receipt and effective manager
observation; a source checkout or example in this runbook does not supply
those production inputs.

An agent can exercise the archive format, pin checks, and interrupted forward
upgrade using synthetic fixtures in a disposable, current checkout:

```sh
(
  umask 022
  for test in test_render_detached_normal_stage.py \
              test_stage_commissioned_normal_runtime.py \
              test_render_normal_upgrade_receiver.py \
              test_normal_upgrade.py; do
    PYTHONPATH=src python -m unittest discover -s tests/delivery -p "$test" -q || exit
  done
)
```

**CARE: protected installer fixture fails as unprotected.** Context: the
developer or CI umask may make synthetic input files group-writable, even
when the fixture simulates the production owner. Action: record `id -u`
and `umask`, then rerun in the disposable checkout with `umask 022` in the
same subshell. For the full suite use
`(umask 022; PYTHONPATH=src python -m unittest discover -s tests/delivery -v)`.
Do this before requesting root, probing mapped-root namespaces, or altering
permissions. Response: if the failure clears, classify it as fixture setup;
if it persists, identify the exact failed custody check. Evidence: record the
candidate revision, umask, test results, and any capability skips. This is
offline evidence, not proof of deployed owner custody or live installer
execution. Do not change permissions on Foo to make a test pass.

Report which of the following was actually observed:

- **Pins inspected:** matching bytes and retained locator were verified for
  the named package or predecessor; no selector was changed.
- **Offline fixture exercised:** record the exact source revision, test
  result and the operation tested. Same-original recovery finishes the
  forward transaction; it does not reverse a committed selection.
- **Rollback exercised:** only report this after the existing installation
  owner verifies an authorized reselection of the prior accepted release.
  Record that operation's terminal disk receipt and independent effective
  manager readback of the expected prior selector, drop-in and stage. If
  the prior service is also started, record the separate activation and
  authenticated startup receipts. Do not replay the forward install or
  overwrite either release in place. If an authorized callable or result
  is unavailable, say **rollback not exercised** and name what is missing.

These are evidence labels for a test or actual recovery, not additional
rollout or startup conditions. Do not induce a production failure merely to
obtain a rollback receipt.

### Fix forward when a retained release cannot be reused

A missing or mismatched artifact ends the **reuse** path, not the restoration
work. Keep the installed state and its receipts intact. The release owner
switches to clean forward qualification from current accepted source,
documented native interfaces and independently pinned inputs. Record which
source or dependency must be recovered or rebuilt and verify the resulting
complete closure through the existing independent acceptance. Do not bless
observed bytes as their own provenance or substitute an upstream-only build
for missing native behavior. If no valid source or dependency can be
obtained through the existing release route, hold that package scope and
record the exact source or artifact whose recovery will reopen it. Continue
preparing the disjoint installer and control inputs; do not select a substitute.

Advance these existing lanes in parallel where they do not share a writer:

| Lane | Existing owner and next action | Evidence for handoff |
| --- | --- | --- |
| Runtime package | Release owner reconstructs the native and dependency closure, builds the exact package and obtains independent qualification. | Exact accepted source, dependency and artifact manifest, qualification receipt, and custody locator. |
| Protected installer | Installation owner verifies the fixed normal install interface, prepares exact unit inputs, records the current selection and original receipts, and preserves the existing credential reference. | Exact callable and reviewed inputs ready for the same-original install; after installation, terminal receipt and effective unit readback. |
| Authority control | Control owner verifies the existing authenticated caller, native session, epoch and original commissioning input without issuing a bind against an unverified installation. | Exact callable/identity and original request inputs; after installation, the retained binding acknowledgment and fresh native readback. |

If a lane cannot advance, name its accountable owner, the exact missing input,
the supported action the owner can take, and the evidence that reopens it.
If ownership is not verified, record that and the exact existing owner or
release route to resolve it; do not guess an operator or transfer ownership.
Keep working the other lanes. A monitor can report that evidence arrived; it
does not build, install, or bind anything. When it arrives, resume the held
step and continue through the existing end-to-end acceptance above. Do not
restart a held unit or replay an original to obtain a result. This is work
coordination, not a new approval or activation condition.

### Prepare normal stage bytes without repeating a failed transfer

For the stock Codex migration from #216, the
[forward launcher renderer](../../tools/delivery/compose_forward_normal_launch.py)
accepts the retained #216 `launch.py` at SHA-256
`d7fb5ac21f94c2bfec6ce5b6d9c57f5353c43149183a8fcfc5f8c077f9084af8`.
Use the authenticated predecessor original to locate its pinned archive and
the exact launcher member. Pass the new stage, the existing six UIF adapter
pins in renderer order, `--commissioned-source HEAD TREE`, and the exact
`--managed-codex-pin` of the owner module. The fixture suite can exercise the
actual retained member offline using `UIF_EXACT_216_LAUNCHER`. The historical
parked launcher renderer retains its original preimage and CLI.

An accepted launcher, wheel, or web dependency candidate is only a component.
The runtime package also needs the compatible native source, interpreter,
standard library and native extensions, dependencies, and protected
configuration references. The current normal launcher imports the native
composition, which needs `ctypes` and its working `_ctypes` extension. The
[stage materializer](../../tools/delivery/stage_commissioned_normal_runtime.py)
also uses `ctypes` for atomic no-replace publication. Do not substitute
`os.link` or treat a loose Python executable as the runtime closure.

If the retained component cannot be transferred through its supported
custody route, use the verified distributable and its pinned build inputs to
rebuild it. Do not repeat an unavailable transfer through another channel.
The release owner supplies the verified component bytes in their original
custody; the existing independent reviewer qualifies the complete package.
The installation owner prepares the current stage preimage and staged
readback without changing the current selector.

The [detached archive renderer](../../tools/delivery/render_detached_normal_stage.py)
produces deterministic input bytes and digest metadata for the normal stage
materializer. It does not issue an owner approval or install a selection.
Keep credential bytes out of the archive and preserve existing protected
references. When a verified package and its fixed owner action are both
available, continue that action in the same work cycle and carry its original
receipt to the existing control handoff above.

### Verify the assembled release against its intended workload

Use the [provider readiness guide](../operations/stokowski-provider-readiness.md)
for the installed sender's composition inputs. Run the existing startup and
readiness verification against the **exact detached bundle**, not a source
checkout, fake authority record, or independently checked wheel. Verify the
member manifest and the actual installed composition loader with the target
authority and policy shape; use the existing no-inference fixtures for
external observations. A matching member digest proves bytes, not startup.
For a managed Codex stage, a shorter idle authority record can be byte-perfect
and still fail composition. An empty admission map can boot a complete runtime
but cannot prove the requested workload. Record either outcome accurately.

For a delivery deployment, bind the actual scoped owner assignment, private
checkout and exact eligible ordinary plan in the candidate and verify them
with the current claim path. The authority and policy are package members:
when either changes, rerender the detached bundle and independently compare
the fresh digests. Do not patch a selected stage in place to make startup or
admission pass. Preserve the known-good predecessor as the rollback target.
No new approval or production condition is introduced; this uses the existing
end-to-end verification against the actual bytes before a known-bad cutover.

### Keep the effective workflow and its state in the release handoff

Trace the real launcher’s working directory, native workflow argument and
default resolver before deriving a configuration target. An exact sidecar
tested offline is not selected by an installer that only commits the archive,
selector and drop-in. If the existing owner has no separately supported
workflow apply and reversal, do not patch the globally resolved workflow
in place. Use an immutable release member and the pinned native parser's
explicit positional path, after the existing startup authorization. Verify
the selected workflow and prompt dependencies as members of the same
release. Preserve legacy declaration order: until the entry is explicitly
configured, sorting state keys can change where an ordinary issue starts.

Resolve path-relative configuration and persistent state independently.
Include the exact referenced prompts, supported workflow-relative files and
any sibling workflows that the installed parser uses. Keep issue journals
and the writable run/decision ledger in their verified existing custody.
The native default ledger follows the workflow's parent, so changing only
the workflow path can silently start a new ledger. Any targeted override
must apply only to the selected workflow and preserve explicit overrides and
other callers. Do not make the immutable stage writable for the ledger or
Studio. Test effective source, default entry, read-only admission and ledger
continuity using the actual candidate, without sending a provider turn.
Verify that rollback restores the prior workflow resolver while leaving the
same persistent evidence accessible. This is the existing release outcome,
not an extra approval gate.

For a stock Codex listener, validate the installed unit, current invocation,
private socket and no-turn account readback separately from Stokowski
selection. A stock socket alias can resolve into an owner-private rendezvous
directory. Verify the real Unix socket, directory ownership/privacy and the
listening process in the expected unit; do not infer failure or readiness
from the alias pathname alone. Use bounded account readback with credential
refresh disabled and report only the match, not identity values. Preserve a
verified running listener rather than restarting it to obtain another receipt.

### Retain the inputs for the next recovery

Keep the complete accepted release and its canonical manifest at a stable
locator readable by the existing installer. Record each component's exact
source, artifact digest, and recipe or build receipt. A version-only dependency
lock, successful CI run with no retained artifact, or upstream-only wheel will
not reproduce a customized runtime. Retain the native patch source and locked
web artifacts alongside the package. Keep credential material out of artifacts
and runbooks; record only the existing protected reference and its authorized
consumer.

For the previously retained native core, the read-only
[`compare_native_shelf.py`](../../tools/delivery/compare_native_shelf.py)
comparison uses the existing detached native file-map format and an expected
manifest digest retained independently by the release owner. It observes only
the fixed native and web shelves in place and returns role counts for missing,
unexpected and changed members; no member paths or bytes leave custody. A
missing expected map is held before observation. A matching map proves only
member identity, not provenance, installation, or runtime acceptance.
Without the caller's existing issued install writer exclusion, treat this as a
bounded sequential observation, not an atomic release snapshot. This is
an optional evidence check for reuse, not a new installer or startup condition.

For detached lineage qualification, the same helper can compare one candidate
role map against the exact count and digest of a retained historical receipt.
Compare Python and web dependencies separately. This uses the original
compact sorted-pairs digest, not the candidate JSON file hash. A difference
shows only that those observations are not byte-identical; the aggregate
receipt cannot identify which files differ or establish production acceptance.

Keep the fixed startup caller, its deployed revision and effective identity
with the commissioning receipt. Windmill job authentication alone does not
supply the shared authority control identity. If an acknowledgment is lost,
read back the same original as control before deciding what remains. The
lookup uses the authority's actual installation digest, the control caller's
session from the original submission, and the original request ID, not the
native session or an artifact or selector digest. Do not create a new
operation or replay the bind to obtain a receipt. A matching acknowledgment
is not the native startup readback.

For an unattended recovery, keep the last accepted release and current
commissioning reference available to the existing service tooling. A service
restart should use that recorded state, not ask an agent to rediscover it.
Record the first missing input or failed check separately from a provider
hold. Offline interface checks and receipt tests help diagnose recovery but
do not replace the live process and original-effect readbacks above.

Use the [general delivery continuation guide](../agents/delivery-continuation.md)
to resume from the latest receipt. Use this runbook only for the exact
installer, control and startup actions that apply to the target.

## Forward the protected application release

1. Keep one accountable, authenticated release owner on the existing
   protected application route. Use the accepted source head/tree and the
   actual owner and publisher roles; a reviewer must be independent of both
   the owner and source author. Reuse that recognized review and existing
   admission, not another approval of the same scope.
2. Reserve one immutable application original to the reviewed source and
   authenticated evidence for each input's source, role, digest and approved
   custody. The verified owner supplies the exact preflight, current
   quiescence, existing lock custody and recovery preimages. A tool
   identity, staged file, source review or caller assertion cannot supply
   these facts.
3. Check the original and its fixed destination, then prepare the package
   once under that original, using the existing protected owner-local or
   split-role composition as applicable. Keep snapshots and packet bytes
   in their approved custody. Pass only the allowed digest receipt to
   operators outside that custody. Do not reuse a verifier provisioning
   receipt or its operation for an application.
4. Check the prepared receipt and bind its resulting package digest, the
   reviewed verifier release and the exact protected request to the same
   original through existing admission. Perform only that admitted
   application operation. If preparation or commit is interrupted, observe
   the same original and compare its retained intent, effects and canonical
   completion. Preserve evidence and fix forward through the established
   owner path; do not create a new original, redo the review, or repeat the
   effect to manufacture a successful receipt. A canonical stopped install
   and subsequent activated runtime are separately recorded outcomes.

## Verify safely after each actual effect

Keep staged, provisioned verifier, installed application, service active and
normal delivery as distinct outcomes. Before an authorized restart, reconcile
all prior effects, verify quiescence, lock custody and the effective selected
unit, and retain the prior selection as recovery evidence. Fix forward using
the original operation and established controls. Do not restart to resolve
an unknown receipt. In the existing start path, verify
the approved source/release, actual service identity and selected mode before
claiming health. Read back the same service invocation and its receipt after
start; an active PID alone proves neither the intended runtime nor BAU.

For normal operation, use the [BAU contract](../operations/business-as-usual.md):
verify durable pickup, bounded and authorized provider use, original results
through review/publication, refill, and safe recovery without duplicate
effects or paid fallback. Preserve any explicit project hold. Record exact
current evidence and unknowns separately; an idle-only or stopped result
cannot be promoted by wording.

## UIF-1348 rollout evidence distinctions

Start from the active selector and the original takeover trail. Reconcile the
single writer, current develop ancestry and exact release branch before
editing. A successful build from the earlier draft cannot supply a current
role binding. [Takeover record](https://linear.app/maldous/issue/UIF-1348#comment-72413595-4111-48dc-92eb-dc01c41ae801)

- Verify the protected standing store as enrolled Control UID 983 using its
  existing systemd credential mount. An empty head is valid. The file-only
  assignment writer consumes a protected approved plan and the same-original
  grant receipt. Linear Ready status supplies the tracker view. [Control readback](https://windmill.aldous.info/run/01a2304f-8449-ca65-4bfc-7222f6b60a65?workspace=foo)
- Use the active Native Pool owner at UID 1000 for the real reservation and
  operation lock. UID 879 remains the guarded controller. UID 883 holds the
  reviewer OAuth reference. Preserve each service's credential custody and
  verify the expected Unix peer under the account that will call it. [Native Pool and reviewer integration](https://linear.app/maldous/issue/UIF-1348#comment-8555a516-02b4-4a92-9287-48f979918e37)
- If the approved no-write profile is missing, assemble canonical bytes from
  the verified protected role, runtime, and policy. Submit its exact digest
  for independent approval. Run the fixed registration and readback as the
  enrolled reviewer when that approval exists. OAuth sign-in, profile
  verification, and a same-run reviewer decision each have their own
  evidence. [Profile preparation](https://linear.app/maldous/issue/UIF-1348#comment-4b19a469-5ef6-48fd-80a6-58cc03102a02) · [Enrolled registration](https://windmill.aldous.info/run/01a23048-3ef8-782d-b1ab-01df66c6384b?workspace=foo)
- Verify the Native subscription account and the quota account separately, as
  the App Server returns distinct identifiers. Use the included route and
  require the real Pool's running lease, held operation lock, sealed
  projection, authenticated terminal record, and exact structured decision
  callback for any completed review. [Included allowance readback](https://windmill.aldous.info/run/01a23026-b72b-5201-f577-4e921721f606?workspace=foo)
- Build the paired release from the protected predecessor closure with the
  final reviewed module pins. Preserve the inherited ledger and separately
  pinned managed Codex owner. Use the protected installer's
  `uif1313-normal-` stage prefix. Retain the archive hash, canonical member
  projection, exact selector and drop-in pins, and the verified rollback
  original. [Release and rollback readbacks](https://linear.app/maldous/issue/UIF-1348#comment-9c3980f0-7bf8-45c0-b13e-a7e1e94038cb2)
- Follow the same original after an uncertain reply. A recovered transport
  can return the actual terminal receipt without reissuing the mutation.
  Read the effective Foo selector and authority version independently after
  the paired cutover. Record authenticated startup and each enabled poll on
  their own evidence. Use fresh eligible work to prove pickup through refill
  and preserve settled originals. [Paired staging reconciliation](https://linear.app/maldous/issue/UIF-1348#comment-9a811954-adc7-4705-842d-ae1e94038cb2)

The first fresh paired-registration attempt for this recovery,
`uif1348-paired-register-c47d05d3-v1`, has terminal receipt
`01a23061-05d7-2bad-337e-c16e37386cd5`. It was refused before any write at
the guarded-stage anchor check. That result means the predecessor's immutable
staging-approval selector/drop-in pins cannot be assumed to equal current
guarded anchor files; reconcile the current anchors while preserving the
separate current normal-pair rollback. It is not a reason to reuse the draft
or retry with changed inputs. Also compare configuration by the canonical JSON
digest the unit consumes: a raw on-disk LF-byte hash can differ while the
canonical configured digest matches, and is not by itself a blocker.

A later stage operation (`01a23064-6705-b5f8-38f2-b0b15f14743b`) succeeded,
but its role-start observation (`01a23065-fc2c-e345-2fcc-3eabc4354dd3`) found
Writer, Reviewer and Controller active while Control exited 78 at
configuration. The enrolled structural diagnostic
`01a23067-931e-2401-1d6d-cb11379d17c4` independently confirmed the standing
snapshot and authority authentication, then located a `TypeError` only when
the real admission composition called a split publisher that inherited a
combined writer's required root/workspace-UID arguments. Treat this as a
composition-shape defect, not an API, credential, assembly, or approval
failure. Role-by-role readback is what separates those cases; a test that
mocks the callee can miss the real signature shape. This is partial-runtime
evidence only and does not establish service restoration.

The confirmed `d62` split-composer repair keeps the root/file-only assignment
writer separately bound from the non-root Control composition, so the latter
does not inherit the former's root/workspace-UID call shape. Qualify that
repair in the same service environment: the enrolled UID/GID, unit `UMask`,
preprovisioned role-directory ownership and mode, named peer ACL, and kernel
peer credential on the actual listener are one custody contract. The latest
Control probe reached the real authority and standing-store ports before its
listener guard stopped under a transiently different permission environment.
That observation is not yet proof of a single cause, a working listener, or a
production outcome; reproduce the custody readback in the effective service
environment and retain the same original before any recovery retry.

The enrolled d62 Control test then reached a terminal no-effect listener
qualification (`01a23075-2749-a040-6d02-2d650d148421`): authenticated
authority, the zero-entry standing store, and both sockets' kernel peers were
read back from Native UID 1000. The named-ACL listener repair is pinned at
`91d562270df72bf0ed0e2015be9d13f502e13e89`. That evidence confirms the
particular Control/Native peer path, not a selected release or service
restoration. Its false start also established that the selected Native process
inherits effective systemd `UMask=0077`; do not enshrine `0007` as that
process's default. The separately rendered role units use `0007`, but their
directories and listener sockets still require actual mode, named-ACL and
kernel-peer readback under the effective service identities. No source-level
default substitutes for that same-environment custody evidence.

A later authenticated deployment of that listener repair exposed a separate
startup-order false start: its dashboard correctly reported the shared 64-slot
ceiling, but neither real orchestrator polled. Registration through the Native
broker read `owner.cfg` before the conductor's first `_load_workflow`, so it
was not a live workflow registration. The same archive also enabled UIF, while
the parked provider policy was inherited only for OffMenu. The corrective
change is `07cc915b`: align the policy for both enabled projects and register
only after the first successful real workflow load, without inserting another
load. This is a supported fix-forward requirement, not an added operational
gate or a successful service claim.

Keep the historical/current rollback-anchor mismatch distinct. Receipt
`01a23082-a398-f5da-0664-43875459444d` records that the old anchor is
historical rather than current approval. Preserve it for rollback history, but
do not use it as approval for this correction or selection. Reconcile the
same current release path and independently read back the effective selector,
authority, authenticated role startup, and UIF and OffMenu polls. Until those
live observations exist, the rollout outcome remains pending.

Those observations subsequently arrived from the active v11 authority at 100%:
the authenticated Native runtime completed three managed Linear polls for each
of UIF and OffMenu in independent terminal
[`01a2308d-e543-af29-67f4-e26ce7a45b94`](https://windmill.aldous.info/run/01a2308d-e543-af29-67f4-e26ce7a45b94?workspace=foo).
That proves the `07cc915b` ordering/policy correction reached repeated active
polling; it does not prove a completion lifecycle. The OffMenu dashboard had
58 delivery-exception gates but zero actually runnable items, the standing
approval store had zero approvals, and UIF-1332 was already administratively
settled Done from its original receipt and was not replayed. No fresh
completion/refill or hosted Morgan wake-up was observed. Report those as
separate pending evidence, not as an empty-queue failure or a service-wide BAU
claim.

The mandatory manual per-issue standing-snapshot plan in `07cc915b` was a
deployment implementation detail, not a user requirement. Normal Native Linear
intake remains the path: enrolled Control UID 983 derives a deterministic,
bounded no-write plan from the authenticated Native issue/current source under
the protected project policy, records the exact original, and calls the
existing `/v1/grant`. That endpoint stamps its own per-issue receipt; the
single atomic shared claim still fences Morgan and Stokowski. Explicit standing
snapshot entries are for exceptional plans, not routine work. This changes no
write, review, publication, pause, or hold boundary, and does not assert a
live grant. The staged source-selector readback is
`01a230ac-481e-6e69-8b5a-3b9dd15b63da`.

Separately, the source bundle's former 4 MiB expectation was wrong: the valid
bundle is 29,894,399 bytes. Deployed source code candidate 9013 now uses the
shared 512 MiB streaming workspace verifier against the real bundle. Treat the
candidate and size correction as staging/source evidence only; neither is a
synthetic proof, a grant receipt, or a live outcome.

Later production lessons refine the proof boundary without closing it. Installed
9013 held real proof serialization when `Path` and `PosixPath` differed by type
identity. The `b4` repair then sustained three immutable Control plans, kept
the existing assignment in explicit narrow root-owned custody, and observed the
typed join at 2.25, 4.29, 15.404 and 25 seconds. Do not replace those typed
facts with pathname equality, broad writable assignment access, or a synthetic
join.

Protected receipts for release
`8e8024c7c367b1a2df91ae5253e801048ec9f7f7` are retained in the
[UIF-1348 record](https://linear.app/maldous/issue/UIF-1348#comment-e732d1f1-9cf8-4767-86aa-47da293112d3):
they show automatic publication and Native shared-claim dispatch across UIF and
OffMenu. The shared scheduler ceiling remains 64, distinct from
`StockCodexBinding._busy`, which permits only one adapter turn in flight. App
Server started three turns under its 60-second hard cap; at least two timed out
and the earlier third remains under diagnosis. An ephemeral thread cannot
recover a terminal result through `includeTurns`, `thread`, `turns`, or `list`;
retain the original and do not replay. Actual reviewer, release/refill, and
recurring Morgan evidence remain unverified.

The user preference is event-driven progression, not another broad poll loop.
Author candidate `6f4f1d1245380ce46ca95df1569fca66e194736a` passed 1,167 runnable
suite entries (1,118 passed, 49 skipped), including a fixture with a real Unix
websocket beyond the start window, exact same-claim renewal, and custody-loss
hold. It separates pre-start network bounds, authority renewal, and a
completion event. It is not deployed proof: Foo remains on 8e, all three exact
orders remain unresolved, and the paired apply driver's real quiescence check
requires running/retrying/queued = 0 and a zero pool. Current 8e has no
supported drain for dashboard-held retries. The enrolled guarded reviewer also
has a separate 600-second maximum; audit any adjustment independently and do
not infer a deployed behavior change.

The exact event release `6f4f1d1245380ce46ca95df1569fca66e194736a` is now
installed under protected pair
`a3503b8d99f4b78c08ceeccfb85c6da9ae0ca180d836972834e1f81528923243`:
installer terminal `01a230fe-f01c-b2de-ee6f-86e2b5f7827b` and activation
original `uif1348-6f4f1d12-normal-activation-v1` terminal
`01a23100-3850-9464-261a-4e2523d198d3`. Authority v11 remains confirmed at
100% and unchanged. Independent authenticated startup and repeated UIF/OffMenu
polls under invocation `36ce941c42b54f8097cbc1ea308fb5e6` are verified at
terminal `01a23104-4a76-4ff2-aef8-58f0afc56cd7`. Real UIF-1349 was picked up
and accepted into Codex once (20:50 dispatch; running, turn count 1 at 20:51).
No terminal, reviewer result, or refill is verified. Same-issue successor
tracking remains in [UIF-1349](https://linear.app/maldous/issue/UIF-1349).

### Verified expired-claim recovery

Account-authenticated App Server thread/read reports found all three exact
ephemeral threads no longer loaded. Native reads now return
`HistoricalClaimRequired` for each matching live claim: the original persists,
but its lease expired. Only local `.ordinary-start` and `.codex-intent` markers
remain; there is no result or publication. The scoped abandonment and fresh
attempt direction is recorded in the
[UIF-1348 note](https://linear.app/maldous/issue/UIF-1348#comment-d647bfed-feae-49bc-8244-4d017215e265).

Use the corrective route, not a fabricated completion: generic enrolled Control
`/v1/attest` accepts `kind=completion, accepted=false` and stores an immutable,
scoped operator-decline evidence digest. It is neither a result nor approval.
The enrolled Native `/v1/release` accepts `false` with the same exact fact and
`reconciled()` no in-flight effects, including after expiry; authority coverage
at 2286–2301 exercises rejection. A reclaim must release the exact prior,
retain its completion SHA, create a new attempt with reconstruction and satisfy
the previous-grant CAS. The installed first ordinary protected
producer/projection only permits `previous is None`, so release alone must not
auto-admit the fresh attempt.

All three authorized exact declines and releases subsequently succeeded. The
authenticated original, Control, and Native release receipts are
`01a230f3-09db-6a88-2a98-c8c06609cab6`,
`01a230f5-b4e1-c2c3-0855-2f911ef807ae`, and
`01a230f7-1b1d-70d0-baae-8920253bb329`; independent observation then confirmed
routine same-selection restart to authenticated invocation
`ac59a82d64c34113977074b677e0e1e1` with zero running/retrying/queued at
`01a230f9-788a-a4c4-d758-bf0957c138da`. See the
[UIF-1348 receipt](https://linear.app/maldous/issue/UIF-1348#comment-d2286d7e-8bf1-4c11-a7d1-9ea25ca63564).
Old journals remain retained and no independent review was fabricated. A new
event candidate using the same immutable archive is only being paired to the
new predecessor-manager observation; its preceding registered original remains
unapplied and is not reused. Successor admission/reclaim wiring for the same
issue and genuine finish/refill remain unverified.

## Dated verification example

[OffMenu #346](https://github.com/maldous/offmenu/pull/346) merged at
`d5314d18b2cb2b69011bd15d48d3baf7537bc78e`. Its detached V2 verifier
stage had 176 verified members, with 175 unchanged byte-for-byte and in mode.
The [original stage](https://windmill.aldous.info/run/01a21934-f7a3-4e28-38a2-f56ee70fe62a?workspace=foo)
and [terminal readback](https://windmill.aldous.info/run/01a21935-3b09-1367-6af1-a62813c5f56c?workspace=foo)
establish that staged closure only. They are not an installed V2 receipt,
application acceptance or a current release selection.

Later independent [installed shelf readback](https://windmill.aldous.info/run/01a2193c-5eff-7d43-cb2b-e7a3fd9e1932?workspace=foo)
verified both 176-member root-controlled shelves and the unchanged V1, with
the exact V2 release digest. A separate [loader readback](https://windmill.aldous.info/run/01a2193d-ecb1-caf1-0c48-294c69b39097?workspace=foo)
verified the expected V2 module origins and dependency resources without
application effects. [Installed module pin readback](https://windmill.aldous.info/run/01a21942-9923-5a74-5b09-f5f9f3f33aed?workspace=foo)
matched the selected application-preparation and upgrade modules. These are
dated installed **verifier** and compatibility facts, not an application
packet, acceptance, replacement receipt, or normal BAU verification.
