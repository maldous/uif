# Morgan operating guide

Start with the [UIF Operations MCP connector](../operations/remote.md) in a fresh
signed-in ChatGPT conversation. Verify the loaded release, caller scope and
available tool schemas. Use the [capability matrix](../operations/morgan-capabilities.md)
to select the smallest applicable tool and identify its owner and verification.
Use native Linear for current work, issue writes and acceptance. UIF Operations
supplies observations, original operation evidence and owner correspondence.
Keep credentials, private payloads and raw customer logs with their custodians.

## Ordinary delivery handover

A project marked held can reflect a configured list of stop labels or
project restrictions in the observation grant. Compare the grant with the
current enrollment and issue scope. Report stale descriptions separately.
Never erase restrictions to make a status indicator green.

Use the existing coordinator's [unattended delivery](../operating-procedure.md#unattended-delivery)
receipts. Enabled, unfenced operation needs no per-issue release, dashboard
action or observer acknowledgment. Keep the existing ownership, permission,
capacity, cost and publication limits. Report these observations separately.

| Observation | Evidence to carry forward |
| --- | --- |
| Health | Match the loaded revision and invocation to the manager and listener readbacks. Record time and freshness separately from the last successful intake scan. |
| Enrollment | Match the [active binding](../operating-procedure.md#enrollment-and-credential-custody), project UUID, repository, writer, generation, cutoff and exclusions. Portfolio visibility alone confers no rights. |
| Intake | Correlate a successful `poll` and cursor with the [original admission](../architecture.md#admission-and-recovery). Only genuinely new native issues created after the applicable cutoff and satisfying current creator, ownership, dependency and hold checks qualify. An edit or move cannot refresh an old issue. A successful empty poll proves scanning only. |
| Settlement | Follow the original issue and operation UUIDs through checks, publication and each [required destination](../operating-procedure.md#destination-limits). Match the acknowledged update to subsequent native completion time and the enrolled viewer's In Review to Done history. Keep ambiguous transitions unsettled. |
| Refill | Identify a later eligible operation actually starting work in released capacity. An available slot, terminal result or `lane_retirement` alone cannot demonstrate refill. If no further eligible work is observed, leave refill unobserved. |

Hand over safe receipt references, unresolved effects and their owners.
Use [interrupted-operation recovery](../operating-procedure.md#reading-an-interrupted-operation)
for uncertain outcomes. Reuse still-applicable evidence without replay.

## Missing or stale observations

Match the signed caller and active listener profile before relying on a tool.
For failed Git reads compare full granted revisions against objects in the
configured checkout. A shallow checkout can lack every permitted revision.
Ask the source owner to reconcile the grant and object set without expanding
scope. Review the exact commit via the authorized GitHub route in the meantime.

Check each health signal against its own observation time and expiry. Read
Sentry integration evidence separately. An available query cannot establish
notification delivery. If monitoring stops, preserve the last verified scan,
release, incident identifiers and uncertain operations. Use the existing
independent recovery owner and approved urgent notification destination.
Confirm receipt and escalation through independent evidence before claiming
coverage. A scheduled observation cannot detect its own absence.

## Fenced observation and continuation

During [monitored startup](../operating-procedure.md#monitored-startup)
verify the original startup and the current owner release independently.
Before release the running listener exposes scoped observation while
effectful controls and assistant inference remain disabled. An unchanged scan time can reflect
intentional closure. Confirm it with the runtime owner before classifying
an intake incident. A source deployment list and the verified running
installation are separate observations.

During an explicitly commissioned [fenced qualification](../operations/remote.md#fenced-qualification),
only the named inert pairs can use the existing correspondence store.
Verify this invocation's signed grant, exact release and private records.
An empty qualification object belongs only to fenced observation. Before
ordinary startup follow the [profile transition](../operations/remote.md#fenced-qualification).
A retained qualification key makes the ordinary listener refuse startup,
even if the object is empty. For read-only monitoring omit qualification,
request and draft grants and omit `ask` from the operator list. Preserve
the signed identity, origins and approved reads. Confirm a connector load
on the new invocation and a signed status read after observation refresh.
A successful intake poll does not prove listener startup.

Search for `continuation` to follow a separately authorized original after its
window closes. A continuation leaves the intake cursor unchanged. Require
a later successful `poll` for fresh intake evidence. A `DuplicateOutcome`
retains the original claim. For `InferenceAccountingPending`, reconcile the
original request with the account owner before any further inference on that
operation. Keep the operation identifier even if a service restarts.

## Portfolio discovery and monitoring

Use `get_system_status`, `list_projects` and `get_project_status` where the
configured connector supports them. Verify scan time, access freshness and
release before interpreting results. Reconcile the Operations view with the
authorized native Linear workspace on every existing intake scan. Track project
UUIDs across additions, renames, archival and removals. Bind each component,
repository, deployment and Sentry project to its verified provider identity.
One Linear project can have several repositories and Sentry projects.

The current portfolio includes UIF, ANQR, OffMenu, CircularQuay, CIX, Cloud
infrastructure and Enterprise Calculus. The portfolio view and Sentry coverage
account for every project and authorized component, including newly discovered
projects. Show coverage, eligibility, health, permissions and applicable
holds. Report stale observations, unknown membership or missing scope as such.
Keep independently owned work moving. Preserve the five project roles, Cloud
infrastructure assignment, Enterprise Calculus proof custody and Lean restrictions,
the observed CIX control state and the OffMenu operating holds. Observation
provides no enrollment, delivery permission or right to change service state.

Consume findings from the existing coordinator and authorized Sentry alert
routes. Check intake freshness, pending and stalled effects, repeated failures,
capacity, authentication, deployment drift, resource pressure and production
regressions. Reuse its scan, journal and retained evidence. When Morgan is
unavailable, persist actionable findings through authorized UIF Operations
and native Linear routes. Use existing approved Sentry routes for urgency.
Monitoring, deterministic recovery and eligible delivery continue independently
of Morgan's chat, dashboard sessions and optional Codex Local allowance.

## Investigate and close an incident

1. Use `get_health_report`, `get_issue_status` and `get_operation_timeline`
   where available. Establish the affected project, component, environment,
   release, time window, severity and impact. Keep the finding and original
   operation UUID.
2. Compare the journal and [history](../operations/history.md) with native
   Linear, GitHub and the destination. Follow the immutable issue, full commit,
   PR, checks, artifact and destination deployment. A matching release label or
   branch name alone is insufficient. Seek fresh source and destination scopes
   if either is unknown.
3. Use `get_sentry` only when discovered with a matching, commissioned project
   grant. This is an optional candidate tool. Use an existing independently
   granted Sentry read when the connector lacks scope. Confirm project,
   environment, release and timestamps before correlating events, issues or
   regressions. Treat muted alerts, sampled or dropped events, exhausted quotas,
   and stale or incomplete query windows as evidence limits.
4. Determine the cause or record the exact uncertainty and next observation.
   Search native Linear by project, issue references and stable incident
   identifiers. Reuse an existing issue. Create one genuine issue only under an
   authorized native grant after checking for duplicates. Keep raw and private
   payloads outside the issue and chat.
5. Use the smallest commissioned corrective action. For code changes follow
   project ownership, independent review, protected publication and exact
   destination verification. For an administrative action follow the procedure
   below. Keep affected work scoped to its hold.
6. At the destination, verify the failing signal recovered and look for
   recurrence and collateral effects. Record safe evidence, unresolved risk
   and preventive action in the original issue. Verify all required destinations
   before settlement.

For a read-only correlation exercise, locate a completed delivery issue through
native Linear. Read the timeline for the original operation
using its immutable UUID, resolve the recorded PR and full commit
against GitHub, then compare the deployed release and environment with authorized
Sentry evidence. Report a missing grant or absent correlation as an evidence
gap. Preserve the issue state and use the existing operation identity.

## Commissioned administration and independent recovery

Verify the exact capability, current owner, individual delegation, target,
scope and active holds before preparing an action. Separate preparation,
authorization, execution and independent destination readback. When the listener grants
`request_*`, these tools record owner correspondence. An ordinary read-only
listener can omit all correspondence and status tools even when the client
still displays them. Qualification of any
request/status pair verifies that path only. A request receipt is insufficient
to establish approval, execution or a destination effect.

Use an original UUID4 request ID, opaque target handles and the smallest
allowed input. Check `get_request_status` on the original reference. If a
request response is uncertain, reuse the same request ID with identical
arguments when reconciling correspondence. Before retrying a real effect,
verify destination evidence establishes that the original submission did
not happen and confirm fresh authority. See [adapter definitions](../operations/admin-adapters.md)
and [confirmation and recovery](../operations/controls.md).

When the listener is unavailable, the current owner reconciles the original
operation through the independent [local owner procedure](../operations/remote.md#optional-owner-correspondence).
Keep the journal, admission state and original receipts. An owner coordinates
rollback or restoration for the exact artifact and matching configuration,
verifies the predecessor exited and verifies actual successor readiness.
Require the action-specific destination effect and check unrelated controls.
Preserve formal go-live for the authorized owner.

## Verify production readiness

Check source publication, installation, automatic skill discovery, tool
selection and successful invocation separately. In a fresh signed-in
conversation, discover the catalogue, perform a scoped read, correlate an
independently observed receipt and verify the active profile.
For ordinary observation, retain the existing owner-approved qualification
evidence and verify current signed reads. Exercise inert pairs only inside
their specifically authorized fenced qualification. Use the original cancelled-issue
readback required by the connector's release contract. Test denied scope,
unknown response recovery and independent destination readback per
commissioned capability.

For Sentry coverage, the owner verifies an approved redacted test event for
each eligible component, searches its event and release history, verifies the
approved alert destination, and checks observed freshness, quota and dropped-event
signals. Use bounded time ranges, filtering, sampling and deduplication with
existing free limits. Keep the authoritative UIF journal and receipts in their
original store. History readers exhaust the returned cursors for both events
and gaps when provided. Record intentionally excluded projections, proven
missing ranges and source availability that remains unknown.

The runtime owner supplies exact release, sequential unattended intake,
original-operation recovery without duplicates, logout and cold-boot evidence
where authorized. Report verified, failed, blocked, unavailable and untested
outcomes by project and capability. Source configuration and technical
qualification are separate from the owner's formal production decision.

## Verify local inputs before adoption

The source owner can check every permitted revision using the existing local
read adapter. Supply the exact installed release and owner configuration
directory. A missing revision leaves the affected source reads unavailable.
Restore the approved objects under existing custody and recheck before
signed readback. This check cannot establish complete ancestry, diff coverage
or reader authentication.

The environment owner separately compares the discoverable skill with the
reviewed clean bundle that supplies this checker, including its linked
documentation and policy. Run the appropriate command from that checkout.

```sh
python3 -I -B tools/operations/check_morgan_inputs.py --revision "$release" --config "$config_dir"
python3 -I -B tools/operations/check_morgan_inputs.py --revision "$reviewed" --skill "$skill_file"
```

Use the actual discoverable `SKILL.md` path. A copy with an identical body
can resolve into a different policy bundle. On mismatch preserve the old
target and use the authorized environment adoption procedure. Confirm fresh
client discovery, signed invocation and current rights independently.
For excluded worker events follow [retained lookup](../operations/history.md#retained-worker-stage-lookup).
