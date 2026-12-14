# State-machine architecture

Current execution behaviour is defined by the reviewed source, its tests, the
selected environment policy, and the active project contract. Read the source
and the applicable tests at the selected commit before relying on an interface.
No document in this directory establishes an installed service, authority,
claim, scheduler, or publication outcome.

## Active references

| Need | Current reference |
| --- | --- |
| Role boundaries and cross-project work | [Project integration](../../project-integration.md) |
| Startup, handoff, and recovery | [Startup and recovery](../../white-room/startup-and-recovery.md) |
| Scoped source and environment validation | [White Room guide](../../white-room/README.md) |
| Execution and review sequence | [Operating procedure](../../operating-procedure.md) |
| Environment policy and profiles | [Policy](../../agents/uif-worker-policy.md) and [profiles](../../agents/environment-profiles.json) |

The technical archive retains prior source-coverage accounts and protocol maps
for matching evidence requests. It is excluded from active discovery and never
substitutes for source or current ownership.

## Current protocol map

These identifiers name source-level contracts. They are useful navigation labels,
not deployed-service names or proof that a caller has wired the corresponding
adapter. The selected source and tests define their exact shapes.

| Area | Identifiers | Source boundary |
| --- | --- | --- |
| Continuity decisions | `UIF-CONT-PROBE`, `UIF-CONT-CAPACITY`, `UIF-CONT-ROUTES` | `src/uif/continuity.py` |
| Local custody store | `UIF-STORE-HOT-TRANSACTION`, `UIF-STORE-COLD-RETENTION`, `UIF-STORE-TASK-FENCE` | `src/uif/handoff_store.py` |
| Registry ownership and effects | `UIF-REG-REQUEST`, `UIF-REG-COORDINATOR`, `UIF-REG-MODE`, `UIF-REG-TASK`, `UIF-REG-EFFECT` | `src/uif/quota_handoff.py` |
| Native Linear scope and command adapter | `UIF-SCOPE-PROJECTION`, `UIF-QUOTA-CLI` | `src/uif/linear_scope.py`, `src/uif/quota_cli.py` |
| Native quota and publication | `UIF-NATIVE-DISPATCH`, `UIF-NATIVE-RETRY`, `UIF-NATIVE-LINEAR-WRITE`, `UIF-PUBLICATION-HANDOFF`, `UIF-PUBLICATION-RECEIPT`, `UIF-LEGACY-RECEIPT-JOIN` | `src/uif/native_quota.py`, `src/uif/publication_handoff.py`, `src/uif/legacy_receipts.py` |
| Recovery preparation | `UIF-LABEL-SOURCE`, `UIF-CUSTODY-PREPARE`, `UIF-CUSTODY-PROJECT`, `UIF-RECOVERY-UNION`, `UIF-DRIFT-COMPARE` | `tools/delivery/` and `src/uif/` |
| White Room comparison | `UIF-WR-COMPARE`, `UIF-WR-REMOTE`, `UIF-WR-CHECKPOINT`, `UIF-WR-RECOVERY`, `UIF-WR-SOURCE-MIGRATION` | `tools/white_room/` packaged as `uif.white_room` |
| Policy distribution | `UIF-POLICY-CONFORMANCE`, `UIF-POLICY-REFERENCE`, `UIF-STARTUP-INSTALL`, `UIF-MIGRATION-AUDIT` | `tools/agents/` |
| Windmill declaration and transport | `UIF-WM-DECLARATION`, `UIF-WM-MOCK-JOB`, `UIF-WM-MOCK-RECREATE`, `UIF-WM-REST-COPY`, `UIF-WM-CUSTODY-TRANSPORT` | `tools/windmill/` |
| Local Git inventory | `UIF-WR-INVENTORY` | `tools/white_room/inventory.py` |

### Contract limits

The continuity, registry, store, and White Room modules require qualified
callers and their installed consumers. They do not elect an authority, schedule
work, authenticate injected evidence, grant a claim, or perform an external
effect on their own. The command adapter uses the operating-system identity
provided by its caller. Scope projection is a pure comparison operation and
does not authenticate the expected digest. Retained receipt compatibility does
not clear an earlier uncertain effect. These limits are part of every current
integration review.
