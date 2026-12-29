# Private operations source readers

The operations owner supplies read grants and adapters when enabling the private
service. The default source reader makes no network calls. The guest projection
has no source readers. These observations have no delivery or publication
authority.

| Reader | Owner-supplied inputs | Returned evidence |
| --- | --- | --- |
| Git | Checkout root, permitted full commit IDs, permitted exact files or directory prefixes ending in `/` | Committed text, files, path history and diffs for the authorized source |
| GitHub | Repository, selected full commit ID lookup, read-scoped credential or GET transport, optional deployment link hosts | Pull request metadata, workflow runs, check runs and latest status for each displayed deployment |
| Linear | Native read client, workspace and viewer UUIDs, current per-project read grants | Permitted native project inventory and issue metadata, assigned owner, parent, dependencies and existing holds |
| Acceptance | Current target lookup, existing verified receipt lookup, required criteria and optional evidence link hosts | Acceptance and individual receipt dispositions for the selected repository, branch, commit, artifact digest and deployment |
| Integrations | Optional named health checks returning an observed state and timestamp | Bounded health metadata. Sentry is disabled. |

Git reads committed objects through a fixed local command set with a five-second
deadline per call. Explicit commit and path grants apply to file contents and
both sides of a diff. Path history returns up to 30 commit IDs and timestamps
reachable from an authorized commit. Ancestor IDs in history carry no permission
to open their contents. The reader excludes symlinks, submodules, restricted path
names and detected credential text. File text is limited to 48 KiB. Lists stop
at 200 files and diffs stop at 40 changed paths or the patch budget. Truncation
and withheld content are visible in the response. Use narrow, reviewed grants
because credential detection covers known patterns.

GitHub requests use a fixed repository and the repository's current selected
revision where applicable. Pull request numbers resolve in that repository. The
response includes full base and head commit IDs. Workflow runs and check runs are
limited to the first 50 of each. Deployments are limited to eight and each has
an independent status read. Missing status is unknown. Deployment success is a
GitHub observation. UAT evidence remains separate. Links use HTTPS and a
per-reader hostname allowlist and omit credential-bearing URL components.

Linear rechecks native workspace and viewer identity on each query. Project
grants use UUIDs and include enrollment state, repository linkage and owner-owned
holds. The reader queries native Linear on demand. A grant can permit viewing
an unenrolled project. Results include only projects visible to the authenticated
reader. The issue reader fails closed on changed authority, a different issue
or a different project. Relations in both directions preserve native dependency
direction. A blocker outside the read grant is identified as restricted and
unresolved, without exposing its details. Ownership and holds are observations
from the current authorized sources.

The acceptance callback must obtain current repository, branch, full revision,
SHA-256 artifact digest and deployment identity from the existing authoritative
source. Every receipt supplies those same fields and a criterion, receipt ID,
verdict and observed time. An optional expiry limits validity. The reader checks
the target again after reading receipts. Superseded targets, expired receipts,
conflicting latest verdicts, missing criteria and failed verdicts prevent
acceptance. Return an unavailable target when authoritative identity is missing.
Only owner-reviewed receipts belong in this callback.

Network adapters remain optional. The local tests inject native response
fixtures and build a disposable Git repository. Live repository, credential,
deployment and UAT qualification belongs to the integration owner.
