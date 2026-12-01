# Morgan claim recovery across task replacement

The existing OffMenu intake supplies the admitted typed claim and granted
attempt. The Morgan composition accepts those inputs and the caller's
`reserve_original(request_id, bytes)` binding. The binding must publish the exact
original durably before the sole first-writer return. An identical retained
record returns false. Divergent bytes under the same key are refused.
Replacement must recover the exact admitted original under the same enrolled
Morgan session. A historical receipt does not confer a current lease.

## Existing surfaces

The shared authority's `/v1/claim` stores the lease and original receipt with
the claim transaction. `/v1/claim/observe` compares the full wire fingerprint,
including attempt, of an already committed claim. `/v1/transition/original`
retrieves a retained transition result by installation, authenticated session
and original ID. These surfaces provide post-submit reconciliation. In
particular, a missing receipt cannot establish that a previous task had not
already attempted submission.

The authority's other original surfaces concern effects or source state under
an existing fence. The native assessment path retains its original locally
before claim and compares a control-enrolled digest at the authority. That
marked path is restricted to the native peer. No generic pre-claim Morgan
reservation/read surface or independently retained Morgan journal binding was
verified. The published Cloud environment and its credential bindings establish
the route and identity. A replacement task has a separate workspace from the
original.

## Authority-backed launcher

The existing control grant can include
`morgan_dispatch: {dispatch_id, session_id}` next to its normal grant fields.
Use an immutable, lowercase SHA-256 dispatch ID from the existing admission
owner. Preserve that ID in the hosted scheduler's admitted dispatch payload.
Do not regenerate it from the current issue title, current epoch, or current
branch. The authority derives the exact claim input from the same grant's scope,
source, reconstruction and first author attempt, and snapshots the current
epoch in the grant transaction. Conflicting reuse is refused and rolls back
the grant. Grants without this optional metadata are unchanged.

The intended Morgan session can read that original using
`POST /v1/morgan/dispatch/read` with just the stable dispatch ID. The existing
installation and authenticated session namespace it; the native and control
roles cannot use this read. The record is not permission to effect work. The
claim and exact observation still go through the unchanged shared authority.
No separate reservation request, credential, hostname, or native path is used.

Install the normal UIF wheel. Use the typed `launch_managed_claim(dispatch_id)`
from the launcher, or `uif-morgan-launcher DISPATCH_ID` for a redacted result.
Only the dispatch owner may pass `first=True` (CLI `--first-submission`) to
the single original launch, never to a retry, duplicate delivery, or replacement.
A replacement is observe-only by default, including when there is no receipt.
The scheduler must retain which start was authorized; an empty workspace,
missing claim receipt, or missing local event cannot confer original-start
custody. If an original launch is uncertain before a claim commits, preserve
the ID and reconcile without manufacturing a new attempt. After recovering a
receipt, verify the live fence through the existing owner path before effects.

Where the enrolled Control owner exposes its authenticated platform delegation
and complete history reader as mounted callbacks, bind them with
`control_hosted_start_ports(source_thread_id=..., submit_delegation=...,
read_thread=...)`. Pass the resulting `submit` and `observe` methods to
`reconcile_hosted_start`. The submit callback receives only the fixed target
task ID and exact admitted prompt; its return value is never evidence. The
adapter independently reads the exact Control-originated delegation from the
target's complete history and uses that platform turn ID as the run identity.
It does not provide a Control identity, platform endpoint, schedule, journal
directory, or authority grant. If those callbacks are not already mounted by
the protected owner, retain the original as unavailable rather than replacing
it with a local scheduler, an arbitrary Codex login, or a different thread.

On rollback, pause new journal-backed Morgan starts, retain the authority
database and dispatch IDs, and reconcile in-flight originals on the existing
claim read and observe paths. Do not drop dispatch records or replay an
ambiguous launch. A candidate does not install or verify the hosted scheduler
binding. Actual acceptance requires its stable admitted payload, original
launch receipt, a replacement Codex task and exact outcome readback.

## Offline acceptance

Run from the repository root:

```sh
PYTHONPATH=src:tests/delivery python3 -B -m unittest -v test_morgan_replacement
```

The fixture uses the existing exclusive durable publication primitive in a
separate journal directory and an independent synthetic authority store. The
first launcher persists the exact admitted intent and loses its claim reply.
Its workspace is removed before a new interpreter starts with only the
original ID and the two fixture bindings. It reconstructs the request from
the journal and observes the exact original without resubmitting. The
receipt must bind the enrolled owner, epoch and generation. This exercises
the composition across process and workspace loss. Production storage
survivability, intake activation and live claim transport remain unverified.


The authority integration test additionally uses actual authority code,
SQLite, and independent Python processes with discarded workspaces. Run:

```sh
cd services/shared-authority
node --test --test-name-pattern='Morgan launch reloads' test/authority.test.mjs
```
