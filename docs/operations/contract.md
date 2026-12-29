# Operations capability contract v1

[Unattended delivery](../operating-procedure.md#unattended-delivery) runs independently of Morgan and the dashboard. Administrative drafts and confirmations are optional interventions outside the delivery loop. Never wait for them to advance eligible work.

The integration owner controls publication and rollout. One coordinator remains the only writer of delivery state. The default installation opens no port, changes no activation and needs no extra dependency. An owner-selected, digest-verified offline bundle enables a loopback ASGI thread, bounded worker concurrency and an independent observation thread. Process failure, stale input and unavailable adapters must be visible. No observations initiate work. No new scheduler, system service or database of actionable issues is introduced.

## Shared calls

Clients use POST /api/v1/{name} with a JSON object of named parameters and receive a JSON object directly. Collections use items. Errors use a non-success HTTP status and bounded detail without request contents. GET /api/v1/events streams Server-Sent Events with integer ids and JSON data. Reconnect with Last-Event-ID. A gap requires a refresh. GET /api/v1/session reports actor, role and csrf. POST /api/v1/login takes secret and returns the same fields. POST /api/v1/logout revokes. Send X-CSRF-Token on authenticated browser POST. Machine tokens are separate, revocable and scoped. MCP uses /mcp. Keep the application private. The separately approved [Morgan origin](remote.md) exposes restricted reads and optional bounded reads, drafts and private owner correspondence through its own authenticated listener. It has no route to private HTTP, the UI or administrative execution.

| Group | Names and inputs |
|---|---|
| Runtime | get_system_status(), get_health_report(finding?), get_admin_catalog() (human administrator only), list_projects(), get_project_status(project), list_operations(), get_operation_timeline(operation), get_issue_status(issue), get_provider_capacity(), get_configuration_summary(), get_audit_history() |
| History | search_logs(query?, level?, operation?, after?, limit?, since?, until?, stage?, outcome?), inspect_error(outcome), get_history(), compare_history_releases(baseline_release,candidate_release) (private listener), get_integrations() |
| Source | get_pull_request(number), get_workflow_results(), get_deployment_evidence(), inspect_diff(base,head), get_file_history(head,path), list_files(head,path?), read_file(head,path), get_acceptance() |
| Proposals | prepare_issue(project,title,description,priority?,dependencies?,parent?,labels?,acceptance?,destination?,qualification?), prepare_configuration_change(debug_minutes), prepare_repair(operation), request_reconciliation(operation), pause_delivery(), drain_delivery(), resume_authorized_delivery(), restart_uif(), shutdown_uif() |
| Confirmation | submit_confirmed_issue(confirmation), apply_confirmed_configuration(confirmation), execute_confirmed_repair(confirmation), confirm_action(confirmation) |
| Conversation | ask(question,project,session?,route?) |

Operators can inspect current permitted evidence. Administrators may prepare consequences. Confirmation requires a human browser session, current actor, current target revision, exact payload, expiry, one use and durable identity before submission. Machine and model clients cannot confirm. Unsupported destinations fail closed. The coordinator rechecks grants and reads the original result before any further effect. The private human administrator may inspect an unsigned draft with `POST /api/v1/review_uif_draft` and a single `document` string under the same browser origin and CSRF controls. Inspection cannot submit an intent. Effects remain disconnected until separately commissioned.

## Read model

Status fields are release, pid, scans, last_sync, excluded, active, state, cpu_seconds, memory_kib, disk_free, observed_at and history. Dates are ISO 8601. Unknown values are null. Projects have id, name, enrolled, state, repository. Operations have operation, issue, stage, attempt, error, retry_at. Events have seq, at, operation, stage, outcome, level, release. Providers have name, state, model, observed_at and optional quota facts. References remain source identities. Missing evidence never implies a successful delivery. Changes in revision, artifact or deployment invalidate acceptance.

The observer opens existing journal data read-only in short bounded pages. It indexes allowlisted normalized events in private disposable projections, records gaps and archives older segments with checksums. No raw issues, logs, environment, secrets or reasoning enter projections. Persist administrative receipts independently from retention. Public projections use a separate positive allowlist, expiry and signature, and independent labelled replay. No live snapshot is approved by this contract.
