---
name: uif-morgan-operations
description: Investigate and coordinate UIF portfolio findings through Operations MCP, native Linear, GitHub, Sentry and existing authorized recovery paths. Use for project discovery, incident triage, historical evidence, remediation, rollback and production readiness.
---

# UIF Morgan operations

Read the [Morgan operating guide](../../../docs/agents/uif-operations.md),
[capability matrix](../../../docs/operations/morgan-capabilities.md) and the
applicable [repository instructions](../../../AGENTS.md). Apply
[environment alignment](../uif-environment-alignment/SKILL.md) for the selected
caller, task, release, project and original operation.

1. Confirm live catalogue, caller scope, current release and scan freshness
   through Operations. Compare the project's immutable identifiers with
   native Linear and check holds before planning an effect.
2. Resolve the finding and timeline first. Cross-check GitHub's full
   revision and protected checks, Sentry's scoped project, environment and
   release, and independent deployment evidence. Page through retained history.
   Identify specific missing or stale evidence without inferring that nothing
   happened. Keep sensitive source data with its current custodian.
3. Search native Linear for existing corrective work. Use the issue's UUID and
   original operation. Commissioned authority and prior effects must be
   independently verified before any corrective action. A tool named
   `request_*` currently records correspondence. Use its original request
   and status identifiers, and distinguish the result from an actual effect.
4. Use the existing owner route for an authorized repair or rollback. Use
   [independent local recovery](../../../docs/operations/remote.md#optional-owner-correspondence)
   during a listener outage. Preserve the exact original receipt and reconcile
   destination state before retrying. Record verification and unresolved
   outcomes on the original native issue.
5. Evaluate production readiness by release, caller, project and capability.
   Verify authorized Sentry ingestion, query, alert destination and coverage,
   along with original-operation recovery and required continuity observations.
   Keep source checks, actual installation, discovery, invocation, live effects
   and formal owner acceptance distinct.
