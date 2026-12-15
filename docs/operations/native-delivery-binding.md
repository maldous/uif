# Native Foo delivery bindings

`MixedRoutingRelease.delivery_ports` mounts existing protected delivery owners
independently of the selected Author. It does not issue stage grants, prepare a
workspace, enable intake or grant repository/Linear access. Installation retains
the existing single rollout writer and all paused and uncertain originals.

For recovery status vocabulary, receipt interpretation, and redacted read-only
handoff investigation, see [Foo handoff recovery evidence](foo-handoff-recovery.md).

The protected site supplies `FooDeliveryPorts` from
`uif.stokowski_foo_delivery_site`. Each `FooIndependentReviewer` supplies an
already enrolled `Adapter`, an exact selected read-only sender and an
authenticated retained-author resolver. The resolver returns
`EnrolledAuthorLineage(route)` for a hosted author, or the existing stock Author
port. It must resolve the retained original even when that Author model has
disappeared from the current catalogue. A current model listing cannot supply
that enrollment. The existing native workspace receipt and complete candidate
checks still run before and after review. Reviewer lineage must satisfy the
existing account, model, credential and session independence checks.

For changing membership on an existing enrolled reviewer account, supply
`FooDeliveryPorts.reviewer_sources` with `FooDynamicReviewer` owners. Their
complete role-qualified snapshots enter the existing `QualifiedModelRoster`
through its normal discovery lifecycle. An empty snapshot withdraws new
admission; unknown evidence expires without inventing an empty result. Dropping
or returning a model does not replace a previously reserved original. The
existing `authorize_dynamic_routes` callback must explicitly admit Review as
well as any other enrolled roles. No additional scheduler or catalogue-based
enrollment is created.

`FooGitPublisher` supplies its enrolled adapter, the existing
`GitHubPublisherExecutionBinding`, revision-bound `UIFCheckRequirementsSource`
and authenticated exclusive repository-custody callback. It uses the existing
`NativeGitPublisherSender` and protected `GitHubCliPublisher`. It keeps the
publication intent's operation and canonically reads an existing merge instead
of repeating a write after an acknowledgement is lost. A conflicting, changed
or uncertain historical original remains held. Git publication does not prove
the terminal Linear state.

The selected site explicitly supplies `native_stage_policies` and
`native_managed_projects=frozenset({'UIF'})`; the runner verifies declared roles
and actual Core custody. Reviewer aliases retain their exact checkpoint state,
Author settlement target and operation; they do not rewrite a checkpoint into
another stage. Other configured projects retain their selected behavior.

The local authority can optionally mount its existing exact-original Linear
comment sender. The protected receiver envelope adds:

```json
{"local_effects":{"schema":"uif.foo-local-linear-comment-binding/1","linear_credential":"linear-api-key"}}
```

The named credential must already be supplied to the root-owned engine through
the service's systemd credential directory. The engine checks protected file
custody, accepts only its fixed authenticated Linear GraphQL origin, and retains
the existing grant, operation, deterministic destination identity and durable
receipt checks. The receiver opens only `/v1/linear/comment`,
`/v1/linear/receipt` and `/v1/original` for this mount. Missing binding keeps
physical egress closed; no provider inference or upload transport is enabled.
Host networking and actual credential-owner enrollment must be qualified by the
rollout owner. Neither token presence nor this source establishes that result.

The ordinary issue-to-Done path additionally requires a real independently
enrolled terminal owner. The historical `/v1/linear/state` and boolean tracker
update remain refused without that supported binding. Use the dedicated
[native terminal settlement contract](native-terminal-settlement.md), preserving
the same original across restart and independently reading the destination.

### Select one writable-plan source for all Foo roles

For fresh work, the protected owner configuration can supply
`WritableIssuePolicyDirectories` to `bind_foo_writable_site_policy` and to
`build_foo_author_attempt_inputs`. Use the same roots and installation pin
for Control, Native and the admission-leaf publisher. The head selects only
its exact immutable issue and scope and points to a digest-addressed approved
policy under the configured root. An absent or changed head is not a grant.
Keep historical reads on the original retained pins rather than the fresh
head. This selection does not create approved plans, publish a head, or mount
a protected owner service.

