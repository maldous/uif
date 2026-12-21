# Evidence for each delivery stage

Carry the Linear issue UUID and key, project, repository, original operation
ID and owner through every stage. Pass receipt references instead of copying
transcripts or credentials. Check the [continuation guide](../agents/delivery-continuation.md)
and [environment alignment instructions](../../.agents/skills/uif-environment-alignment/SKILL.md).

| Stage | Who acts and with what access | Acceptance evidence passed forward |
| --- | --- | --- |
| Intake | The scheduler reads Linear and claims eligible work within project scope. | Current outcome, dependencies, holds, claim ID and fetched develop commit and tree for the isolated checkout. |
| Implementation | The editor reads and edits the isolated worktree without publisher credentials. | The host records the change against that baseline, candidate tree, affected paths and remaining uncertainties. |
| Verification | The isolated runner checks the candidate. The publisher reads required GitHub check results for the exact PR head. | Candidate commit and tree, applicable test results, check IDs and findings. Recheck a refreshed head against its current base. |
| Publication | The trusted publisher verifies ownership, scope, PR head, base and branch protections before merging. | PR link, merge commit and destination tree read from the repository. A merge grants no release or activation. |
| Settlement | The settlement writer reconciles the original claim against the current issue and destination. | Match the accepted change and any required deployment to destination receipts before marking Done. Read back the Linear state and retain its receipt. |

If an outcome is unknown, preserve the original operation and its receipt
locator for its owner to reconcile against the destination. Do not repeat an
uncertain write. Independent eligible work can continue.
