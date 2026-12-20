# Delivery requirements

UIF is the sole portfolio parent. The UIF Linear team holds the shared UIF
project and five subprojects. CIX joined UIF and retains its repository owner
and operating holds. A GitHub account connection does not establish a second
intake or extend permission across the [project boundaries](project-integration.md).

```mermaid
flowchart TD
  U[UIF portfolio] --> A[ANQR]
  U --> O[OffMenu]
  U --> Q[CircularQuay]
  U --> X[CIX]
  U --> C[Cloud infrastructure]
```

## Delivery through one queue

Use the UIF team and the issue's specific project together. A UIF issue key
alone cannot distinguish shared work from subproject work. Keep the first
live trial scoped to the shared UIF project. Resolve each project's repository,
grant, publication destination and holds before admitting any of its work.

The diagram describes the outcome required for acceptance. Verify each required
step with observed evidence. Review is optional. No service is qualified by
this diagram.

```mermaid
flowchart LR
  L[Linear • eligible UIF issue] --> P[Itervox on Foo]
  P --> W[Isolated implementation]
  W --> T[Check candidate and resolve defects]
  W -. optional review .-> R[Advisory findings]
  R -. assess available findings .-> T
  T --> G[GitHub publication]
  G --> D[Destination verification]
  D --> S[Record settlement and confirm Linear state]
  S --> F[Verify slot release]
  F -->|Automatic pickup| L
  C[Foo local CLI] -. status and controls .-> P
```

Use the product's own persistence, concurrency and recovery controls. Preserve
the original operation when a result is unknown. A restarted product must
reconcile earlier work before allowing another effect. A provider outage must
leave accepted results intact. Continue authorized deterministic work without
waiting for reviewer availability. Use native configuration first. For each
remaining gap, isolate the smallest integration, test its failure behavior
and document how to remove it when the product supports the requirement.

## Future mathematical validation

Keep [foundation correspondence](architecture/foundation-correspondence-20261116.md)
as dated evidence. For future UIF Business Calculus comparison, associate the
issue UUID and scoped authorization with the initial state, observed execution
and any available review findings with transitions, and the verified destination revision
and settlement receipt with the terminal state. Compare native event histories
against Phase 0 definitions and Phase 1 obligations using the corresponding
reviewed editions. Check one active owner, no duplicate publication across
restart, no effect on held projects and eventual pickup under restored capacity.
Missing events leave those claims open. This supplies a proposed correspondence,
not a proof or permission to change the proof ledger or lift the Lean hold.
