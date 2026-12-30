# UIF Operations field guide

[Unattended delivery](../operating-procedure.md#unattended-delivery) runs independently of Morgan and the dashboard. Owner correspondence and commissioned administrative actions sit outside the ordinary delivery loop. Continue eligible work while an independent request is pending.

Follow the [Morgan operating guide](../agents/uif-operations.md) for portfolio investigation and verify each control in the [capability matrix](morgan-capabilities.md) before acting.

Use this guide to investigate a finding, follow the original work and test whether a change helped. The service owner holds rollout and publication authority. The [delivery ledger](ledger.json) distinguishes source qualification from live acceptance.

See [release and UAT evidence](uat.md), [desktop host qualification](desktop-qualification.md) and [continuity under contention](continuity.md) for the checks that can run in isolation.

## Investigate a change in health

1. In the authenticated workbench, check Overview for the release, scan time and unavailable sources. Open **Health checks**. Select a finding to get its private fragment link. Record the ID, observation time, release and relevant operation. A copy of this reference can be used by another authorised observer. Keep it out of public reports.
2. Check the evidence link. Compare the local journal with independent GitHub checks, destination receipts, native Linear state or an authorised error report. A provider catalogue entry cannot establish availability. Refresh the source if its age or scope is unknown.
3. Search native Linear for existing corrective work. Preserve any operation that may already have submitted an effect. Use **Linear** to inspect the existing issue or preview a proposed change for the enrolled project. State the baseline, measurable expected result, qualification steps, destination and rollback condition. Never put raw logs or private credentials in the proposal.
4. Only the authorised native creator can submit after a separate confirmation and identity check. This build stops at preview. Record the resulting native issue UUID once verified. No approval, status change or observation from Morgan is required for the coordinator to progress. Project holds and normal admission rules still apply.
5. Reopen the finding link, enter that issue UUID under **Corrective work** and check progress. This lookup does not establish association by itself. Verify the original finding reference in the issue. Follow the operation timeline, exact PR head, checks, artifact and deployment. Keep the issue in review while required destination evidence is missing.
6. Compare the new observation with the previous condition and the stated metric over an agreed time window. Check for recurrence and regressions. An improved reading alone cannot establish causation or approve a deployment. Record the independent verification on the original native issue under its owner's authority.

The local observer samples existing projections about every 30 seconds when indexing is available. No external check, repair or issue is triggered. An ID identifies a condition within a release, including its operation and issue when present. Repeated samples share first and last timestamps and a count. Samples can be discontinuous. The private index keeps up to 10,000 conditions and removes those last seen outside its retention window on subsequent samples. Transient findings between samples may be missing. A missing sample, missing operation or unknown signal cannot prove recovery. For a previously impaired condition, `now_current` needs a current source observation later than the last impaired sample. The interface supplies a comparison, without attributing it to a change.

## Read from a client

Use the [client setup](transport.md) for authenticated OpenAPI, CLI and MCP. Discover the caller's authorised tools before invoking them. Run from a reviewed checkout with the package on the Python path and the credentials supplied by the local custodian.

```sh
python -m uif.ops_cli list
python -m uif.ops_cli get_health_report
python -m uif.ops_cli get_health_report --finding "$finding"
python -m uif.ops_cli get_issue_status --issue "$issue"
python -m uif.ops_cli get_operation_timeline --operation "$operation"
```

Morgan uses the same finding and original operation IDs through a [dedicated restricted connector](remote.md). Its issue lookup covers observed journal operations. A new native issue may have no journal record yet. Morgan can independently compare evidence and propose work. Use native Linear for issue creation or updates under its existing scope. Administrative correspondence requires the existing owner to verify the binding, authorize the effect and provide destination readback. See the [catalogue of controls](admin-adapters.md) for the exact confirmation and recovery boundaries.

For the local desktop host, add an `mcp_servers.operations` entry in the owner's selected Codex configuration with `url` set to the private loopback origin plus `/mcp` and `bearer_token_env_var` naming the approved launcher-supplied secret. Never paste the bearer into the configuration. Confirm the actual desktop instance sees the entry and exposes only its scopes. Compare a read with the dashboard, reconnect, then revoke the test credential. The bundled app-server test uses a temporary home. Actual ChatGPT conversation discovery, remote OAuth and desktop recovery are separate acceptance tests. Dot remains local-client only.

In **Activity**, pause the viewer and resume from its cursor. Refresh after a gap. **History** searches normalised evidence and saves filters for the current browser tab. Sign out when finished. [History and retention](history.md) describes source limits and exports. **Wallboard** offers rotation, pause, density and fullscreen. Use the isolated `?demo=1#wallboard` rendering for display in shared rooms. Check for the demonstration banner. Times default to Melbourne. Use the display settings for UTC, local time, layout direction and theme.

## Deploy or withdraw a read-only candidate

The runtime custodian checks the accepted source, protected checks, clean tree, single writer, active operation custody and deployment window first. Follow [offline packaging](packaging.md). Retain the prior archive and its digest. Rebuild for each exact target revision, including changes to tracked documentation. Use the existing user service and credential custodian. A second UIF service is unnecessary.

The optional listener requires a private, single-link `~/.config/uif/operations.json` with exactly these fields.

| Field | Value |
| --- | --- |
| release | Full installed commit matching the archive and sidecar |
| manifest | Detached SHA-256 digest of the sidecar manifest |
| read_only | Boolean true |
| port | Approved unused loopback port from 1024 to 65535 |
| origins | One to four exact allowed browser origins, loopback HTTP with that port or approved private tailnet HTTPS |

Use owner-only directories and files. Provision role secrets and scoped machine credentials in the separate private Operations auth directory under the sibling of the UIF state directory. No browser session implies individual write approval. The listener starts after the first authenticated scan. A configuration or bundle failure suppresses its startup. Inspect the safe failure class in the user journal. Check the listener's process ID against the sole existing user unit, scans on both sides of a poll, release, exclusion count, original operation identities and retained evidence. Check an unauthenticated denial before any network extension. A private HTTPS proxy must preserve the approved origin and reach only the private loopback listener.

Source grants are optional. The private `sources.json` beside the listener configuration supplies `release`, timezone-aware `expires` and one or more of the following blocks. Use the [source reader guide](sources.md) and tests for the exact schemas.

- Git uses `git.checkout`, `paths` and full `revisions`. GitHub uses `github.deployment_hosts` and a dedicated `operations-github-read` credential.
- Linear uses `linear.workspace`, `viewer`, `grants` and a dedicated `operations-linear-read` credential. Recheck workspace, repository and project identities on migration.
- Acceptance uses `acceptance.target`, `required`, `link_hosts`, the approved receipt array in `operations-acceptance.json` and independent `target` and `observed_at` in `operations-destination.json` no older than one minute.
- The dashboard reads optional `operations-health.json` with `release` and one item per observed [owner signal](../../src/uif/ops_health.py). Each needs a bounded state, `observed_at` and `valid_until`. A signal older than five minutes, expired, ambiguous or unavailable is unknown. The [monitored opening](packaging.md#successor-observation) requires the current three-signal Foo sample and its matching destination. Never supply credential values. Scheduled external probes and changes to quotas require separate ownership. [Provider behaviour](chat.md) describes deterministic fallback.

For withdrawal, the responsible owner first removes any external route, revokes its authorisation and checks that access has stopped. Withhold the optional configuration during the approved lifecycle transition. Restore the verified prior release and matching prior configuration where applicable. Preserve the activation generation, cutoff, journal, holds, projections, pending commands and original receipts. Recheck exactly one successor, accepted archive and advancing polls. An interrupted effect stays with its original identity. A stopped process cannot answer a dashboard request. Follow [local recovery](controls.md) through the independent owner. Emergency rollback and restoration remain separately authorised actions even when an incident is active.

## Guest release

Publish only the reviewed contents of `web/public-dist`. Without a verification key it runs the labelled replay. For a separately approved snapshot release, compile only the public verification key into the guest build. The authorised publisher signs approved aggregate counters through `uif.ops_guest.sign`, keeps the private key in its credential facility and publishes only the signed packet as `snapshot.json` with caching disabled. The browser verifies an envelope up to 2 KiB, a maximum lifetime of five minutes and seven daily counts. Remove the packet and purge caches to withdraw. Already open clients check every 30 seconds while active and on return to the tab. Remove the route for a complete withdrawal. Verify the approved content, route, replay label and absence of private network requests. Keep the existing portfolio site intact.