Publish the authoritative approved policy and head under the protected
Control-side owner before admission. Its root-owned per-issue head uses
`uif.foo-control-writable-plan-head/1`, binds the installation, issue and
scope, and references `policy-<sha256>.json` under the upstream policy
directory. `render_foo_control_writable_plan_head` renders that reference
from the enrolled owner's independently approved digest and readback; it
does not issue a decision, grant or write the reference. The digest selects
the independently approved policy; the live
source observer must also verify its exact current `develop`. Keep the
head and policy directories distinct from each other, the workspace root and
the downstream admission-leaf directory. A legacy
`uif.canary-writable-policy-head/1` mirror is not an upstream Control head.
Do not point Control at a head produced
only by the downstream admission-leaf writer: that writer already needs
Control's authenticated original, so such a mount cannot admit a fresh
issue. The source/leaf publisher may observe or mirror an approved record;
it is not the owner that authorizes the plan, and is not the Git publisher.
Drive source refresh for the next eligible issue from the enrolled current
source and workflow state, not from the position of an issue in a static pair.

The shared site binds Control and Native workspace ports, the admission-leaf
publisher and the existing continuation policy reader. The latter still
checks the selected stage permissions and the exact admission and Author
grant. Its per-issue stage-policy resolver supplies an independently approved
digest; the reader derives the path from the enrolled root, checks the selected
policy against the same admission, and rereads the selection before returning.
Bind a separate reader to the retained original's exact approval, admission
and stage-policy pins for reconciliation. An already journaled continuation
must not depend on the current writable head. The first continuation still
requires the existing current-source and live Author fence checks; if develop
advances before the first reservation, validate that case against an
authenticated Author-start receipt before adjusting that contract.
Use the shared site's `normal_control` port to construct the Control
continuation from the same fresh per-issue plan used by Native and the
admission-leaf publisher. Retained plan, approval pin and source readers are
separate protected inputs. The selected Native runtime supplies the retained
admission reader for restart and later-stage re-entry; it must not derive
that admission from the current fresh head.

The normal Control and admission-leaf publisher packages use
`bind_foo_normal_control_package` and `bind_foo_normal_admission_publisher`
against the same protected configuration in their respective owner processes.
They accept the current candidate locators in scheduler order, preserve holds
per issue, and send retained continuations to the original reader. The root
publisher must be bound to the authenticated Control original and Native
placement callbacks, not a local mock or an unverified stored response.

Mount `bind_foo_normal_control_publisher_ingress` only in the selected
Control owner. The corresponding root publisher client sends only the issue
locator, checks the kernel peer against the active Control service's PID
and invocation, then compares the returned approval pin to its own approved
plan. A Control restart, changed plan or mismatched release refuses this
read. This read cannot prepare a workspace or issue a grant.

Use `mount_foo_normal_control_completion` on the selected base Control
binding to mount those calls without replacing its Native completion or
recovery component. Root may only use the publication-read schema on this
mount. The enrolled Native peer keeps its existing completion route and the
exact-original continuation route. Preserve any historical recovery
service separately; it is not a fallback for a new publication request.

`mount_foo_normal_control_admission` binds the selected Control package
to the existing authenticated Native admission inlet. It sends only a locator
to the enrolled publisher after the exact writable admission is prepared.
Mixed batches retain the existing path for other projects. Native must
read the independently published admission before dispatch: the transport
acknowledgement is not a grant, claim or publication receipt.

Bind Control's notification to the enrolled root publisher socket. The
publisher inbox persists the exact locator before acknowledging receipt and
drains it independently. It resumes pending locators on service start or a
notification, without polling Linear or requesting another Control prepare.
Only a completed protected publication marks the locator handled.

The normal publisher service uses its pre-opened enrolled Unix listener.
Its Native placement lookup is read-only and carries the exact approved
checkout pin. The selected Native owner enables the root placement reader
only for approved UIF plans; it does not expose the ordinary Control evidence
routes or allow root to prepare a workspace on that listener.

