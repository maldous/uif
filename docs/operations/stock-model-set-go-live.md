# Dynamic model selection: delivery gaps and go-live plan

Evidence cutoff: **10 December 2026, 13:23–13:25 UTC** (11 December AEDT).
Implementation reviewed here: `e4bd25f705851a6d90270aaa816f0d9a03d3763b` on
`feature/uif-1359-dynamic-stock-models`. This is the continuation plan for that
feature, alongside its [model-set contract](stock-model-set-v2.md). Linear
remains the work/ownership authority. This document creates no intake queue,
claim, provider entitlement, release approval or service-control instruction.

## Intended behavior and present boundary

Native Stokowski selects an appropriate qualified provider/account/model for
**each model-using stage in the selected workflow**, using its existing discovery,
roster, pool, claim and original-operation machinery. Model visibility is a
candidate observation. The protected role/model qualification, included-cost
allowance, current issue grant and effect-time sender checks determine whether
it can actually run. One route's loss withdraws its new admissions; it does not
rewrite an in-flight attempt to another model.

| Workflow work | Supported selection and boundary |
| --- | --- |
| `assess` | Read-only enrolled Assess sources use the existing roster. The stock catalogue/allowance primitive can filter separately qualified Assess ports; v2 does not automatically enroll every visible stock model for Assess. |
| `investigate` / Author | The v2 recipe constructs exact per-model private Stock Author ports from the independently pinned qualification policy. Only their intersection with the authenticated same-peer model list and included allowance is advertised. General coding requires `author-general-coding`; an independently approved bounded edit retains its proved shape. A one-file grant or issue prose does not establish that narrower qualification. |
| `independent-review` | The existing separately enrolled reviewer selects an eligible model with independent actual lineage and reviews the exact retained Author candidate. Stock Author credentials do not become Review credentials. Model withdrawal must preserve original candidate/proof recovery. |
| `publish` and tracker/Control effects | These use the existing protected deterministic Git publisher, custody transfer, authenticated report/terminal settlement and owner fences. They need no inference model. Deterministic progress can continue when reasoning capacity is unavailable, subject to its own current authority. |
| Other selected agent states | `NativeStagePolicy` declares the role and any additional capabilities; every parsed agent state must be covered. A role declaration alone does not qualify a new sender, tool path or receipt schema. Qualify the names/aliases actually selected by that workflow, including rework, before claiming their delivery path. Gates, terminal states and deterministic actions remain Core work. |

The [provider-pool contract](provider-pool-selection.md) describes changing
catalogues and shared account limits. The earlier [AI Gateway guide](stokowski-ai-gateway.md)
describes an optional provider-specific edition, including historical mode
choices; its Cloudflare gateway and readiness-attestation configuration are not
prerequisites for this local model-set path. Foo Native, local Control and the
Foo Unix authority coordinate it. **Morgan and Cloudflare control-plane services
are not runtime dependencies.** Existing explicitly admitted provider routes may
remain available without making any particular provider mandatory.

The [semantic state-machine accounts](../architecture/state-machines/README.md)
and [native dispatch/receipt account](../architecture/state-machines/native-quota-publication-receipts.md)
remain bounded source accounts, not deployment certificates. Their useful
separation still applies: selection is not admission; a timer is not resumed
work; construction is not a mounted hook; an acknowledgment is not a verified
effect; publication metadata is not terminal acceptance. Follow those existing
boundaries without reopening their whole-area documentation work as a new gate.

## Installed, staged and unproven

At the cutoff, the private restoration journal records the successful second
coupled operation `b31b984c030f2c825b0c8e3b2317deef5fcff4c2938dbf2652a87f08cf6242e0`
(manifest `300b8cbc…`), after the first operation was conclusively rolled back.
It records a single-model Stock Author (`gpt-6.2-sol`), three independently
qualified free Review models, protected delivery hooks, and the local standing
source services. These observations describe the bounded canary installation;
they do not install the broader v2 Stock Author policy.

A direct read-only snapshot at 13:23 UTC found UIF enabled, the other five
projects paused, zero occupied pool slots, seven historical settling originals,
two retained retries and 83 UIF gates. The selected workflow file has
`UIF.max_concurrent: 1`. Native PID `1540498`, invocation
`301468e41071498cb174a9140b9bb77c`, still had `Restart=no` at 13:25 UTC.
The selected launcher's hash was `9822c134…`; its selector had no
`source_commit` field. None of these counters or identifiers proves a fresh
issue's provider execution, Git/Linear completion, automatic refill or BAU.
Re-read them at the next actual operation rather than treating this snapshot as
an enduring control command.

