# Coordinator diagnostics and optional error reporting

Use the [operating procedure](operating-procedure.md) to confirm the running release and original operation. Read the installed status command and the user journal first. A successful transport, a missing event or a quiet dashboard never establishes delivery.

## Investigate an operation

Use the operation UUID from the original checkpoint to correlate the intake, build, publication and settlement records. Restrict local output to the incident window. For example, with the original UUID already in the shell variable `operation`, run the following as the service owner.

```sh
journalctl --user -u uif.service --since '1 hour ago' -o cat --no-pager |
  jq -Rc --arg op "$operation" 'fromjson? | select(.operation == $op and .operation != null) |
    {at,operation,attempt,stage,outcome,action,retry_at}'
```

The local events table keeps the latest 10,000 events. The user manager applies its own journal retention and rate limits. Preserve the original intent and destination receipts even if a log entry has expired. Use the documented debug setting for a bounded investigation. Recheck the original effect before retrying any uncertain submission. Never paste a raw event, issue or credential into a public report.

## Error-only export

The packaged unit maps the private owner file `~/.config/uif/coordinator-sentry.dsn` and uses the inert value `disabled` if absent. Provision it only for the verified coordinator destination after a scoped qualification. Only the service entrypoint can opt in by receiving the owner-approved `sentry.dsn` file in its systemd credentials directory. An absent or invalid file leaves local delivery running. Keep the DSN out of source, command arguments and logs. Never use an account token here.

The isolated distribution Python zipapp contains no third-party monitoring SDK. It uses the [Sentry envelope protocol](https://develop.sentry.dev/sdk/foundations/envelopes/) directly for one error item per request. No automatic capture, exception objects, prompts, issue data, file names, local variables, headers from other requests, attachments, traces, logs, replay or profiles are forwarded. Only known failure classes and stages pass. Each event carries a fresh event ID, time, release commit, production environment, fixed component, normalized reason and optionally the first 16 hex digits of SHA-256 of the operation UUID bytes. Use that correlation value only to narrow a local search. Confirm the full operation from the authoritative journal.

One in-process background thread can send at a time. The reporter drops concurrent events and never queues or retries. Each process allows at most one attempt per hour and one per stage and reason per day. The in-process limit resets on restart. A separate durable reservation shared by the coordinator and local agent caps submissions at six per Sentry project and three qualification submissions across the owner’s routes per rolling 24 hours. Quota responses extend the pause. Network failures and shutdown may lose telemetry without changing delivery. This local bound cannot enforce an account-wide budget.

## Commissioning and rollback

Keep monitoring and notifications disabled until the owner releases them. Before any future enablement verify the intended project, team, region, billing controls and residual error allowance. Verify the outgoing body offline, then, only with authority for live testing, confirm a single synthetic event by its exact ID at the intended project. Check absence of automatic issue actions. Any future credential mapping requires a separately reviewed, approved and packaged unit change. Use a project-specific client DSN and an owner-only credential source. The running-unit verifier rejects drop-ins and digest mismatches. Requalify the installed unit, restart, rollback and original-operation recovery before use. To disable export, withdraw the private mapping under owner custody and restart under that same procedure. Confirm the disabled fallback or restore the prior verified unit. Preserve the original enrollment and journal.

Give each portfolio role its own team and one project per independently deployed component. Keep the existing ANQR component identities. Use a lowercase product slug, adding a component suffix for separate release streams. Confirm the owner, intended hostname, environment and release source before enabling any check. For web uptime use a public read-only endpoint with no credentials, three consecutive failures and one recovery, a 30-minute interval and a 10-second timeout. Leave undeployed destinations and unsupported probes disabled. Preserve all product-specific holds. Configure notifications separately from ingestion and keep automated remediation and tracker writes off.

## Local agent outcomes

Use the approved UIF package from the original nonprivileged owner account.
The private file `sentry-agent-reporting.json` in the UIF configuration directory
maps `projects` to native Linear UUIDs, then numeric Sentry project IDs.
Each entry binds the numeric organization string, full source release SHA,
environment, allowed checks and a separate boolean qualification switch.
Keep the component DSN in an owner-only `sentry-agent-<component>.dsn` file.
Never take a DSN from a prompt, repository link or incident payload.

Use `python3 -B -m uif.ops_sentry_report result --project "$project" --component "$component" --check test --outcome failed --operation "$operation"`
only for a genuine failure under an enabled grant. Healthy results stay local.
Keep routine assistant interactions, command text and logs out of Sentry.
A qualification uses the separate `qualification` command with the project and
component only. It uses the test environment and an explicit test fingerprint.
Reopen the exact event ID before claiming ingestion. A rejected or unknown
submission consumes the reservation. Preserve it and investigate before retry.
Disable the qualification switch after the test. Revoke the route when its
scope, delegation or release changes.
