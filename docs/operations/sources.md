# Private operations source readers

The operations owner supplies read grants and adapters when enabling the private
service. The default source reader makes no network calls. The guest projection
has no source readers. These observations have no delivery or publication
authority.

| Reader | Owner-supplied inputs | Returned evidence |
| --- | --- | --- |
| Git | Checkout root, permitted full commit IDs, permitted exact files or directory prefixes ending in `/` | Committed text, files, path history and diffs for the authorized source |
| GitHub | Repository, selected full commit ID lookup, read-scoped credential or GET transport, optional deployment link hosts | Pull requests, reviews, comment groups, workflow attempts, jobs, checks, deployment statuses and published releases |
| Linear | Native read client, workspace and viewer UUIDs, current per-project read grants | Permitted native project inventory and issue metadata, assigned owner, parent, dependencies and existing holds |
| Acceptance | Current target lookup, existing verified receipt lookup, required criteria and optional evidence link hosts | Acceptance and individual receipt dispositions for the selected repository, branch, commit, artifact digest and deployment |
| Integrations | Optional named health checks returning an observed state and timestamp | Bounded health metadata. Missing or stale integration evidence leaves coverage unknown. |
| Sentry candidate | Existing organization ID, workspace project UUID-to-Sentry component ID bindings and a dedicated read credential | Project-scoped normalized history, inventory visibility, reported error outcomes and bounded alert rule metadata |

Git reads committed objects through a fixed local command set with a five-second
deadline per call. Explicit commit and path grants apply to file contents and
both sides of a diff. Path history returns up to 30 commit IDs and timestamps
reachable from an authorized commit. Ancestor IDs in history carry no permission
to open their contents. The reader excludes symlinks, submodules, restricted path
names and detected credential text. File text is limited to 48 KiB. Lists stop
at 200 files and diffs stop at 40 changed paths or the patch budget. Truncation
and withheld content are visible in the response. Use narrow, reviewed grants
because credential detection covers known patterns.

GitHub uses the same repository-scoped GET transport and read credential for
all evidence. Each supplemental collection reports an observed page with
`truncated`, or an explicit `denied`, `unavailable` or `not_sampled` result.
A full list page with no count is treated as potentially truncated. The
primary and supplemental requests share a deadline of four seconds per pull
request lookup, eight seconds per workflow lookup and 36 seconds per deployment
lookup. Each response is limited to 2 MiB. The socket timeout applies to
individual operations. A call can return later, but a response that took four
seconds or exhausted the shared budget is unavailable. The reader checks
supplied parent IDs and API links and never follows upstream URLs.

