# Delivery requirements

The diagram describes the outcome required for acceptance. Verify each required
step with observed evidence. Review is optional. No service is qualified by
this diagram.

```mermaid
flowchart LR
  L[Linear • eligible UIF issue] --> P[Stock delivery product on Foo]
  P --> W[Isolated implementation]
  W --> T[Check candidate and resolve defects]
  W -. optional review .-> R[Advisory findings]
  R -. assess available findings .-> T
  T --> G[GitHub publication]
  G --> D[Destination verification]
  D --> S[Linear settlement]
  S -->|Automatic pickup| L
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