The three replacement entry points load the same independently pinned
`uif.foo-normal-owner-configuration/1` record. It fixes the installation,
release, owner endpoints and disjoint plan, workspace, admission and journal
roots, not issue IDs. Control and Native compare it with their enrolled role
assemblies before binding. This record supplies no plan, workspace grant or
provider enrollment; those remain owner inputs. The pinned Native site passes
the record reference and enrolled source observer to the Native role launcher.
The Native host record may declare `normal_workspace: {path, sha256}`;
the observer comes from the enrolled host binding, never from JSON.
Only the workspace prepare and read handlers change; ordinary fallback,
Control and Review evidence, and existing settlement listeners are preserved.
Without that reference the existing Native mounts remain selected.

The pinned Control site passes the same reference and its enrolled issue,
stage-policy, and retained-original readers to Control's ordinary entry point.
The defaults for fresh issue observation and stage-policy selection use the
approved writable source through Native's raw-candidate read and a protected
`head-<immutable-issue-id>.json` in the stage-policy directory. The head
binds the installation, issue, scope and existing approved policy digest;
it neither creates approval nor reads the downstream Publisher head. A
retained continuation still uses its separate original readers, never this
fresh selection. For new normal continuations, Control retains the exact
approved plan before sending the grant transition. On restart it compares
the plan to the approval digest in the original reservation and reads that
same authority receipt. Older attempts without a plan snapshot still need
their enrolled historical plan reader. Neither branch substitutes a new
head or changes claim, fence, or expiry checks. The normal candidate reader
uses the existing Native workspace-read listener. The pinned Native site
must supply its enrolled Author candidate observer. The request carries
only the issue and scope locator, and Control checks the returned candidate
against the exact Author attempt and workspace in its approved plan.
Other schemas continue through the prior listener.
The provider-neutral observer reads the retained admission first and asks
the enrolled Author owner for its original provider receipt and route.
It authenticates the saved checkpoint against that original, verifies
the candidate commit contains the approved postimages, and rereads the
checkpoint before returning. It does not prepare the checkpoint or rerun Author.
Use `bind_foo_enrolled_normal_candidate_site` to mount the observer from
the same Author sender and admission ports used by dispatch. The site
uses Core's retained Author receipt and the enrolled route by default,
not a later stage's receipt or a route inferred from the current catalogue.
Stock Codex still has to supply its original turn proof. The candidate
checkpoint is checked against the exact admitted assignment and paths.
Native's approved-plan read on Control's completion socket uses the same
upstream writable plan that Control intake and the Publisher validate.
With no explicit writable plan, it retains the ordinary approved-plan
reader; an invalid writable plan does not fall back. The request does not
prepare a grant, and the Publisher cannot invoke the Native approval route.
Control attaches the shared-plan handlers after constructing the existing
binding, retaining its settled-result and recovery behavior. The admission
publisher entry point reads the same pin and takes exactly one inherited
systemd listener. By default its source checks use the enrolled Native reader: the root client can
read only exact, protected UIF `develop` source records and cannot use Control's
other evidence operations. Native checks the current remote and verified bundle
under its own identity; the publisher does not execute checkout Git as root.
Use `tools/delivery/render_foo_admission_publisher_units.py` to render the
detached socket, service and entry script. The socket admits the enrolled
Control UID and the service checks notification identity again. The entry
script pins both the shared record and the protected startup source.
Rendering does not install or activate the socket. When selecting a new
Control site, verify the recreated Control completion socket from the
Publisher process, not merely from an administrative shell; the incumbent
recovery required reenrolling that access after the site hash changed.

The detached release renderer accepts paired Native site artifacts. It
checks the exact predecessor selected by the launcher, preserves the
enrolled role manifest and retained startup, and includes the unchanged
predecessor for rollback. This is a detached normal release artifact,
not input to the existing Assess-only installer.