- Pull request numbers resolve in that repository. The reader rechecks the
  base and head before attaching up to 50 reviews and 50 review comments.
  [Comment replies](https://docs.github.com/en/rest/pulls/comments) are grouped
  by root comment ID. Missing roots make the sample incomplete. Resolution
  stays unknown. Review revisions may precede the current head. No reviewer
  identities, bodies, paths or diff fragments are returned.
- The first 50 workflows and 50 checks must match the selected commit. The
  reader samples up to ten [jobs per run attempt](https://docs.github.com/en/rest/actions/workflow-jobs)
  for the first three workflows. IDs link workflows, suites, apps, jobs and
  checks where available. A job's check link requires an observed check with
  the same suite. Conflicting or duplicate job associations invalidate the
  affected job pages. The reader reports runner assignment and elapsed
  seconds between valid start and completion times. Billing, runner identity,
  trusted-check qualification and job logs are outside this projection.
- Deployments are limited to eight with an independent status read for each.
  Missing status is unknown. When two of the nine request slots remain, the
  reader compares up to eight [releases](https://docs.github.com/en/rest/releases/releases)
  with up to 50 [repository tags](https://docs.github.com/en/rest/repos/repos#list-repository-tags).
  It reports only published release IDs whose tags currently point to the
  selected commit. A branch name cannot prove that association. No artifact
  integrity, deployment, rollback readiness or UAT verdict follows from it.
  Links use HTTPS and a per-reader hostname allowlist and omit credential-bearing
  URL components.

Linear rechecks native workspace and viewer identity on each query. Project
grants use UUIDs and include enrollment state, repository linkage and owner-owned
holds. The reader queries native Linear on demand. A grant can permit viewing
an unenrolled project. Results include only projects visible to the authenticated
reader. The issue reader fails closed on changed authority, a different issue
or a different project. Relations in both directions preserve native dependency
direction. A blocker outside the read grant is identified as restricted and
unresolved, without exposing its details. Ownership and holds are observations
from the current authorized sources.

## Sentry coverage and qualification

Reconcile every project in the Operations portfolio with the existing Sentry
organization and its assigned component IDs. Use the existing component projects,
including ANQR's three bindings. Keep an explicit unavailable or unverified
state for unmapped, denied and stale coverage. A Linear component link can help
locate a grant. The owner verifies the immutable Sentry identity and current
scope before querying or sending an event.

In a deployment that advertises `get_sentry`, choose the authorized Linear
`project` UUID, optionally one bound `component`, and the smallest relevant
`view` and `period`. Views cover issues, events, releases, regressions and
alert rules. Apply the advertised release, environment and correlation
filters only where supported. Follow each returned `next_cursor` using the
same query parameters. A successful empty result is scoped to the query and
retention window. An unavailable result or stale read cannot establish a
clean period.

The candidate's health read observes visible component IDs, bounded alert
rule metadata and reported 24-hour error outcomes. Ingestion time uses the newest provider receipt for each component represented in the latest 50 errors over 30 days. An absent receipt stays unknown. Shared alert rules omit their cross-project activity timestamps. Missing counters, quota consumption and actual alert delivery
remain unverified until separately observed. Confirm ingestion by retrieving
the exact redacted test event for each eligible component. Verify configured
alert rules and actual delivery at the approved destination separately.
Use existing free-tier quota, measure accepted and dropped events, and keep
any provider credentials and confidential payloads outside Operations results.
Use the authoritative UIF journal separately to reconcile failures during
sampling, throttling or a Sentry outage.

## Acceptance evidence

The acceptance callback must obtain current repository, branch, full revision,
SHA-256 artifact digest and deployment identity from the existing authoritative
source. Every receipt supplies those same fields and a criterion, receipt ID,
verdict and observed time. An optional expiry limits validity. The reader checks
the target again after reading receipts. Superseded targets, expired receipts,
conflicting latest verdicts, missing criteria and failed verdicts prevent
acceptance. Return an unavailable target when authoritative identity is missing.
Only owner-reviewed receipts belong in this callback.

### Morgan acceptance by operating mode

For an independently authorized fenced start, the
`morgan-29-request-status` criterion belongs to that invocation. Follow
the [fenced qualification](remote.md#fenced-qualification) procedure.

Use the ordinary-mode split only under the acceptance owner's recorded
decision for the applicable deployment. Review both criteria independently.

- `morgan-29-inert-correspondence` covers the original 29 paired calls.
  Reconcile the attested caller, ordered calls, retained rows, permit
  withdrawal or expiry and zero owner effects. Compare the relevant host
  behavior, connector and dependencies against the current release. Record
  any limits on the original transport evidence.
- `morgan-ordinary-read-only` covers current signed read calls and independent
  checks of the effective ordinary configuration, connector, caller and
  grants. Verify the absence of unintended request, draft, qualification,
  execution or monitored-window authority. Record the scope of any denial
  checks actually performed.

In legacy mode keep ordinary receipts deployment-specific. Reassess the affected claim
when identity, authorization, connector, grant, revocation, expiry, mode,
deployment or relevant behavior changes. The reader can verify the live
target and recorded validity. It does not continuously attest permission
drift. Apply the fenced criterion again on a fenced start. Keep go-live
separate and require a decision from the formal approval owner for the exact
scope and target.

### Legacy restart and evidence reuse

Keep the live destination witness and the original receipts unchanged. A new
invocation always needs a current witness. By default every verdict is specific
to its deployment. The acceptance owner may supply an optional `acceptance.reuse`
object in the private `sources.json` grant. Keep one current decision per
applicable criterion. No receipt copy or new decision per routine restart is
needed within its validity. An absent decision gives no cross-instance credit.

| Criterion key | Permitted scope | What the owner must establish |
| --- | --- | --- |
| `D27` | `offline-qualification` | The whole reviewed claim is offline and its inputs and requirements still apply. |
| `morgan-canceled-issue-readback` | `original-cancellation` | The claim covers the preserved original operation and outcome only. |

Keep mixed claims, current journal continuity, Morgan's fenced request/status
checks, go-live and all other criteria instance-bound. Never use historical
readback to assert current listener permissions, delivery or recovery.

Each decision contains exactly these fields.

- `scope` from the table, `owner` and `reference` as bounded receipt identifiers
  pointing to the accountable reviewer and durable decision, and a private
  nonblank `reason` (up to 1024 characters) explaining why the changed
  invocation cannot affect the claim. The owner must check that rationale.
- `receipt_sha256` is the lowercase SHA-256 of the complete original JSON row
  encoded with Python `json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()`.
- `reviewed_at` and `expires_at` are timezone-aware ISO timestamps. Review
  cannot precede observation or be in the future. Neither the review nor
  the original evidence may have expired. Withdraw the decision on relevant
  policy, input, scope or custody changes, even before expiry.

Repository, branch, revision and artifact must still match. With a decision,
the latest same-release observation controls across invocations. A failure,
conflict, stale result or unreviewed later observation cannot revive an older
pass. Reused items show the original receipt and observation plus `reuse`
metadata identifying the original deployment, scope, owner, reference and
review interval. Private rationale stays local. This projection changes no
permission or underlying receipt. Reassess only affected claims.
A restart or OAuth refresh does not erase historical qualification. Record
observation gaps separately. Use normal operational outcomes for pickup,
delivery and recovery, without repeating unrelated qualification.

### Claim continuity for ordinary operation

On an ordinary listener, the owner can select `acceptance.continuity` in
`sources.json` instead of legacy `reuse`. Leave the original receipt array
and required list intact. The decision for each supported criterion pins
the latest applicable original observation in the same repository and
branch and a reviewed set of relevant inputs. An unchanged claim survives
a new artifact or invocation. The current five-field target still has to
match the running process and the fresh independent witness on both reads.
Formal go-live and fenced checks always require their own exact target.

1. From the reviewed candidate checkout use
   `PYTHONPATH=src python3 -B tools/operations/review_claim.py RECEIPT_ID`
   under the owner account with the service interpreter. For original
   cancellation append `--original ISSUE_UUID OPERATION_UUID EVENT_SEQUENCE`.
   Keep output private. This reads the installed pair and original receipt
   with candidate behavior. It prints proposed hashes, never an approval.
   If dependencies change, inspect them on the installed successor before
   approving that claim. Never generate a replacement pin on a mismatch
   without investigating the change.
2. Verify custody, eligibility, original evidence and changes in scope.
   Each criterion's entry has a `decision` with exactly `receipt_sha256`,
   `fingerprint`, `owner`, `reference`, `reviewed_at` and `expires_at`.
   Add the latter four after independent review using the owner identifiers
   and time rules above. The cancellation entry also keeps the printed
   `subject`. The fingerprints use the same canonical encoding as receipts.
   They cover selected Python syntax and interpreter version. Review the
   selectors when moving code or changing dependencies. Syntax comparison
   cannot establish the behavior of arbitrary new dependencies.
3. Install the reviewed mapping as one private atomic grant update through
   the owner route. Retain it unchanged during ordinary pair selection.
   Withdraw a criterion by deleting its entry. Keep the mapping present,
   even when empty. Removing the entire key selects the legacy reader.
   Restore the prior grant only as part of a compatible owner rollback.
   Never restore a stale witness, status read or journal snapshot.
4. Check the normal authenticated status and acceptance reads. A release
   or restart alone requires no new decision. Local items identify the
   original proof and owner review or a bounded cause. Recheck only the
   affected claim. Missing inputs fail closed and can recover on a later
   read. Later failures, conflicts and expirations take precedence.

D27 is offline evidence tied to history, intake, restore and dependency
behavior. Original cancellation checks the generation, event, terminal
operation, zero attempts, builds and effects in one journal snapshot.
Inert correspondence compares the request and validation paths, connector
and dependencies without replay. Ordinary access requires a successful
current status observation on this listener through the pinned remote
connector, plus matching local, remote and source grants. A local status
read cannot supply this observation. Listener loss, a failed status read,
a changed principal, a window or additional control grants prevent credit.
The observation attests a read on this invocation, not continuous upstream
OAuth validity. The identity provider still authorizes every remote call.
An upstream denial before the host port is visible to the independent
observer and requires withdrawal of the affected owner decision.

A missing required criterion is reported as missing, while the absence of a current target is reported as unavailable. Both results leave accepted false.

Network adapters remain optional. The local tests inject native response
fixtures and build a disposable Git repository. Live repository, credential,
deployment and UAT qualification belongs to the integration owner.
