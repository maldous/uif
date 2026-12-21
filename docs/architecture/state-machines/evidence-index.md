# SQLite evidence index writes

This account covers one approved scope at `maldous/uif` revision
`214227817a18e3d264d7892c2c755c04d7fd0d35`. It describes the
[writer](../../../src/uif/evidence_index.py) and its
[fixtures](../../../tests/delivery/test_evidence_index.py).
It adds no entries to the D1 or H1 inventories.

```mermaid
stateDiagram-v2
    [*] --> Empty
    Empty --> Observed: first complete manifest
    Empty --> Unavailable: partial, missing or stale
    Observed --> Observed: accepted complete manifest or delta
    Observed --> Unavailable: retain last snapshot
    Unavailable --> Unavailable: repeat or update unavailable observation
    Unavailable --> Observed: accept fresh manifest against current base
```

## Commit or retain the current head

- The first snapshot requires a complete manifest with a null base, even
  after an unavailable observation. New writes cite the current snapshot
  and advance the last attempt time. An exact retry of the current manifest
  returns the existing head before either check, preserving its freshness
  state. A stale base or time cannot overwrite it.
- A complete manifest implicitly removes omitted paths in its scope and
  forbids explicit deletions. A delta deletes only named paths. A missing
  deletion target rolls back the entire transaction, including earlier
  deletions.
- Partial, missing and stale observations retain the last accepted snapshot,
  if any. Ordinary lookup hides those records. Forensic lookup can inspect
  them with their status. Only an observed empty result establishes a miss.

See `apply` and `note_unavailable` (writer lines 384–482) and fixtures
102–175.

## Writer exclusion and recovery

The nonblocking exclusive lock rejects a second writer. The killed-writer
fixture leaves a hot SQLite journal. Read-only lookup reports unavailability.
A journal with mode 0644 prevents a write. Once private mode 0600 is
restored, the next authorized write recovers the committed data and clears
the journal. The interrupted digest has no hits and the original digest
returns 100 rows at a limit of 100. See `_connect` (lines 248–300) and
fixtures 198–282.
