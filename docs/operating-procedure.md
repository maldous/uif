# Operating procedure

Use this guide with [AGENTS.md](../AGENTS.md) and the [recovery checklist](white-room/startup-and-recovery.md). The service has no built-in production enrollment. Commission only from accepted source on the assigned Linux account. Preserve existing owners, unresolved effects, protected evidence and all operational holds.

## Unattended delivery

For enrolled, eligible work the coordinator proceeds on verified machine
evidence alone. No routine human review count, request document, browser
session, manual confirmation or Morgan acknowledgment is required. Enforce
the configured checks and current ownership. Retry pending observations
automatically and reconcile uncertain submissions under their original IDs.
Keep scoped holds separate so unrelated eligible work progresses.

The [Morgan operating guide](agents/uif-operations.md) covers portfolio
monitoring, incident response and out-of-band administration. Do not route ordinary delivery, recovery of an existing
operation or the configured service release path through dashboard controls.
Unattended processing does not activate a frozen deployment or create missing
permissions.

Reconcile portfolio observation during each existing native Linear intake scan.
Track each project's repositories, deployment destinations and Sentry components
by verified identities. Record visibility, read permissions, delivery eligibility,
observed health and holds separately. Use the existing coordinator, approved
event notifications and durable evidence stores. Continue eligible monitoring
and delivery when Morgan or optional local inference is unavailable.

## Source and checks

