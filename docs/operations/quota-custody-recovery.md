# Recover work interrupted by an account quota

A cleared cooldown lets the scheduler consider fresh eligible work.
It says nothing about the outcome of an earlier request. Keep the original
owner, workspace, edits and receipts intact while you check what happened.

## Trace the original

1. Match the native Linear UUID to the scheduler's issue ID. Compare the
   current owner, scope, dependencies and holds with the recorded assignment.
   Titles and descriptions can change.
2. Match the original run ID to its repository, base revision, workspace and
   session. Inspect the retained changes and last recorded action read-only.
   A quota response can arrive after a worker has already edited files.
3. Check the account cooldown separately from the original quota custody
   record. A later successful request on another issue proves only that
   capacity was available. Look for a continuation explicitly tied to the
   original run and its receipt before reporting recovery.
4. Check the destination independently. For source work, compare the intended
   change with the protected pull request, merge parents, tree and current
   target branch. Verify any required deployment separately. Then read back
   the Linear status and delivery evidence on the same UUID.

## Choose the next action

Use [verified-unsent recovery](native-verified-unsent-recovery.md) only when
the original evidence proves the request stopped before its first model
action and the documented prerequisites hold. Missing logs cannot prove this.

For a started or uncertain operation, keep custody with the existing owner.
Do not replay the request or try to clear custody with `provide-input`,
`resume` or `dismiss`. Record the unresolved effect and the evidence needed.
If the owner separately authorizes reconciliation, check for an existing
delivery first. Record any independently delivered correction separately
from the interrupted run.

## Example

A documentation worker edits a page before hitting a quota. After cooldown,
a different issue merges. The first workspace still contains a partial edit
and its pull request has no merge receipt. Preserve the edit and record that
publication remains unverified. If the owner later integrates a reviewed
correction, verify the merged page and the original issue's settlement.
Attribute the result to that correction and leave the first run's outcome
unresolved unless new evidence establishes it.
