# Operations history

The private history observer reads `state.db` from the existing coordinator journal.
Each poll fetches at most 500 new source events and checks the previous cursor
record in one SQLite read-only transaction. The observer closes the source
connection before indexing or compressing an archive. A locked or unavailable
source preserves the cursor and reports the interruption. A changed journal
identity, a missing source range, and malformed or unsupported records produce
gap markers. A lower source sequence or a changed cursor record starts a new
observation epoch. Original projected observations remain available and a gap
marks the rewind. This check can identify a rewrite when the previous cursor
record still exists and its allowlisted fields changed.

A source lock does not discard or advance the saved cursor. Because the cursor
is retained, the next successful poll resumes from the last observed sequence and
checks the prior cursor record before indexing further events.

The history index uses SQLite WAL with built-in FTS5. It uses a private directory
owned by the existing service account. Indexed fields are the local sequence,
UTC timestamp, operation UUID, stage, outcome class, level, release revision
when known, and attempt number when known. Stage, outcome, and level use closed
vocabularies. The source journal retains issue content, effect details, provider
messages, and other raw fields in its existing custody.

An `event_unavailable` marker means an individual event was not included in
the projection. Inspect its classification where available. The candidate
calls a source event `intentionally_excluded` only when it can read the
matching journal at a verified checkpoint and confirm an excluded worker stage.
A recorded missing source range is `missing`. Ambiguous, malformed, replaced
or unreadable evidence remains `unknown`. Preserve the original journal
and marker even when the source can explain the gap.

## Read history

- `History.search()` returns at most 100 events oldest first. Use `next_after`
  for another page. Search terms are literal tokens joined by AND. Exact filters
  include level, operation UUID, stage, outcome, and UTC time bounds `since`
  (inclusive) and `until` (exclusive).
- `History.inspect()` accepts a decimal sequence or a normalized outcome class.
- `History.events(after)` replays up to 100 records from a saved event id.
  A gap marker requires a refresh. Use the returned latest observed sequence
  after refreshing the read model.
- `History.summary()` provides source observation status and time, the most recent
  gaps and archive segments, per-level daily counts for 30 UTC calendar days,
  seven-day error groups by stage and outcome, and disk free space. In the
  candidate, `gap_total` reports the marker count and a page shows at most
  100 markers in descending marker sequence. Set `before_gap` to
  `next_before_gap` for the next page. A null continuation ends the list.
  Refresh page one for new observations during a long traversal.
- `History.export(**filters)` returns one JSONL page and its continuation cursor.

## Compare recorded releases

In the signed-in workbench, open History and enter two distinct, full release
revisions. The Activity search results show the release recorded on each event.
The comparison uses one active-index snapshot and reports the first and last
attributed observation, total events, counts by level and up to eight warning
or error groups for each requested revision.

Events without a recorded release and archived events are outside the comparison.
If either revision has no attributed events in the active index, its counts and
dates are unavailable. Check the history gaps, archive coverage and observation
windows before interpreting differences. These counts describe retained events and
cannot establish release reliability or causation.

`compare_history_releases` accepts `baseline_release` and `candidate_release`
from a signed-in browser session or an explicitly scoped local machine caller.
`get_history` continues to return the summary. Use the gap cursor only in a
caller whose active schema advertises it. Gap marker pagination and
`next_after` event search are separate.

## Retention and archives

The active index retains 90 days by default. The observer can set
`History(directory, retention_days=...)` to an integer between 1 and 36,500.
Each maintenance pass seals up to 500 older records to a private gzip segment. It writes and syncs the compressed file before
committing the manifest and removing the indexed rows. One interrupted pass may
leave a file without a manifest entry. A retry can reuse the same verified bytes.
`History.segment(name)` checks the compressed file length and SHA-256 digest from
the manifest before returning decoded JSONL. An integrity failure is recorded
in archive health. The index keeps replay gap and import cursor metadata.
Administrative receipts are committed separately from event ingestion and remain
available after event archival. The receipt API binds each receipt identity to
one action and status. Archive segments stay on disk until handled through the
existing private storage custody. Projection, import, and archive writes pause
when free space is under 64 MiB or disk space cannot be read. The observer
preserves its source cursor and resumes when the reserve is available. Existing
indexed results and separately recorded administrative receipts remain readable.

## Optional journal import

A local operator with the necessary access can feed an existing journalctl JSONL
export through standard input.

```bash
PYTHONPATH=src python tools/operations/history_import.py /path/to/private/history < journal.jsonl
```

The importer projects the UIF JSON in `MESSAGE` using the same allowlist and uses
a hash of `__CURSOR` to suppress repeated import of the same journalctl record.
Use a source-filtered export for the authorized UIF instance and date range.
SQLite journal observations and journalctl imports have independent identities,
so overlapping date ranges may count the same occurrence twice. Stream ingestion
commits bounded pages. An oversized record aborts its current page and leaves
earlier pages durable.

## Qualification