The normal terminal request is a separate Native-only schema on Control's
completion listener. It names the issue and expected receipt digest, not
permission to publish. The selected site supplies its independently
verified retired-result reader on Native's existing workspace-read
listener. That callback reads the retired evidence without calling back
into Control. The normal reader uses the enrolled policy, original journal,
and destination readers to re-observe the exact Linear actor, marker and
causal transition. It does not infer completion from the current state name
or rely on a fixed issue list. The selected Native owner supplies the
authenticated read transport and enrolled project/team. The destination
adapter issues only the fixed viewer, scoped issue-history and exact marker
queries, and rejects changed pagination or a changed policy. The pinned
terminal site uses the existing enrolled Linear client and reads the owner
journal in place without creating it. It wraps the candidate listener
rather than replacing unrelated Native evidence handlers. Normal
terminal policies are protected, content-addressed records scoped to the
installation, repository, Linear project and team. For new work the pinned
site supplies the selected policy digest. Retired readback uses the policy
digest retained in the exact operation's journal, even after the current
policy changes. Legacy canary policy records remain on the historical
reader; this does not rewrite them. For normal delivery, the deployment
evidence reader joins the exact merged PR identity to the verified release
and its existing qualified probe receipt. The probe is bound to that
release, must have zero model calls and no live effects, and is not rerun
during readback. The enrolled effect owner and retired reader must use the
same witness definition for the new release. Control checks the complete result against its exact
continuation and refuses changed or unapplied receipts. Native checks the active Control process
before and after the read, and Control reconciles only the original
terminal attestation on retry. No Publisher peer can call this route.

The Git publisher remains a distinct enrolled role. It must use the
accepted Review and the exact continuation/effect original, not a copied
issue list. After changing the selected Control site, reverify the
publisher's Control socket using its own service identity, the independent
reviewer's exact-candidate binding, and the terminal Linear effect and
same-original reader. A running process or a matching file hash alone is
not proof of any of those connections.

### Git custody and writer incarnation

Stock Author captures the approved systemd writer incarnation before the
turn is sent and verifies it again before retaining the original receipt.
Native can expose the verified original and its writer proof only to the
enrolled root custody peer, on the exact accepted publication operation.
The root owner validates the writer against the same protected launcher and
account configuration, then checks the live process and the workspace's
read-only writer and writable Publisher views. It verifies separate
Publisher credential/configuration isolation before recording the exact
repository receipt.

Older originals remain readable. Missing writer provenance does not justify
binding a saved original to whichever writer is running now. Reuse only an
independently retained exact enrollment for that original, or hold it for
reconciliation without replaying Author.

### Retained terminal completion and refill

Use the independently observed retired terminal original to attest completion
and retain the Control request before transmitting it. A lost reply is
reconciled through the same transition original. This does not issue a second
terminal effect or select a successor.

For refill, bind the retained terminal reader to the terminal operation
digest, not to fresh issue discovery. The release observer reads the exact
authority original in the retained installation and joins it to the terminal
receipt. An absent release is not completion of the handoff. Feed the
authenticated witness to the existing refill handler and the enrolled source
owner; do not carry forward the old static issue list or tick wrapper. The
observer does not release a claim, publish a plan, or call a model.

An enrolled normal delivery site may supply `FooReleaseRefill` in its
`FooDeliveryPorts`. The selected launcher binds the async release consumer
only after the existing terminal port is mounted. The enrolled release source
owns durable replay, and the source owner owns refresh originals; the
consumer's Boolean reports a new scheduler wake, not a durable receipt.

For the existing Native retirement path, use
`NativeComposition.install_normal_release_events` with the protected
`FooNativeReleaseEvents` journal, and use its returned subscription method.
Native records a notification only after independently observing the original
authority release; after restart the existing reconciliation delivers the
pending notice. The consumer still verifies release and source readback.
If the release is already recorded locally but retirement is incomplete,
re-observe that release and resume retirement without sending it again.

Bind the source owner's `bind_foo_source_refresh_owner` callbacks to the
refill site. The approved source reader, publisher and independent published
operation reader retain their existing owner privileges. The adapter journals
the selected source before submission and verifies the current standing
source against that exact published original on readback. A lost reply is
observation-only; a different or later source is not that operation's
receipt. This does not authorize publication or enroll an owner.

