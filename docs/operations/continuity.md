# Journal contention and continuity checks

The coordinator owns the SQLite journal. Operations opens a separate read-only connection. A rapid series of durable commits can hold the exclusive lock across the driver's busy timeout, even when each write is short. During qualification this produced a status read failure with SQLite code 5, an HTTP 409 and a secondary broken barrier after ten seconds. The two original failures retained only the last exception. Controlled lock holds reproduced the chain, and an unforced run with the first diagnostic revision also recorded the SQLite and HTTP failures.

Only the system status snapshot can retry a busy read. It opens at most two read-only connections with at most 250 ms of SQLite busy waiting per attempt and a shared 350 ms deadline. SQLite's busy handler, progress callbacks and thread scheduling make this a cooperative limit. Other errors and requests receive no retry. After busy exhaustion only the display capability may return its last observation for up to two seconds from the original read start. It marks the result stale, preserves the original timestamp and adds the local journal_busy indicator. The remote projection retains its existing fields including state and timestamp. Health decisions and internal calls still require a fresh read. A missing, expired or failed non-busy observation cannot use this fallback. This path never replays a coordinator operation, publication, provider call or command. No journal mode, writer timeout, transaction or custody setting changes.

For reference, `read_p95_ms` measures concurrent status response latency and `stream_resume_ms` measures event stream resumption. Neither value reflects the time elapsed from Linear issue creation to coordinator pickup; such timing is captured by other diagnostics and is outside the scope of these continuity measurements.

## Reproduce in isolation

Run the [packaging checks](packaging.md) first and use an isolated environment with the optional dependencies. The continuity tool creates its own temporary database and credentials and starts a disposable loopback listener.

```sh
PYTHONPATH=src python3 -m unittest discover -s tests -p test_ops_continuity.py -v
PYTHONPATH=src python3 tools/operations/continuity.py
```

For the metrics tracked here, `stale_reads` counts only the subset of `concurrent_reads` whose results were marked stale during the check; a rejected request is a different outcome and does not contribute to `stale_reads`, even though it would otherwise qualify as a stale response.

Four readers issue 100 requests across 100 coordinator-style commits. The midpoint must show exactly the fiftieth write. Readers must observe nondecreasing counters, the final count must include every commit, and an interrupted event stream must resume at the next sequence number in under two seconds. Observe the distribution of read latency and compare baseline and loaded writes across runs. An individual reader failure aborts the peer barriers and reaches the caller. Save the first exception class and status privately. Never include request headers or session values.

The fiftieth write is the midpoint observation because it demonstrates progress while the run is still active: a durable commit at that position must be visible to readers before later writes complete. The final counter alone cannot establish that midpoint observation, since reaching the expected total at completion does not show that readers observed the counter at the required intermediate point or that it advanced during the run.

In addition to normal load, use disposable exclusive locks to test contention. Hold the first concurrent write briefly, then beyond the entire budget. The short case must return the actual status after release. A warm fixture must count stale results, verify fresh initial, midpoint and final counters and surface unavailability without a secondary barrier delay once the two-second maximum is exceeded. Keep the test separate from genuine intake, rollout and recovery evidence. A successful fixture does not establish that a live build meets its poll target.

Rollback uses the preceding reviewed release and its matching assets. No database migration is required.