The deterministic benchmark built an actual SQLite index containing 120,000
events on Foo with Python 3.12.3 and SQLite 3.45.1. Indexing took 10.338 seconds
across 240 source pages plus an empty terminal poll. Each p95 is measured over
200 bounded calls with advancing cursors or varying identities.

| Call | p95 |
| --- | ---: |
| Common FTS terms | 0.767 ms |
| Error FTS with level filter | 0.755 ms |
| Operation filter | 0.728 ms |
| Event replay | 0.501 ms |
| Trends and incident summary | 0.400 ms |

Reproduce locally with `PYTHONPATH=src python tools/operations/history_benchmark.py`.
These measurements cover the local read model with synthetic data. Live service
delivery and end-to-end transport have separate acceptance checks.

## Process measurements and system exceptions

The existing observer samples every 30 seconds after a successful sync. Disk safeguards and source failures can create gaps. A reader never triggers collection. There is no separate timer service. The private history database adds a telemetry table with timestamp and flagged-sample indexes. It holds at most 259,200 samples and prunes on subsequent successful writes at the shorter of configured detail retention and 90 days. The telemetry table is separate from event archives and receipts. An older reader can ignore the added table. Preserve the file with the original observation store on rollback.

Private `get_history` includes up to 120 chronological samples from the last hour in `telemetry` and up to 60 flagged samples in reverse time order across retained history in `telemetry_exceptions`. These fields are excluded from the restricted remote projection and the guest build. Multiple samples can describe one sustained condition. Missing values stay null. A missing or empty series cannot establish health.

| Field | Measurement |
| --- | --- |
| at | UTC observation time |
| cpu_pct | Process CPU seconds divided by elapsed monotonic seconds as a percentage of one core. May exceed 100. First, restarted and long-gap samples have no delta. |
| rss_bytes | Current Linux process resident pages converted to bytes |
| disk_free_bytes | Space available on journal storage |
| poll_age_s | Seconds since the last recorded sync, unavailable during explicit standby |
| scans, active | Coordinator scan counter and active operations at observation |
| exceptions | Poll older than 60 seconds, free disk below 1 GiB or a positive host-wide full memory stall average over ten seconds |

Host pressure can originate outside UIF. These measurements cover the coordinator process and journal storage. They do not represent the complete systemd control group or prove causation. To investigate, compare readings at the flagged time, check Health checks, then inspect recorded incidents and original operation timelines before proposing a correction.

## Retained worker stage lookup

The history custodian may authorize an exact stage lookup for a verified
original on the signed, pinned ordinary Operations connector. This optional
route is closed by default. The usual marker list, full-text search, private
clients, monitored starts and correspondence remain unchanged. Listing a
marker confers no permission to search the excluded event.

The owner first verifies the existing caller, workspace, enrolled UIF project,
source grant, journal identity, generation, active checkpoint, original issue,
operation and exact running deployment. A replaced journal, nonzero epoch,
expired retention or absent original project binding leaves lookup unavailable.
Do not infer historical membership from a current project or rewrite a marker.

Only after separate disclosure approval, the owner can supply the private
`operations-retained.json` beside the existing source grants. Keep the file
single-linked, owner-only and at most 64 KiB. Its exact fields are listed below.

| Field | Required binding |
| --- | --- |
| `purpose` | `retained-worker-stage` |
| `principal` | Existing Operations principal digest over the canonical signed origin configuration, including issuer, audience, origin and approved email. |
| `connector` | SHA-256 of the canonical verified connector pin, including the dependency digest. The owner file must still match the loaded pin. |
| `target` | Complete manager-bound repository, branch, revision, artifact and invocation-derived deployment. The source target and fresh independent witness must agree. |
| `workspace`, `project` | Existing native workspace and enrolled project UUIDs under the current read grant. |
| `journal` | Verified private history source identity bound to the device, inode and generation. |
| `expires` | Timezone-aware expiry no later than the existing source grant. |
| `items` | One to 500 approved arrays of marker sequence, source sequence, operation UUID, issue UUID and original row digest, in that order. Each authorizes disclosure of that original marker and its worker stage. |

Compute the row digest in existing custody as SHA-256 over UTF-8 bytes of
the canonical array of source sequence, exact event timestamp string,
operation UUID and exact stored event JSON string. Use the compact sorted
JSON encoding from `uif.ops_requests.canonical` for all three digests.
Keep original payloads with their owner. The byte limit can constrain the
number of items below 500. Each grant covers only its explicitly listed scope.

Use `search_logs` with an exact `stage` of `probe`, `implement`,
`review_checkpoint`, `checkout`, `qualification` or `correct` and only the optional
`limit` and `after` arguments. Each returned `seq` refers to the original
marker. Follow `next_after` until null within that scope. The response omits
global totals, payloads and unrelated sequence information. Never count a
stage match as a second event. On denial, changed permissions or uncertain
source availability, consult the custodian and keep the original evidence.
Withdraw the optional grant under owner control to close the route. No code
in the reader installs a grant or changes the journal.