The protected standing-source publisher compares the current record to the
approved predecessor, verifies the current Git source and bundle, then
atomically selects the new source with its operation identity. It can recover
the publication receipt from that exact selection after a lost reply. Bind
this only under the existing source owner. Qualify the reader with both
standing-source formats before selecting the operation-bearing writer; the
old reader does not accept that format.

The enrolled source owner requests a checkout export only for an authenticated
release carrying the verified deployment merge. The Native process performs
the bounded Git fetch as its enrolled non-root UID and confirms that the merge
is an ancestor of current canonical `develop`. The export request cannot
choose its own repository, ref, or filesystem path.

The root source owner writes the immutable bundle and source record into the
existing protected source-record directory, verifies them through Native, and
only then retains the operation's source-refresh approval. It never runs Git.
`bind_foo_enrolled_source_refresh` consumes that approval using the existing
predecessor comparison and original-publication journals. Both root journals
must be separate private directories (0700), and the source unit must be able
to write the dedicated approval directory. The selected pointer is only written
by the normal source owner; stop the legacy source writers at the coordinated
switch. A build or paused startup does not prove live automatic refill.

### Handoff and restart matrix

Use this matrix to review an exact release, not as a new production condition.
For each row exercise the exact original, missing input, wrong owner or
generation, changed source/evidence, and interrupted or lost reply where
applicable. Resolve the original before trying a new one. Keep source
qualification, installed wiring and live lifecycle evidence distinct. The
[machine-readable inventory](native-handoff-coverage.json) maps each boundary
to exact and failure tests and records unresolved live dependencies. The
[executable model](native-handoff-model.md) states what is proved and what
still requires an installed implementation witness.

| Boundary | Verify on the happy path | Verify on refusal or interruption |
| --- | --- | --- |
| Source → plan → intake | Current canonical source, approved scope and genuine workspace-bound grant match before pickup. | Stale source, absent plans and revoked eligibility do not allocate a slot. Source maintenance and ordinary release do not cross their fence. |
| Assess → Author | Preserve the stage decision and exact issue; the writable Author grant and provider route are independent of an assessment result. | No qualified provider means no send; a lost response remains the same original, not a second send. |
| Author → Review | Seal the candidate once; independent Review observes that original and matching source. | Stopped before Author, a sent request with unknown outcome, and a retained candidate are separate recovery cases; none can be passed as another. |
| Failed Author → disposition → Native release | Enrolled Native and independent workspace observations are verified by Control and Authority, then Native reads and releases that exact stopped original. | A matching log or expired lease does not itself grant release. Check the complete runtime composition, not just Control and Authority fixture contracts. |
| Review → Publish → verified deployment | Independent acceptance, exact merge, owner deployment and probe agree on the same candidate. | Changed revision, absent observer, or a lost reply after an effect remain held for same-original readback. |
| Publication completion → release → refill | Native records the exact completion and original release before a distinct eligible issue is picked up. | A lost notice cannot repeat the release; a stale waiting plan must be derived after the first publication. Publication-only settlement does not prove Linear Done. |

### Reproducing the joined qualification

From the UIF checkout on Foo, run the following with the project's Python
environment and Node 24. The fixture uses temporary Git workspaces and SQLite
storage, starts its own Unix socket, and verifies the selected Core source.

```sh
PYTHONPATH=src:tests/delivery python3 -m unittest -v test_stokowski_full_native_delivery
```

One case exercises the real native scheduler with one UIF slot and two waiting
issues. It writes a candidate, checks it with an independent reviewer, runs
the protected publisher, records the terminal state and admits the second
issue on the next scheduler tick. Provider replies and external GitHub and
Linear effects are local fixtures. A second case exercises the same-claim
Control handoff through the local receiver and SQLite authority. Use the
production issue and destination receipts separately when qualifying live
operation.

### Render the enrolled Control site

The detached `render_foo_normal_control_site.render` adapter binds the
reviewed shared configuration path and digest, plus the enrolled retained
source-record directory, to the existing Control role's `get_inputs`.
Pin the rendered bytes in that role's existing site manifest; the adapter
does not install a unit, create a workspace, or issue a grant.

