# Operating procedure

Read [project scope](project-integration.md), [product qualification](stock-products.md)
and [live acceptance](operations/business-as-usual.md). There is no approved
start command in this edition. No production settings have changed.

Use native Linear to recheck the project, issue, state, assignment, blockers,
scope and prior outcomes. Confirm the current remote base with
`git ls-remote origin refs/heads/develop` for UIF and compare local work with
`git status --short --branch`. Preserve dirty work and uncertain operations.
Use `codex --version` and `codex login status` to check the local client.
Neither proves funding. For a known pull request inspect
`gh pr view NUMBER --repo maldous/uif --json headRefOid,baseRefName,reviews,statusCheckRollup,mergeCommit`.
Verify the reviewed head, checks and actual destination independently before
recording settlement. A changed head needs fresh review.

## Interruption and rollback

Read the product's native status, Linear history, GitHub head and destination
before retrying. Keep uncertain work with its original owner. Stop new admission
through native controls if a grant, account, budget or project binding changes.
Do not claim restart safety until a real interruption was reconciled without
a duplicate effect. Preserve evidence through any rollback.

For the current evaluation, discard only unused isolated product downloads
after recording their hashes. No daemon, credentials, grants or production
configuration need reverting. For a later qualified release, pause intake,
reconcile in-flight work, verify data-format compatibility and restore only
the last verified stock version and its exact approved settings. If none exists,
leave admission closed. Never restore previously removed automation. Recheck
all grants, holds, destination state and original receipts before resuming.