| Artifact | Evidence and remaining boundary |
| --- | --- |
| This feature's v2 model owner and lineage readers | Source committed at `e4bd25f…`; 71 focused offline tests ran, 70 passed and one pinned-Foo-Codex-fixture test was skipped. No live multi-model delivery was established. |
| Proposed model policy and v2 owner bridge | Prepared under the existing private restoration directory's `dynamic-stock-models-v2/`. The eight-model proposal is not an installed entitlement or eight freshly qualified senders. The bridge must consume the actual pinned private-policy verifier. |
| Catalogue/quota observation | A dated private observation reported eight visible models and included allowance on the existing account. It has expired; fresh same-peer observations and the sender's effect-time checks are required for use. |
| Full normal delivery | The installed hooks and roster are useful progress. A fresh same-original Author → independent Review → protected publication → accepted Linear terminal → release → distinct waiting issue history is still required before claiming that outcome. The v2 branch is independent of the ongoing single-model canary. |

The current private evidence continues in
`/home/user/operations/uif-restoration/UIF-1359-2026-12-08/RUNBOOK.md` and its
`canary-20261210/` operation artifacts. Retain that existing ledger and originals;
do not copy their private contents or create a competing tracker here. The
[BAU contract](business-as-usual.md#bringing-ordinary-uif-delivery-online)
already supplies the end-to-end operating objective and status vocabulary.

## Essential remaining work

Use the existing owners and carry already-authorized work through its real
bindings. These are implementation/acceptance dependencies, not additional
administrative approval checkpoints.

| Work that can proceed in parallel | Concrete completion |
| --- | --- |
| Provider/Stock owner prepares v2 beside the selected canary | Pin the real bridge, source and per-model included-only/capability policy against the existing private account, binary, login epoch, socket, PID and effective tool policy. Refresh through the existing discovery loop; added/removed/returned models and account exhaustion produce the expected current rows without another poller or scheduler. Unknown models remain unqualified. |
| Workflow/runtime owner checks actual stage coverage | Bind the selected workflow's model-using states to their declared roles and capability needs. Use the current source/placement/Control grant for each writable attempt. Preserve the exact retained per-model port for Review, publication and continuation after catalogue withdrawal or restart. No new arbitrary alias support is claimed merely because validation accepts a declaration. |
| Delivery and release owners finish the current ordinary path | Reuse the real independent reviewer, publisher principal and per-workspace custody, report/terminal owner and deployed-acceptance readers. Prepare the actual eventual candidate's deployment/probe evidence after publication. A missing future witness holds terminal preflight before intent; it must not require implementing the canary issue in advance. |
| Release owner prepares v2 selection and recovery | Build from the actual selected protected preimages, not this branch's dated installed assumptions. Keep versioned source/policy and exact rollback originals; use the existing bounded Native-only or coupled installer according to the actual changed components. Reconcile any uncertain original before another mutation. Preserve claims, held settlements, retries, ledger and effect journals. [Release procedure](foo-dynamic-release.md) |

Once these joins are ready, the single rollout writer installs the exact prepared
selection through the supported release path and reads back its real source,
role bindings and current roster. Preserve **at most one open UIF execution
slot**. Do not change the other projects' controls, take over their owners,
clear historical holds, increase the shared 64-session ceiling, or manually
create the second dispatch. The feature adds no reason to pause independent
eligible work or wait for Morgan/Cloudflare availability.

Use the current eligible first issue and distinct waiting issue in Linear;
UIF-1382 then UIF-1383 are the existing bounded canary pair while still relevant.
An already running single-model original stays with that owner/source. The v2
recipe does not need to be inserted into it to let it finish. For a fresh v2
attempt, observe actual permitted model selection and candidate capture, then
follow the same original through independent review, protected Git checks/merge,
its required deployment/readback, authenticated report/terminal outcome and slot
release. Let ordinary Native polling admit the waiting job from the resulting
current source. Record those actual receipts in the existing issue/runbook.

Quota exhaustion must close dependent model admission immediately and retain
unknown outcomes. Other genuinely qualified independent routes can continue
through their existing grants. Switching models cannot reset the account's
shared quota or cooldown. The shared local invocation mutex does not prove an
unknown provider turn has ended. Test same-original recovery without resubmitting
provider/publication effects; a disappeared model is not a replacement permit.
Unrelated model-policy additions preserve existing route identity. A change to
that model's own qualification, private policy or account retains the old
owner/source recipe until its unresolved original is reconciled.

Only report verified normal delivery after the real histories above exist.
Unattended BAU additionally needs the existing standalone supervisor/restart
policy to recover actual failed executions and the same originals without the
chat. `Restart=no` plus a successful manually supervised run does not establish
that. This distinction does not block completing a qualified ordinary issue or
preparing the separate dynamic-model extension.