The Control process reads a retained normal-delivery plan only from its
same-issue original journal, checks the plan digest against the immutable
reservation, and observes the original source bundle through its protected
source reader. Missing retained custody does not fall back to a current
plan head. The enrolled fresh-plan producer still supplies approved
upstream plan records; the renderer does not substitute for that producer.

### Publish the first reviewed plan head

The enrolled plan custodian can use
`build_foo_configured_initial_plan_publisher` with the same protected
configuration and source observer as Control. Supply the issue locator
and the independently retained digest of an already approved policy
record. The writer validates that record against the current source,
creates only the upstream head for that immutable issue, and reads back
the exact bytes. The same bytes are idempotent; a different existing
head is not overwritten. A moving head remains the separate enrolled
refresh operation. When the approved bytes are not yet in the policy
shelf, `build_foo_configured_initial_plan_source` verifies that exact
single-issue envelope and separately retained digest before any write.
It publishes the immutable policy first, then verifies current source
again before publishing its head. An interruption between writes leaves
only inert policy bytes. Resume the same original; never substitute a
different approval. Neither action approves a decision, prepares a
checkout, or issues a grant.

### Carry forward the enrolled Control import closure

When the live role entry pins a source table, replacing its site file alone
cannot load the new bindings. `render_foo_control_entry_overlay.render`
checks the exact predecessor entry fingerprint and renders only the
explicitly selected leaf changes. The existing closed importer and
protected file verification remain unchanged. Stage the successor module
bytes at their reviewed paths and perform the entry's import-only
readback under the enrolled Control identity before a cutover. A rendered
entry is not a successful import readback.

### Coordinated normal cutover on Foo

The existing normal upgrade transaction commits the Native selector and unit
drop-in while the unit is stopped. Its receipt proves the disk pair only. The
in-place Assess overlay installer does not install the normal Control or
admission Publisher. Do not use either receipt as proof of the full handoff.

1. Pair the reviewed Native, Control and admission Publisher artifacts with
   their effective predecessor and rollback files. Record the unchanged
   authority, Review and Git Publisher peers. Use one protected writable-plan
   selection and preserve existing retry and settlement journals. New normal
   source records must come from the enrolled producer, not a canary copy.
2. With intake quiesced, stage the complete successor and preserve the old
   selection. Align Control and Publisher with the matching Native selection;
   read back the actual Publisher-to-Control socket access after the Control
   site changes. Verify independent Review and the native terminal receipt path
   against that same selection before normal intake.
3. Restore UIF first with its existing cap; leave the other projects paused.
   Follow an eligible issue through acceptance, publish, the original Linear
   receipt and slot release. Observe a separate eligible issue refill without
   an explicit dispatch. Neither issue becomes part of runtime configuration.
4. If the cutover fails before new work, retain the evidence and restore the
   previous coordinated selection, not just the Native launcher. If a grant
   or external send may already have happened, reconcile the original first;
   a restart or rollback does not undo effects.

### Publication-based completion (Linear Done tracked separately)

For the approved standalone Foo alternative, use separate publication evidence
and attestation schemas. For new publication-only formations, the independently
reviewed canonical merge and its exact verified deployment and probe finish the
run, not a Linear state transition. No Linear receipt is generated. Historic
terminal originals retain their original reader and are not replayed or
reclassified by this mode.

Select `publication_only=True` in the pinned Control site and
`bind_foo_publication_runtime` in the paired Native site, using the same pinned
installation, release and owner sockets. Supply the enrolled deployment owner’s
live verifier and protected per-formation deployment/probe records; synthesis or
a merged PR alone cannot qualify the deployment. This adapter does not enroll
Git custody. Mount the independently enrolled Git custody and Review owners, then
verify the same Control attestation, authority release and automatic refill.
Retain the attested issue/scope before releasing its claim so the still-open
Linear issue does not launch the unchanged work again.

The normal root custody service starts via `run_ordinary_custody_site` on its
inherited systemd socket. It resolves the writer by the retained, authenticated
Author original, not the issue ID or data from the socket. Supply the protected
writer enrollment, pinned namespace observer and enrolled Publisher metadata
reader. Custody is successful only after exact mount, invocation and Publisher
readback. It is not deployment evidence: the separate deployment owner must
verify the exact merged release and its protected probe before Control attests
completion or Native releases the slot. A refusal or unavailable verifier
does not replay the freeze or create a completion receipt.

