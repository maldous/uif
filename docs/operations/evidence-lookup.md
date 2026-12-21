# Look up a receipt by issue or digest

Run the reader from the repository root as the user who owns the configured
index. For example, to look up an illustrative issue, run

```sh
python3 -I tools/delivery/evidence_lookup.py --issue UIF-9
```

The operator provisions `~/.config/uif/evidence-lookup.json` with
`directory`, `scope`, `repository` and `path_prefixes`. The last field is a
list. If the writer configured HTTPS receipt locations, include the same
ordered list of approved HTTPS prefixes in `locator_roots`. Omitting it
selects an empty list. A different list makes the stored scope unavailable.
The reader returns the recorded location without opening it.

Use a regular file owned by the caller with no group or other access
(mode 0600) and a private index directory (0700). The reader rejects a
symlink in place of the configuration file. Keep the configuration and
receipt data out of the repository.

Supply at least one exact selector. Each may appear once. All supplied
selectors must match the same entry.

| Selector | Value |
| --- | --- |
| `--issue` | Issue key such as `UIF-9` |
| `--issue-uuid` | Canonical lowercase issue UUID with hyphens |
| `--sha256` | 64 lowercase hexadecimal digits for the receipt digest |
| `--pr` | Positive PR number in a publication index with one configured prefix |
| `--receipt-key` | Stored metadata key under a configured receipts prefix, such as `receipts/a.json` |
| `--original-locator` | Exact stored original location, either an approved relative path or an HTTPS URL under a configured root. This can differ from the receipt key. The reader never opens it. |
| `--run` | Exact originating run ID where the scope records it as provenance |
| `--source-revision` | Full 40- or 64-digit lowercase hexadecimal source revision |

If `original_locator` is null, use `--receipt-key` for the stored path.
The reader never substitutes that path for a missing locator.

For a publication index that stores receipts as `<number>.json`, use
`--pr 42` to match the metadata key under the configured prefix. This
lookup never opens the receipt. For a stored key such as `receipts/a.json`,
use `--receipt-key receipts/a.json` instead of `--pr`. Combining the two
selectors is a command-line error.

## Match a publication to its GitHub checks

In a publication scope with the prefix `publish-next/pr-receipts`, a new
settlement can record both the publication and its checks. For PR 42,
look up each key separately.

```sh
python3 -I tools/delivery/evidence_lookup.py --pr 42
python3 -I tools/delivery/evidence_lookup.py --receipt-key publish-next/pr-receipts/42.checks.json
```

Both commands read indexed metadata only. Require two hits in the same
top-level `snapshot` before comparing them. Match `source_revision`,
`issue_uuid` and `provenance` on the hits. Each file has its own digest.
A lookup by `--run` can return both keys, so identify each hit by its path.
Older publications can lack a check receipt. A miss establishes neither
a failed check nor permission to replay the original operation.

## Resolve recorded GitHub check IDs to their original Actions runs

Use the existing publication check receipt rather than searching by branch or newest run. A publisher‑managed settlement can record both a PR receipt (`<number>.json`) and a check receipt (`<number>.checks.json`) in the same scope. Require the same snapshot before using the pair.

1. Look up the PR receipt with `--pr <number>` to obtain the `source_revision`, `issue_uuid` and `provenance`.
2. Look up the corresponding check receipt with
   `--receipt-key publish-next/pr-receipts/<number>.checks.json` **if** such a check receipt exists; otherwise, report missing evidence and stop. The check receipt records Actions CheckRun node IDs under the same provenance.
3. Verify the receipt digest before reading its checks — each file has its own SHA-256 digest that must match.
4. Pass the recorded CheckRun node IDs to the reusable GraphQL query
   defined in `docs/operations/check-runs.graphql`:
   ```
   gh api graphql -F query=@docs/operations/check-runs.graphql -f "ids[]=$CHECK_ID"
   ```
   Include `CHECK_ID` only when a recorded Actions CheckRun node ID is present; if none exists, report that no Actions build is linked and do not select another run or retrigger a job. External checks alone do not identify an Actions build; PR #441 itself has a successful external check only.

The CLI index returns metadata, not check file contents. Match `ID`, `trusted app` (from `checkSuite.app.databaseId`), `name`, `repository` (`checkSuite.commit.repository.nameWithOwner`), exact `PR head` and `conclusion`. A missing node or `workflowRun` is not build proof; the job link identifies the run, not the retained artifact or deployment. Retrieve both the PR and check receipts from the same top-level `snapshot` before comparing them; a miss establishes neither a failed check nor permission to replay the original operation.

## Trace a receipt in both directions

Read `provenance` and `source_revision` from the hit. In a scope that records
run IDs, pass those values back together as `--run` and `--source-revision`.
Check that the original key appears in the results. Other receipts can share
that origin. If the result is truncated, add the original key to narrow it.

Compare the two responses' snapshots before combining them. A later update
can advance the scope snapshot without changing an entry’s origin. These
links describe how the receipt was produced. They establish no issue
dependencies.

Read the JSON `state` before using `hits`. Exit status 0 covers two outcomes.

| State | Exit | Interpretation |
| --- | --- | --- |
| `hit` | 0 | Matching metadata exists in this observed snapshot. |
| `miss` | 0 | No match in this observed scope and snapshot. Other scopes and later events remain unknown. |
| `held` | 1 | The scope has an observation but its current state prevents use. Check freshness and preserve the hold. |
| `unavailable` | 1 | The reader could not establish an observation. Check selectors, configuration and index access before drawing conclusions. |

Exit 2 indicates a command-line error such as missing or repeated selectors.
Read the diagnostic on standard error instead of expecting a JSON result.

Compare `freshness` and `snapshot` before combining results. Hits include
the issue identity, digest, source revision, observation time and provenance.
When `truncated` is true, only the first 50 matches are shown. Narrow the
query with another selector. Use the original operation and destination
records to reconcile uncertain outcomes. A receipt never authorizes replay.

## Find blockers and dependents

Check both **Blocks** and **Blocked by** in Linear. Check sub-issues
separately because an unfinished child can block its parent. A **Related**
link alone does not establish a dependency.

In Itervox 0.3.3, an authorized viewer can pass the Linear issue key as
`identifier` to `explain_blockers` for unresolved blockers. In the
`dependencyGraphEdges` view, match that key against `targetIdentifier` to
find blockers or `sourceIdentifier` to find dependents. Check whether each
edge is resolved and distinguish tracker edges from inferred ones.

An empty graph, stale sync, missing state or incomplete page cannot prove
that no dependency exists. Check the current Linear records. For each
authorized issue, use its Linear UUID with `--issue-uuid` to find receipt
metadata. Compare freshness and snapshot before combining results.
