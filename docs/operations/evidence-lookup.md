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

## Check an issue for blockers and dependents (both directions)

Native Linear maintains explicit blocking relationships via `blocked-by` and `sub-issue` fields. A `Related` link alone does **not** indicate a blocker—it only shows association. In Itervox 0.3.3 an authorized viewer may use `explain_blockers <issue-uuid>` to surface unresolved blockers for an issue.

In the existing `dependencyGraphEdges` view, `targetIdentifier` represents the dependent and `sourceIdentifier` represents the blocker. To discover blockers for a given issue, filter by `target` (rows whose `targetIdentifier` equals the issue UUID). To discover dependents of a blocker, filter by `source`. These inferred edges differ from tracker‑maintained edges; treat them separately and do not merge with manual notes or sync artefacts.

Missing state, stale syncs, incomplete pages, or an empty graph cannot prove the absence of a relationship. Use the built‑in `--issue-uuid` selector to locate evidence for each authorized issue and compare snapshots and freshness before combining results. Do not rely on raw state exports, new services, authorization changes, or dispatch instructions as sources.

Example (authorized viewer):
```sh
python3 -I tools/delivery/evidence_lookup.py --issue-uuid <UUID>
python3 -I tools/delivery/evidence_lookup.py --issue <KEY>
```
