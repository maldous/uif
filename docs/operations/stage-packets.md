# Evidence for each delivery stage

Carry the Linear issue UUID and key, project, repository, original operation
ID and owner through every stage. Pass receipt references instead of copying
transcripts or credentials. Check the [continuation guide](../agents/delivery-continuation.md)
and [environment alignment instructions](../../.agents/skills/uif-environment-alignment/SKILL.md).
For receipt selectors and lookup behavior, see the [evidence lookup guide](evidence-lookup.md).

| Stage | Who acts and with what access | Minimum read-only evidence passed forward | Receipt lookup |
| --- | --- | --- | --- |
| Intake | The scheduler reads Linear and claims eligible work within project scope. | Current outcome, dependencies, holds, claim ID and fetched develop commit and tree for the isolated checkout. | For a referenced claim receipt, use its exact `--original-locator` or stored `--receipt-key` as described below; issue identity can narrow the lookup. |
| Implementation | The editor reads and edits the isolated worktree without publisher credentials. | The host records the change against that baseline, candidate tree, affected paths and remaining uncertainties. | For a referenced baseline or change receipt, select its exact `--original-locator` or stored `--receipt-key`; compare the evidence to the recorded baseline and candidate. |
| Verification | The isolated runner checks the candidate. The publisher reads required GitHub check results for the exact PR head. | Candidate commit and tree, applicable test results, check IDs and findings. Recheck a refreshed head against its current base. | For a referenced verification receipt, use its exact `--original-locator` or stored `--receipt-key`. For a publication check receipt, look up its stored key separately from the PR receipt and follow the lookup guide's snapshot and identity checks. |
| Publication | The trusted publisher verifies ownership, scope, PR head, base and branch protections before merging. | PR link, merge commit and destination tree read from the repository. A merge grants no release or activation. | Use the publication receipt's exact `--original-locator` or stored `--receipt-key`. In a single-prefix publication index storing PR receipts as `<number>.json`, `--pr` is an alternative for that receipt; do not combine it with `--receipt-key`. |
| Settlement | The settlement writer reconciles the original claim against the current issue and destination. | Match the accepted change and any required deployment to destination receipts before marking Done. Read back the Linear state and retain its receipt. | For each referenced destination or Linear receipt, use its exact `--original-locator` or stored `--receipt-key`; compare it with the original claim and current destination. |

Use `--original-locator` only for the exact stored original location, which may
be an approved relative path or HTTPS URL. It can differ from the metadata key.
If `original_locator` is null, use `--receipt-key` with the stored path; the
reader does not substitute that path for a missing locator. Supply only known
selectors: each must match the same entry. The reader returns indexed metadata,
not receipt contents; verify the digest before reading a receipt when needed.

Read the response state, freshness and snapshot. A `miss` means no match in the
observed scope and snapshot, not proof that an operation failed or never
happened. A `held` result preserves the hold; `unavailable` means no observation
could be established. Report missing evidence and resolve configuration or
access issues before drawing conclusions. Multiple hits or a truncated result
are ambiguous for an exact receipt: narrow with another known selector and
compare snapshots before combining results. If the exact reference is missing
or ambiguity remains, report it to the owner for reconciliation against the
original operation and destination records. Do not repeat an uncertain write.
Independent eligible work can continue.

Keep timing information and live measurements separate from receipt references
and static stage evidence; do not infer current live state from an old receipt.

## Source correction before staging

When a source check fails before staging, retain the failed run and its diagnostics. Confirm that no outgoing stage or public effect exists. Recheck the original issue, owner, repository binding and permitted files before admitting a fresh correction. Preserve any unresolved outcome for reconciliation.

A fresh correction from Ready follows the normal tracker lifecycle and moves to In Review on successful completion. A correction for work already in review stays there. Preserve the tracker movement setting of an existing queued review continuation. A successful worker result still needs publisher evidence, destination readback and tracker settlement.
