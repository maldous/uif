# Comparable job durations from stage evidence

This is an interpretation of existing evidence, not live instrumentation or a claim that every stage currently records timestamps. The [stage packets](stage-packets.md) describe what passes between stages; [the evidence index](../../src/uif/evidence_index.py) indexes supplied metadata, not a job event log.

## Identity and evidence

Carry the issue UUID and key, project, repository, original operation ID and owner across stages. The intake claim ID identifies the claimed work; distinguish separate claims and original operations even on the same issue. Join only when receipts establish the same original and stage boundary; an issue alone is not a run identifier. Preserve receipt locators and the original for uncertain outcomes rather than repeating an uncertain write.

The index can locate approved evidence by issue, issue UUID, receipt key (entry path), original locator, provenance, source revision or content hash. Repository and scope constrain the lookup; revision, snapshot and hash identify evidence versions, not stage events or necessarily the original operation ID. The operation and claim IDs must be established from the stage packets or original receipts, not assumed from index provenance. The index does not open or verify receipts. Check original receipts for event meaning, identity and timestamps. Missing, partial or stale index status is not proof that an event did not occur; ordinary lookup excludes held evidence, while explicit forensic and historical lookup can inspect it.

## Boundaries and comparability

Use elapsed UTC event times for the same original, subtracting start from end only when both endpoints are reliable, consistently defined and ordered. Report the boundary definition, outcome and evidence references with each value. These are proposed measurement boundaries; the stage packets name the evidence but do not promise timestamped events.

| Duration | Start event | End event | Supporting stage evidence and limitation |
| --- | --- | --- | --- |
| Queue | Eligible work claimed at intake | Implementation begins | Intake claim ID and current outcome; implementation receipt must establish start for that claim. This is claim-to-start, not time since issue creation or eligibility. |
| Execution | Implementation begins | Required verification completes for the candidate | Implementation candidate tree and verification results/check IDs bind the candidate; receipt timestamps must establish both events. Rechecks after a refreshed head belong to that head; do not silently join different candidates. |
| Settlement | Required verification completes for the candidate | Settlement state readback confirms reconciliation | Verification evidence, publication merge and destination tree, and settlement readback receipts establish the chain. Include publication and any required deployment before settlement; a merge alone is not settlement. If required destination evidence or either boundary is missing, settlement duration is unknown. |

Compare only jobs with the same type and boundaries: for example, ordinary change jobs requiring implementation, verification, publication and settlement may be compared with one another when their required deployment and verification policies also match. A change requiring deployment is a separate cohort from one requiring only a merge; a verification-only or no-change operation is not comparable to either full delivery cohort. Separate successful, failed and interrupted originals, and keep different retry or refreshed-head policies separate. Do not combine a retry with the interrupted original as one completed job unless a separately defined end-to-end measure explicitly links them.

An event time is when a receipt says the stage event occurred. Index `Manifest.observed_at` and `EvidenceHit.observed_at` describe when supplied evidence was observed; `Observation.attempted_at` records the latest observation attempt, and `snapshot_at` the accepted snapshot's observation time. They are not event timestamps. Later observations can retain earlier entries, and unavailable status retains the last accepted snapshot. Neither observation time nor a later receipt's arrival substitutes for a missing event time. Report missing, ambiguous, conflicting, unordered or unverified endpoints as **unknown**, never zero or an estimate; do not include unknowns in duration aggregates as completed values.

## Worked synthetic example

All times below are fictional UTC event times from assumed matching receipts, not index observation times. Both originals are ordinary merge-only change jobs under the same verification policy; they share an issue but have distinct claims and operation IDs.

| Original | Claim | Claim event | Implementation start | Verification complete | Settlement readback | Outcome |
| --- | --- | --- | --- | --- | --- | --- |
| op-A | claim-A | 09:00 | 09:05 | 09:25 | 09:32 | Settled; receipts bind candidate and merge to this original |
| op-B | claim-B | 10:00 | 10:04 | Missing | Missing | Interrupted after implementation began; original retained for reconciliation |

For op-A, queue is 5 minutes, execution is 20 minutes and settlement is 7 minutes. For op-B, queue is 4 minutes; execution and settlement are unknown because their required endpoints are missing. An index observation at 10:30 would only say when evidence was seen, not when verification or settlement happened. Do not treat op-B as completed, replace its missing times with 10:30, or attach a later retry's receipts to it without an explicit linkage and a separately defined measure.

---

## Example: outcome and cache denominators in timing

The following example illustrates key metrics reported in the UIF timing guide, including input and output token units, provider-reported cached reads, and the difference from semantic reuse. Elapsed time is shown per accepted outcome, and unknowns are explicitly indicated where evidence is absent. Invented values are clearly marked as examples.

| Metric | op-Example1 (Accepted) | op-Example2 (Interrupted) | Notes |
| --- | --- | --- | --- |
| Input tokens (units) | 10,000 | 8,000 | Tokens in original intake claim; estimate only |
| Output tokens (units) | 9,500 | 7,000 | Tokens in accepted outcome; derivable from request and actual output |
| Provider cached reads (count) | 1,500 | 1,200 | Read counts reported by provider during operation; may include automatic cache hits not semantic reuse |
| Semantic reuse (count) | 800 | 600 | Estimated semantic reuse for identical or effectively reused data segments |
| Queue elapsed time | 4m | 3m | From intake claim event to implementation start |
| Execution elapsed time | 16m | unknown | From implementation start to verification complete; unknown for interrupted case |
| Settlement elapsed time | 6m | unknown | From verification complete to settlement readback; unknown for interrupted case |
| Outcome | Accepted | Interrupted | Stated by outcome metadata and evidence receipts |

**Notes:**
- Provider cached reads may differ from semantic reuse because they include lower-level automatic caching and are reported by operational monitoring.
- Unknown elapsed times occur when evidence for start or end events is missing or not timestamped.
- Report all unknowns explicitly without substitution.

This example is purely illustrative and does not represent live telemetry or recorded events. It demonstrates how denominators and timing can be compared across different job outcomes with clear marking of evidence limitations.