Use an independent clone of the canonical GitHub repository. Confirm the current integration branch and full source identity. Run the [offline checks](../README.md#check-a-clean-checkout) with the distribution Python 3.12, Git, Bubblewrap, systemd and GitHub CLI. The App broker requires Python cryptography. Record exact tool versions with each qualification. Avoid interactive shell startup. A partially injected Git configuration is a launch defect. The unit and Git children use explicit clean environments.

Use feature branches from current develop. Keep stacked bases intact. Changes from main enter develop before release promotion by a separately scoped PR. Preserve both histories and review the release delta. Never infer a release from integration. GitHub is the source and review destination. Linear is the only work tracker.

Keep strict up-to-date checks, resolved threads, PRs, deletion and force-update protections. Verify the GitGuardian app identity. Observe a real successful pull request run of the [engineering workflow](../.github/workflows/offline-qualification.yml) and verify its app, numeric workflow ID, path and trusted Git blob. Bind the final engineering check to its trusted integration before enabling the publisher. Check all effective rules and bypass actors. Use an administrator's verified ruleset ID and update timestamp for any independently observed empty bypass list. Invalidate that evidence whenever the rules change. No routine approval count is needed.

## Build and install

From a clean reviewed checkout, compare HEAD with a fresh authenticated develop read. Preserve the old release, current unit and journal first. Verify the toolchain, contract, ownership and configured resource limits. A candidate can be packaged under an isolated prefix for qualification without enabling the service.

```sh
umask 077
revision=$(git rev-parse HEAD)
prefix="$HOME/.local/lib/uif"
/usr/bin/python3 -I -B tools/package.py "$prefix" "$revision"
/usr/bin/python3 -I -B "$prefix/$revision/uif.pyz" version
systemd-analyze --user verify "$prefix/$revision/uif.service"
```

Compare the printed tree and file hashes against a second build in an empty directory. For a first authorized installation with no existing pointer or unit, create the private directories and links below. Existing installations use the upgrade procedure.

```sh
mkdir -p "$HOME/.config/systemd/user" "$HOME/.config/uif"
ln -s "$revision" "$prefix/current"
install -m 600 "$prefix/current/uif.service" "$HOME/.config/systemd/user/uif.service"
systemctl --user daemon-reload
```

Install policy guidance separately, using a new clean, reviewed checkout at the accepted revision. Follow the [instruction installer procedure](agents/startup-template.md). Preserve the previous installation and verify the pointer, instruction discovery and consumer independently.

## Enrollment and credential custody

Store configuration under `~/.config/uif` with directory mode 0700 and personal regular files of mode 0600 or 0400. Never commit or log credentials. The user manager supplies read-only credential snapshots. Rotate through the same owner and revalidate the running consumer.

| File | Required values |
| --- | --- |
| `linear` | Dedicated team-scoped writer. Use the approved app descriptor below for an existing app enrollment or an independently authorized API key. Verify issue, workflow, project, user, relation and comment reads, authorized updates and evidence permissions. |
| `github` | Private GitHub App signing PEM. The App must be installed only on the authorized repository. |
| `github-app.json` | Numeric `app_id`, `installation_id`, `repository_id` and strings `slug`, `owner`, `repository`. |
| `delivery.json` | The deployment settings below. |
| `binding.json` | Generated by enrollment. Never copy a different workspace's binding. |
| `~/.local/state/uif-openrouter/openrouter.key` | Existing public-source Free account key with zero credit limit including BYOK. |

The App requires contents and pull requests write with actions, checks and metadata read. The broker signs at the trusted boundary and renews short-lived tokens in memory. Never use the signing key as an API token. Workers receive neither the signing key nor bearer tokens.

Prepare `delivery.json` from current owner-approved settings, using native identities and observed GitHub API values. Keep all values outside Git.

- `selectors` contains `workspace_key`, `team_key`, `project_name`, `viewer_id` and the sorted list `creator_ids`. Verify the approved human creator, workspace and viewer independently. Enrollment reads the eight workflow states and resolves immutable IDs.
- The Linear owner must verify a dedicated transition writer, its credential custody and the absence of other clients or automation acting as that writer. The service refuses a viewer in the human creator set. Distinct IDs alone cannot prove exclusive access. A changed viewer requires a separately authorized identity handover with the runtime owner, including review of every unsettled original. Never substitute a different binding in the ordinary settings migration.
- `intake_enabled` defaults to false. Standby starts the optional observer from the existing journal without opening Linear, GitHub publisher or inference clients. Existing Operations source grants are unavailable in standby. Keeping the listener online in standby does not qualify live delivery.
- `startup_fence` enables the separately authorized monitored mode when intake is enabled. The owner can start a running successor for observation with all admission closed. `service_release` controls only the standalone service installer.
- Project and repository identity come from the enrollment and the publisher. A projectless request needs an exact `Project:` or `Repository:` declaration that matches the enrolled destination, with no ambiguity or conflicting declaration. Team keys and incidental names confer no scope. The legacy `scope_terms` and `other_scopes` settings can be removed in standby.
- `hold_labels` lists explicitly approved stop labels. `deferred` lists separately approved provider exclusions. An empty list specifies no extra labels or provider exclusions. The built-in authority and zero-price checks still apply.
- `hosted_public_scope` confirms all eligible input can be processed by the enrolled public-source provider. `exclusive_custody` must be true only when the prior service, outstanding effects and publication ownership have been reconciled.
- `publisher` contains `repository`, `repository_id`, `base_branch`, `actor` (the App slug with the bot suffix), and `checks`. Each check requires `context` and numeric `app_id`. The engineering check also requires `workflow_id`, `workflow_path` and `workflow_blob_sha`. The optional `ruleset_witnesses` list binds `ruleset_id`, `updated_at` and the observed `bypass_actors` array.

Use the same executable for setup and runtime. During a freeze use `check` only on a standby configuration to verify local release and journal custody. The remaining commands below access external systems and require authorization. Enabling intake without a startup fence permits ordinary delivery immediately. With a startup fence, verify that the owner release is absent before starting the authorized successor.

```sh
app="$HOME/.local/lib/uif/current/uif.pyz"
/usr/bin/python3 -I -B "$app" enroll
/usr/bin/python3 -I -B "$app" github
/usr/bin/python3 -I -B "$app" probe
/usr/bin/python3 -I -B "$app" check
```

Review the resulting enrollment against native Linear and compare publisher metadata with the accepted repository. The probe sends a public synthetic tool request after checking price and eligibility. Check performs read-only destination checks and a provider probe. It cannot demonstrate a successful publication or a live Linear update.

### Project and inference routes

The owner maintains these settings in private `delivery.json`. Keep the original
workspace, team, app writer, workflow states, journal and selected GitHub App.
The primary project and publisher remain the default for existing operations.
Primary source qualification runs Python and documentation checks. Frontend
paths, including frontend build manifests, require a separately qualified
delivery path. An explicit browser or application acceptance condition
requires evidence from the authorised consumer before the issue can settle.

- For public delivery, set `inference_routes` to `"live"`. Every stage considers
  the enrolled account's current free tool models and exact endpoints. No
  issue, machine, time window or model list grants access. The service checks
  public disclosure authority, exclusions, tool support, context, prices,
  status and remaining quota before sending work. A public probe establishes
  connectivity. Ranking uses each stage's own results across builds. Unknown
  usage and billing holds still stop fallback. This grants no assistant access.
  To migrate a running enrollment, stop the service between attempts, preserve
  the original settings in `delivery.previous.json` and replace only
  `inference_routes`. Reconcile any outstanding recovery restrictions with
  their owner. Run `reconfigure` and verify the same generation and new
  configuration digest before starting. A remaining restriction blocks its
  build. Keep the same journal throughout. To roll back, stop between
  attempts and repeat the migration with the live settings as the previous
  configuration and the saved restricted list as the desired policy. Verify
  the restored configuration before selecting an older release.
- Restricted installations can retain a nonempty list of exact pairs. Each pair contains
  a full model ID ending in `:free` and one provider endpoint tag. Approve
  the pair against the actual account, model, endpoint and disclosure scope.
  Reject ambiguous provider tags, alternate providers, implicit paid options,
  absent allowance, nonzero pricing or unsettled usage. The explicit probe,
  active checks and delivery use this list. The optional assistant also honors
  it under its separate grant. Older configurations can start closed for
  observation. They need approved pairs before fresh delivery.
- Omit `routes` until a project and its publisher are commissioned. Each
  additional entry needs `project_id`, `project_name`, sorted `creator_ids`
  within the approved roster, a future UTC `admit_after`, `publisher`,
  `paths`, `qualification` and `check_inputs`. Use one entry per repository.
  Require the same owner, actor and trusted check producers, individually
  selected repository ID, protected develop and exact effective rules. Prove
  current access and the project's own acceptance requirements separately.
  The observation roster and read grants confer no execution rights.
- The primary publisher retains its GitGuardian and engineering checks.
  An additional repository with an independently approved Actions-only
  policy may set `publisher.project_rules_sha256`. Derive it with
  [project_rules_digest](../src/uif/publisher.py) from the complete raw
  effective rules on protected `develop`, including the ruleset source
  fields. Preserve absent keys and all parameters. Verify the active
  ruleset detail, no bypass, mandatory PR, resolved threads, stale-review
  dismissal, strict checks and CodeQL at both `all` thresholds.
  Bind every required context to the Actions App, a registered workflow
  ID, path and independently reviewed Git blob. Set `purpose` to
  `engineering` on one check and `security` on another, in distinct
  workflows. The publisher submits merge commits only. A failed matching
  push blocks a successful PR check. A push alone cannot qualify the PR.
  Conflicting associations stop publication. Wait for the exact PR and
  base or the verified test merge when associations are missing.
- Use exact public filenames or directory prefixes ending in a slash for
  `paths`. In addition to the primary text formats, a routed profile can
  cover JavaScript, TypeScript, HTML, CSS, Go and Rust source. Authorize
  only paths covered by the reviewed checks. Keep proof, operational data,
  check inputs, instruction installation, workflow changes, release and
  deployment outcomes outside this source-only adapter.
- `qualification` contains one to eight fixed argument lists. Use
  `["python3", "scripts/check-export.py"]` for a tracked check or
  `["node", "--test", "tests/example.test.mjs"]` for a tracked Node test.
  Use `["python3", "--unittest", "tests/test_example.py"]` to select an
  exact standard-library suite. This profile also supports the reviewed
  `.github/scripts/tests/test_source_gate.py` layout. It includes imported
  cases, supports package-relative imports and requires a real passing
  test. Custom discovery, replacement test runners, expected failures,
  empty suites and all-skipped suites fail qualification. The test tree,
  checks, scripts, tools and `.github` inputs stay outside editable scope.
  The [validator](../src/uif/build.py) defines the exact grammar. Compute
  `check_inputs` with `uif.build.check_inputs(work, qualification)` in an
  independently verified clean checkout. It binds the tracked check
  directories and recognized build manifests. Verify every external helper
  and the toolchain separately on the target executor. Python checks return
  success by exit code. The Node runner also requires a successful summary
  for the specified file with at least one passing test. Empty suites,
  all-skipped suites and unsupported reporters fail. Prove the checks cover
  the permitted outcomes and catch a failing case. Changes to the pinned
  inputs need a new owner review before model use.

Before writing the stopped route change, the existing verifier compares
each route's active workflows and pinned blobs with the protected tip.
It reads the public Git tree without checking out files, verifies regular
files and nonempty selected checks, compares the input digest and rereads
the tip. A mismatch leaves the original journal selection in place.
This check executes no project code. The build still has to run the
approved commands on the candidate and pass the protected workflow.

For a current journal use the following commissioning sequence only under
separate authority for the exact preimage and approved destination.

1. Close admission, drain, stop the sole unit and verify the original lock,
   journal, backup, grants, release and absence of a window. Both settings
   must have intake enabled, the startup fence on and service release off.
   Preserve the exact old settings as `delivery.previous.json`. Append only
   approved entries to either list in `delivery.json`. Confirm
   `route-startup.json` is absent. This procedure needs the complete
   event prefix, with a last sequence at most 9,996. The stopped journal
   check rejects retained monitored admission or rollout markers, even on
   completed work. If those conditions fail, keep the originals and refer
   the change to the journal owner for a separately reviewed migration.
2. Use the reviewed successor's `configure-routes` command under owner
   custody. This verifies the stopped state, originals, remote bindings and
   native server time before changing the activation key and recording the
   event in one transaction. Use a project boundary at least one second
   beyond the observed server clock. It preserves generation, cursor and
   originals. Keep the release, settings, app metadata, binding and witness
   unchanged throughout the transaction. Read back the key and event before
   any startup.
3. If the result is uncertain, inspect the original first. To reverse the
   exact committed change, stop closed, verify the unchanged original and
   exchange the two settings under the same owner. Use the same release and
   journal inodes. If a single fenced startup followed the original change,
   independently verify the invocation, release, startup and closed admission.
   Store the result of `uif.writer_handover.startup_witness(db, seq, invocation)`
   as the private `route-startup.json` in the configuration directory. Leave
   this file absent when there was no startup. Run `configure-routes` again
   and verify the restored key and inverse event before restoring the old
   selection. A scan, further startup, unsettled effect or different journal
   state requires original-owner reconciliation.
4. Prove the matched running successor and fresh observer evidence. For
   separately approved ordinary intake, supply a fresh `ordinary_after`
   with the fence change through `reconfigure`. Keep the unit stopped and
   the owner window absent through the transaction. Use a time at least one
   second beyond the verified server clock. Allow enough time to finish
   the switch. The approved server timestamp is the creation boundary.
   If startup is delayed, later creations remain eligible. Reopening
   preserves the original cutoff and excludes all creations through the
   approved boundary. It never extends an expired monitored authorization.
   An unexpected owner window during ordinary operation stops admission
   and progress at the next authority check.

### Dedicated app writer and existing journal

The Linear owner verifies one private [app actor](https://linear.app/developers/oauth-actor-authorization)
and one active team. Keep human creation separate. Confirm the exact workspace,
project, creators and eight workflow states with read-only enrollment checks.
The grant has only `read`, `issues:create` and `comments:create`. Keep the app
solely in runtime custody. A shared writer cannot establish who settled an
issue. App access is independent of Operations read grants.

For an existing enrollment the unit's `linear` input may hold a JSON descriptor
with exactly `schema`, `client_id`, `viewer_id`, `workspace_id` and `team_id`.
Use `uif-linear-confidential-pkce-v1` for a confidential authorization-code
client and `uif-linear-pkce-v1` only for a verified public-client flow. Keep
the current pair in `~/.local/state/uif/linear-writer/token.json` and the
confidential client input in the adjacent `client-secret`. The directory
must be owner-only mode 0700 and these files regular, single-link mode 0600.
Use the [grant implementation](../src/uif/linear_grant.py) for the exact state
format. Never use the descriptor for initial `enroll` or fall back to a
personal credential after an error.

The existing service loop checks renewal five minutes before expiry, including
while monitored admission is closed. The [issuer's recovery period](https://linear.app/developers/oauth-2-0-authentication#refresh-an-access-token)
bounds recovery of the original pending refresh. The local limit is 29 minutes
from first preparation. Preserve that timestamp and the current pair across
interruptions. Verify each new import while the access token is still valid.
The service persists the corroborated app, workspace and team in the same
private state. A replacement requires its own identity check. Never supply
that receipt manually or renew an unverified expired import. On refusal,
identity drift, an expired recovery interval or an unusable pending pair,
hold for owner reconciliation. An authentication error never authorizes
replaying an issue write. A deliberate standby does no renewal.

A change of writer requires the following bounded procedure using the
[stopped handover module](../src/uif/writer_handover.py) from the exact
approved archive. It has no dispatch or service-control entrypoint.

1. Obtain an independent snapshot, existing actor history, separate owner
   approval and rollback preimages. Check every original operation, effect,
   build and inference outcome. Only idle, fully reconciled state and
   untouched attempt-zero holds are supported. Retain the journal prefix.
2. Keep admission closed and the window absent. Stop the sole idle coordinator
   under its owner's authority. Confirm stopped manager state, original lock
   and database inodes, package, unit and exact before and after settings.
   Only the selector and enrolled viewer may differ. Verify the approved
   snapshot and generation before the atomic key change and receipt.
3. Seal the transfer readback before starting the closed successor. Reconcile
   uncertain results under the observed key and exact event sequence. Repair
   an interrupted settings pair only against approved preimages while stopped.
   Never create another journal, remove recovery files or reissue activation.
4. Bind any closed successor startup to the actual manager invocation, event,
   PID and release. For an authorized inverse require the original transfer
   and zero or one matching closed startup with no later event. Read back the
   inverse under restored settings before any predecessor restart. Additional
   events require independent reconciliation. Preserve the latest grant state
   even when restoring the prior service.

### Check the journal before a writer or route change

On an independently verified offline SQLite backup, open a read-only
connection and inspect the original sequence range before requesting a
stop. This check reads no issue or event bodies.

```sql
SELECT min(seq), max(seq), count(*) FROM events;
```

For a populated journal, the first sequence must be 1 and the count must
equal the last sequence. A last sequence above 9,996 leaves insufficient
room for the transfer, closed startup, inverse and restored startup before
the 10,000-event window rolls forward. A retained startup or a full window
alone cannot prove continuity. Ordinary polling can continue after this change
procedure reaches its limit.

For a writer change, use `uif.writer_handover.snapshot` on the consistent
backup with the exact previous and proposed settings, handover UUID and
release. Its result is approval input only. Recheck the stopped preimage
before transfer. A gap, an excessive tip or unresolved work requires the
journal owner's separate review. Retain verified backups, generation and
original receipts. Never renumber events, substitute the redacted Operations
index for the journal or reset activation to pass this check.

## Activation and commissioning

Verify user linger, journal location, resource headroom, absence of competing controllers and all pre-existing effects. Use the existing owner's supported retirement process. Unknown effects remain with their original owner. Never disable unrelated units. Only after successful isolated qualification and exclusive handover, activate once and start the unit.

```sh
/usr/bin/python3 -I -B "$app" activate
systemctl --user enable --now uif.service
systemctl --user status uif.service
/usr/bin/python3 -I -B "$app" status
journalctl --user -u uif.service --since today
```

Activation refuses an existing journal. Preserve the original database on every restart. Confirm one persistent MainPID, the matching executable and unit hashes, successful advancing intake and no historical admission. Confirm real pickup latency against the server creation time. The target is under 60 seconds during normal operation. A 25-second idle poll interval does not guarantee that result during builds or throttling.

Triage, Backlog and Todo enter automatic classification. In Progress denotes owned implementation. In Review covers checks, publication and destination verification. Native blockers are rechecked. Canceled and Duplicate stop further writes. Set the UIF team’s GitHub PR-open rule to No action so linking a PR preserves In Review. Keep merge-to-Done automation disabled. After rebuilding an existing PR against a newer integration tip, the publisher can reassert the same base branch once for a stale snapshot from the verified revision chain. Reconcile an uncertain submission on the original PR. All required checks must match the revised head and base before merge. Confirm the exact acceptance comment and state on the original UUID before releasing the operation.

Observe two genuinely new owner-submitted requests without manual dispatch or completion. Verify authentication, issue association, source, protected checks, merge, applicable installation, evidence, Done, release and next pickup. Separately observe an authorized interruption, logout and cold boot. A fixture, active unit or merged PR cannot qualify those stages.

## Diagnostics, upgrade and rollback

Inspect `status` for generation, cursor, active UUIDs, stages, retry times, provider evidence and errors. Use journald for bounded operational logs and the private SQLite state for original intents. Restrict journal backups to private storage and use SQLite's online backup interface. Verify integrity and restoration to an independent location. Preserve pending effects across a rollback.

On authentication, throttle or account exhaustion, verify the original grant and wait for eligible capacity. Reconcile any uncertain write by its original identity. An exact-head conditional merge may resume on the same original PR after fresh checks. Never blindly replay a push, PR, tracker mutation or comment. Investigate scope drift and unsupported deployments with the owning project. Preserve In Review through any missing acceptance proof.

The worker explicitly disables web search, file parsing and response healing
on every model call. Independently verify that account settings permit these
overrides, zero pricing and a current shared allowance before inference.

Contradictory OpenRouter billing evidence creates `openrouter-billing-hold` in
the private coordinator state directory. Delivery, the optional Operations
chat and standalone probes check it immediately before inference. Preserve
the marker and original request evidence across retries, restarts and release
changes. The account owner reconciles billing and current zero-price eligibility
before any separately authorized clearance. Other operations can continue
through stages that require no inference.

Before an authorized upgrade, verify the release and previous artifact, schema compatibility, outstanding intents, user unit and draining status. Switch the release pointer atomically under exclusive control. Reload and restart only the owned service after any unit change. Validate source, PID, health, useful polling and original-operation continuity. If these checks fail, preserve all receipts, close admission and restore the last compatible release under its original authority. Never initialize a new journal to recover a missing or damaged one. During a Linear freeze, verify that the rollback release supports standby before starting it. An older release without standby can poll and process work.

## Destination limits

The core-only service installer requires an unchanged unit. A revision-pinned
Operations installation requires a coordinated core, Operations and connector
release. The coordinator holds that service outcome before protected
publication until an applicable installer is available. The standalone
installer can select the exact accepted merge beneath later protected source
changes. It verifies the original PR and protected ancestry at each pointer
change and confirms that the candidate advances the running revision. The
original service merge reserves the service destination through settlement or
reconciliation. Independent source work can continue.

Only set `service_release` to true for an authorized service rollout after validating its publisher, restart, resource and rollback contracts. Default to false while qualifying. A service release uses the exact accepted merge, the installed trusted packager and an unchanged user unit. It checks the candidate zip in isolation, records previous and desired artifacts, then switches the release pointer. The service exits with status 75 so the same user manager starts the successor. The successor must verify the running program, active unit, original operation, successful poll, destination and rollback before settlement. If the successor cannot start, the previous pointer is the recovery reference. No automatic rollback is assumed.

A request needing a different site, release channel, or installed instruction bundle stays held before publication until that destination has a trusted adapter. The instruction installer supports the separate authorized operator procedure. Do not infer external deployment from a source merge.

See [coordinator diagnostics](observability.md) for bounded incident investigation and the disabled-by-default error transport.

## Provider retry guidance

Check `retry_at` for the scheduled time to reconsider the operation. If a
provider returns HTTP 429 with a valid `Retry-After`, `provider_not_before`
records the earliest time UIF can request inference again.

For example, if `retry_at` is 14:05 and `provider_not_before` is 14:10,
UIF can check Linear for cancellation at 14:05. That check sends no inference
request and leaves the build attempt count unchanged. At 14:10 the same
operation becomes eligible for inference on a subsequent poll, subject to
capacity and the usual delivery checks.

For a short provider deadline, UIF can reconsider the build on the first
scan after that deadline, even if failure collection finished later. A
longer deadline still permits earlier cancellation checks.

If a build is waiting for an eligible recovery policy, a matching policy
can wake it on the next scan. The check uses the original operation,
release, configuration, account and file scope. Changing a file timestamp
or restarting alone does not confer authority. Unrelated holds and unresolved
usage keep their protections. Older holds without evidence of a policy wait
retain their scheduled check. Never clear a hold or edit a retry timestamp
to trigger work.

## Monitored startup

This procedure applies only to an authorized monitored window. Retain the
one coordinator and the original generation. Require a compatible observer
and an independently verified rollback. Running mode with `startup_fence`
starts observation before the first scan, suppresses effectful Operations
tools and waits for a current deployment witness and an explicit owner
release. An older scan time is expected while admission stays closed.
Verify the local binding, descriptor, publisher key and manager credential
inputs before starting. Invalid local inputs can prevent startup. With that
local setup complete the observation listener can start before remote enrollment
checks finish. Confirm manager readiness separately. Failures in the
pre-scan enrollment loop appear in the service log
as `fenced_preflight` and leave the intake cursor untouched.

Complete any separately approved [inert correspondence regression](operations/remote.md#fenced-qualification)
while the window is absent. Verify withdrawal of the permit before intake.

1. Confirm that the release file is absent. Verify the loaded unit, process,
   invocation, owner lock, startup sequence, original journal, artifact,
   Operations sidecar, connector and current grants. Require two successive
   matching witnesses, fresh health and independent signed-in observation.
   For each new interval, including original-only continuation, use the
   [paired sampler procedure](operations/packaging.md#successor-observation).
   The service reads the exact target before and after the marked health
   sample. A partial refresh leaves intake closed until a coherent sample
   is available. During the interval the original readback remains fixed.
   The destination witness continues to expire after 60 seconds.
2. Under separate authority establish UTC opening and expiry. Confirm
   each approved outcome, creator, project and destination. Recheck work
   against native Linear, including the issue history and current owner,
   as soon as each issue exists. Resolve unjournaled earlier issues in the enrolled or unknown scope
   before opening. An identified sibling cannot grant authority or block
   unrelated fresh work.
3. The runtime owner installs the reviewed private `operations-window.json`
   atomically in the existing configuration directory. Bind `generation`,
   `opens_at`, `expires_at`, exact `target` and a list of one to three
   authorized `issues` by UUID. The target binds repository, branch, revision,
   artifact and deployment derived from the invocation. The `readback`
   object repeats that target and records `first_witness_at`,
   `second_witness_at`, `health_at` and `signed_in_at`. Follow the
   [service validator](../src/uif/service.py) for time ordering and freshness.
   Keep evidence in owner custody. File contents alone cannot establish it.
   With additional project routes, include the exact activation key as
   `configuration` and map each approved UUID to its numeric repository ID
   in `repositories`. A continuation uses only the original issue and
   operation pairs and retains the original repository binding.
4. To observe automatic pickup without a post-creation release, the enrolled
   human creator can reserve three distinct UUID v4 values before any creation
   using an authorized [Linear API](https://linear.app/developers/graphql)
   workflow supporting `IssueCreateInput.id`. Include all three in the one
   release. Have the creator submit the two genuine independent outcomes
   during the interval. Verify original native IDs, authorship, scope and
   history. Submit the third only after verified settlement and capacity
   release. The coordinator can admit any named eligible issue immediately.
   The creator controls the timing of the third submission. Reconcile any
   uncertain creation at its original UUID. A later authorized append in
   the same interval remains bounded by three and counts as intervention.
   On expiry or withdrawal preserve the original effects and reconcile possible sends
   directly. Stop any new submission. A withdrawn grant cannot cancel
   transport that already left the process.
5. After expiry, any further work requires a new explicit authorization.
   For original-only continuation obtain two new witnesses after the old
   expiry, health and signed-in readback. Supply an empty `issues` list
   and one to three `continuations` entries, each with the original
   `issue` and `operation` UUIDs. The coordinator validates the stored
   admission, generation, current authority and existing effects. It
   admits no new issue, advances no intake cursor and records separate
   continuation cycles. It cannot provide fresh polling proof for a
   service installation. Keep such a destination held for its own proof.
   Never manufacture missing prior admissions, acknowledgments or history.
6. For a later fresh batch on the same invocation, repeat the full
   preflight with a new authority interval. Obtain both witnesses after
   the previous expiry. No prior issue receives the new batch's authority.

Ordinary enabled delivery outside a monitored window does not require this
file or a manual issue release. An ordinary restart cannot extend the grant
for a recorded monitored original. Preserve an existing freeze unless its
owner expressly authorizes a transition.

Before commissioning, verify that the enrolled viewer can read native
issue history and identify an original transition from In Review to Done.
Settlement requires the acknowledged update and a later matching completion
time and history entry for that viewer on the original issue. Missing,
ambiguous, automated or conflicting transitions leave the original
unsettled. Keep other writers off the same issue during the window.

## Changing operational settings

Keep the original enrollment and journal. Stop only the authorized service under the current owner's upgrade procedure, preserve a private verified database backup and copy the previous settings to `delivery.previous.json` in the same protected directory. Prepare the new `delivery.json` there. With the service stopped, use the installed application's `reconfigure` command. It validates the original configuration digest before changing the journal key under the owner lock. It checks live tracker enrollment, repository permission and protection before enabling intake. Standby migration performs local checks without tracker or publisher access. Allowed differences are `intake_enabled`, `startup_fence`, `service_release`, `debug` and `publisher.ruleset_witnesses`. Standby also permits dropping the obsolete routing lists. Reconfirm release authority and obtain new administrator evidence for any changed rule before enabling it. New permissions, actor, enrollment or authority selectors are outside this migration. A migration never changes the activation generation, excluded identities, cursor or outstanding effects.

Verify the recorded configuration event and generation before resuming the same service. The installed command emits newline-delimited JSON. On success, match the configuration event's previous and current digests and the final result's configuration and generation to the journal. A parsing error can occur after commit. Read back the original event and active digest before any retry. For ordinary intake, allow the verified server creation boundary to pass before expecting a successful poll. If refused, preserve both configurations and inspect the original digest. Restore only the matching authorized configuration. If the migration committed, moving back requires the same checked migration with previous and desired roles reversed. Enable `debug` only for bounded observation. It emits stage and effect names without task bodies, prompts, response bodies or credentials.

## Changed integration base

A stale unpublished candidate is rebuilt on current develop. For an already published candidate, first prove the exact actor, branch, original PR if present, prior head, review disposition and absence of ambiguous publication. Run the full build and review again. The replacement commit has the fresh base and prior candidate as parents, so the same feature branch advances without discarding its history. The publisher checks the expected prior tip before updating. Recheck the original PR, exact candidate, checks and tracker authority. A competing tip, changed owner, unresolved review or uncertain older submission prevents replacement. No fallback PR is created.

An unfiltered credential roster must contain exactly the enrolled team with no next page. This restriction is independent of the selected project. A team containing multiple projects never authorizes an issue from another project. Explicit hold, discussion-only or unsupported destination instructions stop admission. If files are declared, existing and new paths share a single edit scope. Ambiguous and unsupported paths are held. The model cannot declare a deployment complete.

## Reading an interrupted operation

Inspect the original operation and its events before changing any pointer or
enrollment. If a journal write fails before the service can submit a tracker
or publication request, the service can resume a retained prepared intent
after revalidation. A persisted submission boundary without a matching result
requires destination readback. A storage error alone cannot establish whether
the request was sent. Never clear a boundary by hand. Keep an ambiguous effect
with the original operation.

Model request identifiers are local to this service. Match an inference intent
to its terminal event within the retained window. A missing outcome leaves
actual usage unknown.

For a release interruption compare the saved previous and desired manifests and both symlinks before recovery. If a sync failed after replacement, allow the existing service to reconcile its saved switch. A changed base, unexpected link, changed artifact or repeated filesystem error requires investigation. Preserve the journal and both releases. Never mark a rollout accepted from a link or a successful restart alone.

### Restricting an ordinary build to ordered Free routes

An optional private owner policy orders a nonempty subset of the delivery
account's ordinary model and endpoint pairs. An optional separate
`recovery_only` object enrolls a disjoint ordered list for this operation
on that same account. Leave existing service settings and activation
identity unchanged. With no policy at build creation ordinary selection applies.
Keep the restriction in place through settlement. To hold later attempts, keep
a restrictive expired policy in place. Removing it would restore the ordinary
enrollment on the next build. A running restricted client rechecks the policy,
binding and configuration immediately before each submission.

The owner-only file in the configuration directory is named
`recovery-<digest>.json`, using `uif.engine.digest` of the original operation
ID. Use a single JSON object with the following fields.

- `identity` matches the exact release object, configuration digest, generation,
  project ID, repository name and ID, issue UUID, operation UUID, scope digest,
  request key and sorted allowed paths. See `restrict_delivery` in service.py
  for field names.
- `account` matches the adapter quota identity. Each ordered `routes` entry is
  a three-element list containing the Free model ID, endpoint tag and expected
  provider name. Never combine separately authorized models and tags.
- `valid_from` and `expires` are timezone-aware timestamps. `public_only`
  and `defaults_verified` must both be true. `owner_receipt`, `review_receipt`
  and `account_receipt` are lowercase SHA-256 references. The owner must verify
  the underlying evidence including the effective key, provider defaults,
  disclosure scope and exact approved choices before installation.

- If present, `recovery_only.pairs` has the same row format as `routes`.
  The other three fields inside `recovery_only` are `enrollment_receipt`,
  `disclosure_receipt` and `zero_cost_receipt`. Each must reference a verified
  SHA-256 record for the exact pairing, account and scope. Never add these
  destinations to ordinary settings. Only a recorded plain HTTP 429 from
  every selected ordinary route can open recovery. Each candidate still
  needs a public qualification probe before receiving work. No account
  rotation is supported.

A new operation begins on the ordinary routes. For a retry of the same
operation under the same unchanged policy, the worker uses matched intent
and result records to avoid repeating failed routes ahead of alternatives.
If the journal already proves the ordinary routes were throttled under
that policy, the retry can start on an eligible recovery route. A different
grant or historical records without a grant binding cannot supply that proof.

When a current listing confirms a model or endpoint is unavailable, skip
that pair. Do the same when a matching provider returns a
malformed or mismatched tool response with confirmed zero cost and BYOK
disabled. Try the next eligible pair in the same authorized group
within the current attempt budget. Record terminal results before switching.
Neither absence nor a bad tool result authorizes recovery. Stop on an
identity discrepancy or unresolved accounting. Respect Retry-After and exhausted
rate limits. Reconcile uncertain usage before further inference. Recheck
the account allowance, billing hold, policy, prices and endpoint eligibility
before disclosure. Preserve the original operation and bounded retry
schedule. Never use a new account or dispatch to evade a limit.

#### Recovery window checks versus build attempts

The recovery policy defines a time window with `valid_from` and `expires`.
Outside that window the coordinator will not submit inference to any
recovery route. A scheduled recheck that falls outside the window performs
only the Linear cancellation check; it sends no inference request and
therefore leaves the build attempt count unchanged. You can confirm whether
inference was actually submitted by inspecting the journal: a terminal
`inference_submitted` event with a provider request ID means the request
left the process, while its absence means the coordinator only polled
Linear. If the original window has expired, a valid replacement
authorization (a new `recovery-<digest>.json` with a later `valid_from`
and `expires`, verified receipts, and the same operation identity) allows
the same operation to resume on recovery routes without incrementing the
attempt count, because the operation identity and policy binding are
unchanged. The attempt count advances only when inference is dispatched.

For example, suppose an operation hits 429 on all ordinary routes at 10:00
and the recovery window runs 10:05–10:15. The coordinator schedules a
recheck for 10:10. At 10:10 the window is open, so the next poll dispatches
inference on the first eligible recovery pair and records an
`inference_submitted` event—the attempt count increases by one. If instead
the recheck were scheduled for 10:20, the window would be closed; the
coordinator would only check Linear for cancellation, find none, and
schedule the next recheck. No `inference_submitted` event appears and the
attempt count stays the same. When the owner installs a new recovery file
with a window of 10:25–10:35, the 10:20 recheck (or the next poll after
10:25) can dispatch on recovery routes under the new authorization, and the
attempt count increases only at that dispatch.
