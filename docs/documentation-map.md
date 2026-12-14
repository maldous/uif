# UIF documentation map

Use the smallest guide that covers the operation. Start with the
[repository instructions](../AGENTS.md). Follow the selected environment and
any stricter project requirements. Confirm the current owner and scope in Linear.

## Choose a task

| Task | Start here | Verify |
| --- | --- | --- |
| Select a role | [Policy](agents/uif-worker-policy.md) and [profiles](agents/environment-profiles.json) | [Manifest](agents/uif-worker-policy.json) and actual executor |
| Understand interfaces | [Architecture](architecture.md) and [state machines](architecture/state-machines/README.md) | Selected implementation and its tests |
| Set up or recover | [Startup](white-room/startup-and-recovery.md) and [white room](white-room/README.md) | [Environment alignment](../.agents/skills/uif-environment-alignment/SKILL.md) |
| Route work | [Procedure](operating-procedure.md) and [project integration](project-integration.md) | Scope, claim, custody and permitted effect |
| Continue delivery | [Continuation](agents/delivery-continuation.md) and [pickup](agents/ordinary-issue-pickup.md) | Original attempt and terminal receipt |
| Operate a service | [Operations](operations/README.md) and [supervision](../.agents/skills/uif-supervision/SKILL.md) | [Acceptance criteria](operations/business-as-usual.md) |
| Select tools | [Capabilities](agents/skills-and-plugins.md), [Windmill](agents/windmill-workspace.md) and [memory](agents/memory-routing.md) | Actual caller access and project scope |
| Maintain documentation | [Standard](agents/documentation-standard.md) and [validator](../tools/agents/docs/README.md) | [Generated index](agents/index.md) |

## Source interfaces

| Source | Public surface and present responsibility | Deliberate limit |
| --- | --- | --- |
| `src/uif/handoff_store.py` | `PrivateStore`, strict wire/decode and digest helpers; private single-host expected-byte persistence | Every client must reach the same host; no distributed lock or host-outage availability. |
| `src/uif/quota_handoff.py` | `Registry`, typed source/context/operation/recovery records | Records claims/intents/mode, not work selection or models. Unadapted executors are not fenced. |
| `src/uif/quota_cli.py` | `main`, packaged `uif-quota-handoff` JSON adapter | Actual OS UID is its principal; no invented RecoveryVerifier, network, installation or dispatch. |
| `src/uif/native_quota.py` | Sync/async quota boundaries and guarded Linear client seams | Requires explicit dispatch/retry/effect integration; importing it does not fence native code. |
| `src/uif/continuity.py` | `ContinuityDecider` and typed probe/capacity/operation evidence | Pure decisions require trusted injected verification; no election, schedule, credential or effect. |
| `src/uif/linear_scope.py` | `native_scope_sha256`, `normalize_issue_scope` | Pure scope projection; does not authenticate the caller's expected digest or grant admission. |
| `src/uif/legacy_receipts.py` | `ArchivePin`, `native_retained_record_id`, `build_legacy_receipt` | Pure bounded receipt normalization; actual tuple authentication and receiver/fence remain separate. |
| `tools/white_room/` packaged as `uif.white_room` | Comparison/inventory, scoped remote evidence and `WhiteRoomVerifier` transitions | Declared observations do not prove current remote permission, ownership or runtime readiness. |
| `tools/agents/` | Policy/reference checking, prefix-preserving policy installation, migration audit | Installation needs selected protected source/preimages and actual readback; source merge is not adoption. |
| `tools/windmill/`, `tools/delivery/` | Declared/offline recreation, selected drift and quota adapters | Mock reconstruction/source checks do not change or qualify the live service. |

## Evidence lookup

Use the [project archive](archive/README.md) only for a specific source or
operation record. Verify applicability with its owner before relying on it.