The Foo approved-plan inbox binds the selected installation and release to the
immutable issue and scope. Populate it only from the enrolled approval owner's
retained decision; neither an eligible issue nor an empty shelf is approval.
`bind_foo_approved_plan_inbox` publishes that exact policy and its first head to
Control's shared plan shelf after current-source verification.

`bind_bounded_foo_deployment_verifier` queries only the pinned deployment owner
over Unix IPC and checks its UID, PID and systemd invocation. The enrolled
destination supplies `bind_foo_deployment_readback_owner` with its real
active-release observation. Scope the observation to the exact repository,
candidate, run and deployed revision. A protected receipt file alone does not
prove a live deployment; no effect or probe can be launched by this socket.

For a Foo systemd destination, the enrolled deployment owner can use
`bind_foo_systemd_active_deployment` as the socket's observation backend. It
checks the same-formation install receipt against the protected selected
release, active systemd invocation and actual process arguments before and
after readback. Those records come from the real destination installation;
never translate a Git merge or an incumbent startup receipt into a new
deployment receipt. A destination that cannot supply them remains unverified.

Before enabling intake, use `render_foo_prelaunch_plan` to compile a
revision- and path-bound review proposal from the approved scope and verified
source bundle. The proposal is not an enrolled approval, workspace receipt,
lease or grant. Keep it outside the approval inbox until the enrolled owner
independently reviews its exact policy digest. Publish through the existing
approval inbox and leave the live selection and pause checks unchanged:
ordinary eligibility and the exact workspace-bound grant must still be
verified by Control at admission.


### Restoring an admitted writable workspace

On normal restart, Native can reopen the exact Control admission and its
existing checkout receipt even when no legacy provisioning record exists.
The retained decision is checked on both sides of the workspace read. Native
then verifies the original grant and unexpired fence, the workspace identity,
and the saved candidate checkout before restoring continuation. This read
does not acquire a claim, run Author again, or publish a provisioning record.
A mismatching or missing original remains held. The separate legacy
provisioning route still applies to work without a verified writable decision.

### Qualification components for normal Publish owners

The normal installer handoff, restarted-Native readback, independent probe,
and plan-ready replay are separate bindings. Source presence does not enroll
an owner or select the binding in a running unit.

- The installer owner consumes the authorized exact merge and its registered
  Publish continuation. It pins the approved selector bytes as well as the
  release, launcher and entry point. It retains intent before activation and reconciles
  the same operation after an uncertain response. Only an authenticated, exact
  activation original can support completing a lost activation reply. Without
  that original, a matching running service never permits replay or rollback.
  A restarted Native can
  read and verify the exact retained checkpoint, Control request and receipt,
  and still-current Publish claim. The installer readback verifies the
  enrolled Native and installer process identities; it does not rehydrate a
  claim, admit work, or run Publish. The installer supplies the existing
  authenticated restoration path and verified installation inputs.
- The independent probe reads the exact enrolled install original, actual
  selected invocation, installed revision, current claim and bounded health
  observations. Its observer must prove the absence of model calls and live
  effects rather than infer that from a healthy process. The enrolled probe
  writes the backing health record and probe original under separate
  create-only custody. The final deployment readback consumes those originals;
  it is not used to manufacture the first probe verdict.
- The enrolled plan metadata owner can retain a plan-ready notice only once
  both source-bound heads are visible and their release/source originals match.
  Replay is a separate Native path. Its durable acknowledgement means the
  existing scheduler actually queued or coalesced a scan, not that it picked
  up an issue. No notice, probe or replay path changes the meaning of the
  original claim release or updates Linear Done.

### Expired first-plan retirement on paused Foo

This is a subject-specific maintenance operation. Keep every project paused.
The existing authority owner must enroll the receiver and its engine for
each edition separately. Preserve the selected edition's settlement, recovery
and provider behavior. Recompute its own release pins against the final
reviewed members. A standby must remain a standby. Preserve the previous
member inventory and rollback originals through the coordinated release.

The Native, Control, Publisher, SOURCE and two local Authority services
share one root-owned, single-link, mode 0440 regular file. Its group must
permit all participating identities to read it. Verify directory traversal
and file access as those identities before selecting the release. Set
`UIF_FOO_RETIREMENT_FENCE` and `UIF_FOO_RETIREMENT_FENCE_SHA256` together.
The pin covers canonical JSON with schema `uif.foo-retirement-fence/1`,
`installation_sha256` and `release_sha256`. Never replace the inode while
any participant is enrolled. Without enrollment, legacy execution has no
retirement capability.

Bind SOURCE to the metadata owner and pass `--retirement-enrollment` and
`--retirement-enrollment-sha256`. The protected
`uif.foo-retirement-enrollment/1` record binds the installation, release,
fence, Native and Control host material, both databases and socket roots,
units, reviewed file closures and clearance directory. Verify the complete
import closures and byte-verified startup before approving process identities.
An on-disk digest alone cannot establish what an existing process imported.

Build the detached Control and Publisher payloads with
`tools/delivery/render_foo_retirement_control.py` and
`tools/delivery/render_foo_retirement_publisher.py`. Keep the selected
predecessor inventory and the independently reviewed successor pins with
the coordinated release. Preserve the separate Custody installation.

Use `tools/delivery/render_foo_retirement_enrollment.py` with the protected
configuration, profile, metadata and enrollment plan and their independent
SHA-256 pins. The renderer emits the fence record, environment, enrollment
and SOURCE arguments. After protected staging, use the same inputs with
`--check` to verify the files and the two Authority peer bindings. Each
role may bind up to 512 members and 32 MiB total. The 1 MiB record limit
applies only to the enrollment and its plan. Verify the live invocations
separately after selection.

Keep SOURCE restricted to Unix sockets. On each check Native authenticates
the enrolled SOURCE process on its workspace-read socket, checks its own
loopback dashboard and returns only the digest bound to that request.
SOURCE authenticates the Native PID and UID and compares the digest to
the independent clearance. This read must work during exclusive retirement.

Use `tools/delivery/observe_foo_retirement_clearance.py` from the independent
owner context. Supply pinned configuration, profile, metadata and enrollment,
the current issue UUID, scope digest and rotation digest. The observer
reads the dashboard directly and compares two observations under a shared
lock. Its evidence cannot authorize retirement. For a scope change, stage
the separately approved current pair in the ordinary inboxes. Reserve
the importer's staged rotation option for same-scope conflicts.

The independent owner retains one `clearance-<subject digest>.json` under
that directory. The `uif.foo-retirement-clearance/1` record binds the exact
rotation, enrollment, issue identifier, six service invocations and argument
digests, paused holdings and reviewed custody inventory. Resolve every
opaque historical journal and source bundle as unrelated before accepting
its inventory pin. The clearance cannot supply a missing plan, stage,
rotation, workspace grant or standing-source approval.

SOURCE preflights the participants and repeats the proof under exclusive
lock before durable changes. An existing shared holder defers retirement.
Both stores include committed WAL state. Any matching claim, generation,
grant, attempt, effect or normal delivery holds the subject even after an
ambiguous external response. Ordinary Review and publication require these
durable antecedents. The separate assignment writer requires the protected
grant and placed workspace. A route without those prerequisites requires
independent exclusion before it can join this release.

On a lost reply, retain the two exact head archives and re-read the same
rotation. Resume missing steps only within its validity window. If the
window expires part way through retirement, preserve both archives, current
heads and all approvals for owner reconciliation. Never advance the clock
or issue a replacement on behalf of an approver. Receipt of the guarded
rotation allows the existing paired adoption path to run. Keep project
resume, first-source selection and release-driven refill under their own
existing controls.

For the separate preparation owner, run
`tools/delivery/qualify_foo_preparation_service.py` against the approved
private plan, exact detached unit and enrolled installer configuration and
profile before installation. It verifies shared peers and separate roots.
The release owner still controls invocation, reviewed production inputs,
installation and independent probe originals.
