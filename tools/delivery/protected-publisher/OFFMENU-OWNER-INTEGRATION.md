# OffMenu incumbent source integration

This is source-only composition, not a live owner enrollment. Current approved
ordinary source pilots are UIF-1614 and UIF-1611 on maldous/offmenu develop.
Their immutable issue UUID and existing file scopes are separate. The actual
native original must be verified by the protected stage reader; the stage's
success is not independent validation or full issue acceptance.

The authenticated incumbent owner calls `advanceVerifiedOffmenu` with:

- the already verified original native stage (issue ID, identifier, route,
  repository, branch/run, base/head/tree, paths and handoff hash);
- the existing immutable issue-bound v4 Controller binding, established by that
  owner for the exact original PR, including the original validation operation,
  selected source paths, incumbent policy and validation provenance;
- the incumbent Controller, existing authenticated GitHub/Linear adapters,
  actual owner-observed fresh facts and the actual `advanceIntegration` function
  from the exact reviewed OffMenu source.

It does not create a claim, change policy, choose another actor, manufacture a
receipt, publish a new PR, deploy or execute a validator. The existing owner
must use the existing claim root and independently establish the fresh claim,
adopted policy, validated source and complete exact-head review. The
controller already qualifies Windmill or independently reviewed Foo-independent
validation and checks the actual exact-head/base/tree and immutable evidence.
Unknown merge effects remain reconciliation-only. The existing full-issue
acceptance requirement controls Linear settlement: absent acceptance may
produce a verified source merge but cannot produce Done. No new review gate
or owner identity has been introduced.

The existing trusted publisher must import this composition from its reviewed
source and supply those existing owner adapters, never from a candidate or a
worker report. Before wiring the production owner invocation, verify the exact
incumbent source revision and runtime imports, actual current source validation
receipt route, independent review evidence and original claim ownership. The
old retained owner runtime on Foo may need exact pinned dependency recovery;
do not substitute the broader historical orchestration service or share
credentials. An absent qualified owner receipt is a genuine hold, not a reason
to bypass the incumbent Controller.

## Disposable qualification

Use an isolated checkout of exact OffMenu develop source, its pinned runtime
dependencies and a disposable /tmp environment. Run:

`node tests/delivery/fixtures/offmenu-owner-integration.mjs /tmp/.../venv/bin/python /tmp/.../offmenu`

It invokes the actual pinned Python Controller with real private SQLite
checkpoints, the actual OffMenu JS gateway, local Git merge/parent/tree
verification and synthetic tracker readback. It supplies clearly synthetic
Windmill and independent-cloud validation/review evidence. The positive
source-only fixture is not a real validation operation, publisher credential
grant, protected remote PR, live owner adoption or production acceptance.

## Existing owner runtime and typed RPC

`offmenu_owner.run_owner(runtime, stage, material_ref, api=..., linear_read=...,
complete_issue=..., receiver=...)` is the owner invocation entry. The trusted
protected parent supplies the existing authenticated GitHub API, exact current
Linear identity/scope readback, original completion receiver and egress lock.
It requires an already verified original stage and already owner-created PR,
with independent validation/review material retained under the incumbent claim
root by the owner and separately SHA-pinned. The owner evidence must have been
obtained by an actual qualified source check, not reconstructed from a model
report or previous issue receipt. The Python parent observes exact current
GitHub repo/PR, base/head/tree, files, merges and ancestry. It releases the
incumbent Controller's typed effects only within the existing protected owner
lock. Node and Controller receive no authenticated transport credentials.

The fixed trusted runtime descriptor pins the canonical source checkout,
source revision, relevant source file hashes, regular Python and Node binary
hashes and existing owner claim root. The actual Controller performs its
existing locking and durable intent/reconciliation in deterministic binding
directories. A failed or uncertain effect is never retried by the transport.
The parent may pass a current owner material file only after initial exact
PR establishment, verified independent source validation and native semantic
review. Existing `project_checks` OffMenu `test` is the declared npm test
target including both pilot tests. The corresponding actual inner receipt
and cleanup/validation provenance, not a wrapper success, are required.

The existing owner source procedure must still establish the exact PR branch
via the normal protected source-owner publication step, acquire genuine
validation/review and complete-issue acceptance, and install the supported
runtime. This entry is not a new admission mechanism, scheduler or bypass.

A second disposable end-to-end fixture exercises the actual Python owner RPC
entry, incumbent Controller and Gateway with local Git and synthetic API
readbacks:

`python tests/delivery/fixtures/offmenu-owner-rpc.py /tmp/.../offmenu /tmp/.../venv/bin/python /usr/bin/node`

## Existing independent Windmill validation transport

`offmenu_validation.py` binds the exact original owner PR stage to the existing
deployed Foo Workspace `u/admin/project_checks` operation. Inputs are fixed
`project:offmenu`, `target:test`, actual source branch, full exact head and
`install_locked:true`. The deployed catalog currently specifies locked
`npm ci --ignore-scripts --no-audit --no-fund` plus `npm test`; the repository's
test script covers both exact web test files. Existing current Node/npm
versions v24.22.3/11.19.1 are verified in the actual receipt.

The authenticated owner transport implements
`run_script(path, args) -> actual wrapper job ID` using its existing Foo
Workspace permission. The adapter retains a deterministic original operation
before submitting it once. Later calls request `status` on exactly that
operation regardless of uncertainty. Existing authenticated `get_run`
observes the returned wrapper and its actual host child. Give the complete
observed job objects (not copied model text or wrapper success) to
`terminal_readback`. The outer wrapper names the existing
`u/admin/foo_root_jobs` host operation; the child must be the actual terminal
status readback, with a complete successful inner receipt, pinned exact
branch/head/tree and exact command/exit/log hash evidence.

Prior authentic source-check receipts explicitly did **not** establish
post-run clean source or child cleanup; these are existing owner acceptance
facts, not new gates. The existing Foo user can read the exact retained
isolated source, current commit/tree/clean status, committed package lock and
actual installed lock, and original systemd unit terminal properties.
The actual current helper/admission must establish the same original child
unit identities before the cleanup readback; arbitrary absent units are not
evidence. `local_source_readback` consumes that owner-observed original unit
identity and returns exact cleanup and dependency/source identities.
`validation_receipt` creates only a typed v4 evidence projection; the
independent semantic reviewer must bind the receipt SHA. Full issue acceptance
is also separate. No release, signing, native build or product deployment.

Historical authentic examples (never reused as new validation): OffMenu
project-checks run 01a20ad2-0ccc-0046-dd9e-5acf3eeddffa, status wrapper
01a20ad3-6f9a-ed9e-0857-38d472e72823 and terminal child
01a20ad3-6ff3-c3ee-e80b-266e8218149e passed exact npm source tests; prior
incumbent PR352 cleanup independently observed root and child unit retirement.
Current native publisher auth is not proof of Windmill dispatch authority.
The owner must bind an existing authorized unattended Windmill transport,
or the independently reviewed cloud validation alternative already allowed
by v4. Do not copy a historical admin credential or reactivate an unrelated
legacy workflow. Source qualification alone is not activation.

Synthetic qualification:
`python -m unittest discover -s tools/delivery/protected-publisher -p test_offmenu_validation.py`.

## Proposed narrow stock Windmill caller (not deployed)

Current Foo Workspace OAuth can run the deployed project_checks script as its
existing owner, and actual historical calls show it launches its approved root
child through job-scoped SDK authentication. The existing native publisher
has verified GitHub/Linear authority but no verified unattended Windmill
identity. There is no existing validation trigger/schedule in Foo; the only
OffMenu schedule is disabled and health-only. Do not copy the historical
admin token or resume the old OffMenu dispatcher/runner.

Source proposal `tools/delivery/windmill/offmenu_native_validation.py` is a
small fixed Windmill script, invoked by the existing native publisher
on demand, not a second scheduler. It accepts historical exact source originals or a generic ordinary source
original with the exact protected owner projection, original native run/branch/base/head/tree
and paths, deterministic public branch and operation ID. It invokes the
existing deployed project_checks script using the documented
`wmill.run_script_by_path_async` inside the owner Windmill job, with no
credentials in inputs. It sets the actual source check args itself:
project offmenu, target test, exact source branch/head, locked npm install.
Status is always on the same original operation. Parent retains run intent
before the stock async webhook; its RUN job UUID is deterministic from the
original operation key and the wrapper independently rejects a different
RUN UUID. No retry setting; no alternate command, project, target or
path supplied by caller. Existing root child immutable job semantics remain.

This script and its credential/config require the explicit narrow owner
approval. A stock workspace-bound Foo service/webhook token can then be issued
from the exact owner identity with only
`jobs:run:scripts:u/admin/offmenu_native_validation` and
`jobs:read:u/admin/offmenu_native_validation`. Windmill ≥1.825 supports
path-restricted descendant job reads; installed version is 1.850.0.
No jobs write, cancellation, root job run, resource/variable access, script
writes, or workspace admin grant to the native publisher. The existing
generic project_checks script covers multiple projects/targets, so a token
restricted directly to its path would still be broader than this owner scope.

The token must be minted using the supported Windmill owner Tokens settings
or official token issuance API with workspace=foo and exactly those two
scopes; store once in the existing protected local owner service's secret
facility as an owner-only credential, never in source, worker settings,
stdout, model environment, or copied from a historical admin token.
The authenticated native publisher uses the generated asynchronous endpoint
`POST /api/w/foo/jobs/run/p/u/admin/offmenu_native_validation?job_id=<original UUID>`
and read-only job API for the exact descendants. Verify the current
permissioned-as owner for the wrapper and child before activation; its
implicit job token may be scoped to `jobs:run:scripts:u/admin/project_checks`
and `jobs:read:u/admin/project_checks`. The existing deployed project_checks
child keeps its currently authorized internal root operation. Never grant
the native caller access to that root child. Runtime token values must not
be reported or exported.

The publisher reads the fixed wrapper's actual child UUID, then project_checks
status wrapper and its exact terminal original child. No scheduler-side retry
of RUN, no second scheduler. Stock schedules have fixed arguments; dynamic
original events need a flow/trigger not currently present. Do not create a
new recurring workflow merely to simulate this owner event.

Current semantic reviewer acceptance remains separate: the existing native
review receipt binds source, not a later validator receipt. On OffMenu only,
the post-validation owner review must receive a read-only source-bound
summary of the exact v4 validation receipt, and emit a native reviewer
receipt bound to that validation digest. A prevalidation review cannot be
relabelled as accept. All model-driven review remains in the same provider
pool and 64-slot scheduler.

Official references: Windmill user token scopes/descendant reads
(https://www.windmill.dev/docs/core_concepts/user_tokens), Python job-scoped
SDK (https://www.windmill.dev/docs/advanced/clients/python_client), stock
webhooks (https://www.windmill.dev/docs/core_concepts/webhooks), and schedule
argument boundaries (https://www.windmill.dev/docs/core_concepts/scheduling).

### Post-validation independent review

The owner builds the bounded public review input with
`offmenu_review_receipt.review_input(stage, validation)` after actual
Windmill terminal qualification. It contains exact original source identity,
successful check commands and log hashes, source output digests, environment,
dependencies, cleanup evidence digests and the incumbent full typed validation
receipt fingerprint. It includes neither raw logs nor local paths. Preserve the
full private validation receipt outside the reviewer workspace. Pass the
sanitized input and both exact SHA-256s to the existing native reviewer role
through the protected owner seam, not the coding agent. The fresh native
`review:<route reviewer profile>` stage uses the same shared pool and scheduler.
Before invocation retain `reviewed_validation_sha`,
`reviewed_validation_input_sha` and the host-known requested model alias in the
native stage claim. On completion retain `reviewedValidationSHA`,
`reviewedValidationInputSHA` and `reviewedVerdictSHA` (SHA-256 of exact
structured verdict file bytes, not re-serialized Unicode or a model-provided
digest). The owner verifies that original author/branch/source, exact route,
fresh reviewer run/session, approved verdict, and both validation digests
agree. Missing bindings or later failed review do not qualify the incumbent
Controller. Unknown model resolution remains explicitly unknown. The current
deployed native reviewer does not yet provide these added fields.

The two pilot UUIDs in this source candidate are not a permanent project
policy. The same protected route enrollment that binds the exact ordinary
issue UUID and file paths should generate the owner adapter and the Windmill
script scope together, never accept paths supplied solely by the agent or
Windmill caller. Existing source policy is public OffMenu develop only, issue
bound, independently validated and reviewed, and single integration writer.
Do not treat every Ready record as an ordinary source edit: on current
a671ae2f the incumbent Windmill `npm test` runs only
`node --test tests/web/*.test.mjs`, so a Python or edge-only check needs its
actual corresponding incumbent qualified test route. Existing dependencies,
explicit same-file sequencing and owner-held data/live/device/release work
remain separate. No release claim follows from source-only validation.

### Exact installed Windmill version API evidence

Windmill 1.850.0 version-tagged OpenAPI:
https://github.com/windmill-labs/windmill/blob/v1.850.0/backend/windmill-api/openapi.yaml
defines POST /w/{workspace}/jobs/run/p/{path}, NewJobId (job_id UUID query,
duplicate retained queue/completed ID returns bad request), 201 text/plain
UUID response, and GET /w/{workspace}/jobs_u/get/{id} with no_logs and no_code.
The CompletedJob payload uses id, script_path, parent_job, permissioned_as,
success, canceled, is_skipped, args, result, and the Job discriminator
CompletedJob/QueuedJob. NewToken uses workspace_id, scopes, expiration and
read_only; a run-capable scoped token is not a read_only HTTP token.
The exact tagged Python SDK
https://github.com/windmill-labs/windmill/blob/v1.850.0/python-client/wmill/wmill/client.py
automatically supplies WM_JOB_ID as parent_job on run_script_by_path_async.
Its default has no retry. The stock async SDK has no job_id argument, so the
protected native owner uses the documented direct REST call for caller-assigned
wrapper IDs. The wrapper uses the ordinary stock SDK to launch its exact child.
Official scope docs (https://www.windmill.dev/docs/core_concepts/user_tokens)
document descendant reads since 1.825.0 and refusal of unrelated jobs.

The owner-only transport in offmenu_windmill_transport.py keeps the token
in the protected process, fixes HTTPS origin and path, disables redirect and
proxy, performs one bounded request without retry, validates exact UUID and
owner/parent chain, and refuses truncated/failed/deleted/skipped/retried
results. For an original reserved launch, read its exact wrapper ID first.
If it is inaccessible (including 404), hold that original; absence is not
proof of non-dispatch. There is no re-run. Only after verified successful
parent and child may the owner request read-only status reconciliation.
This is tested using synthetic exact-version REST responses, not live
Windmill authentication. The existing owner scheduler/protected egress must
supply credentials and preserve status job IDs; a real scoped credential and
the exact descendant permission integration still require owner qualification.

### Protected continuation seam

`offmenu_owner_flow.validation_step` is one call within the existing
publisher receiver's original custody, not a scheduler. It reserves the
deterministic RUN UUID and each read-only STATUS UUID in the same private
owner receipt root before submitting. Subsequent calls read the reserved exact
job and descendant lineage; an unknown submission is never reissued. Only a
confirmed running host receipt permits the next fresh status observation.
Terminal success requires the existing actual host checks, source and child
cleanup evidence, and writes the exact immutable v4 validation receipt.
The actual owner transport receives the approved deployed wrapper,
project_checks and foo_root_jobs script hashes from the protected operator
descriptor; each observed job must match its original approved version.
The owner uses `review_stage_input` for the existing native reviewer stage
described above. The owner must retain its actual independent policy/adoption
and original PR metadata. `settle_reviewed_original` refuses to replace a
preexisting purported validation/review, projects the actual fresh reviewer
receipt, reobserves the original PR, and calls the existing incumbent v4
Controller through the typed owner transport. It cannot manufacture full
issue acceptance. Unknown publication custody remains governed by the
existing Controller. The offline seam fixture proves the original run/status
sequence, lost acknowledgement behavior and absence of fabricated full issue
acceptance; it does not constitute a production validator/reviewer result.

### Original PR-only staging and independent cloud evidence

The existing protected publication receiver can prepare the exact OffMenu
source PR without becoming a merge owner. The owner-specific staging branch
requires the OffMenu repository and selector, exact original receipt identity,
current ownership, full tree, no rebase and no pending merge intent. It
returns only a canonical **open, unmerged** PR with its base, head, tree and
changed paths. Existing human-ready PR lanes retain their check waiting;
OffMenu staging neither runs Actions nor claims source qualification. Its
accepted policy prohibits Actions-triggering publication and the ordinary
owner must retain that scope.

For an independently reviewed Foo-independent candidate, the existing v4
Controller still requires original independently executed validation, accepted
policy/adoption, full exact source scope and independent review bound to the
receipt. An executor can perform source checks against the frozen candidate
before its PR is established; that evidence is not itself prepublication
admission and cannot be consumed by legacy v2. Only after the protected owner
has established and re-read the canonical existing PR with the identical
original base/head/tree and paths may v4 consume the independently qualified
evidence. The actual Controller/Gateway alone owns any later merge; normal
GitHub protection and canonical merge/Linear acceptance stay unchanged.

The source-only test `test_offmenu_pr_only.py` uses actual disposable Git
objects and the existing custody receiver with synthetic GitHub/Linear APIs.
It verifies exact original receipts, no merge effect, no rebase, no
check/merge process during staging, and refusals for wrong custody, owner,
repository, changed base or changed canonical paths. It neither qualifies
real source scope/validation nor activates the dormant generic owner route.

### UIF-1656: Generic existing owner authority qualification (not enrolled)

The ordinary public OffMenu native tracker adapter already uses owner-authored
current source scope and the tracked public develop inventory. The existing
native validation-review proof (`offmenuIdentity` and `OffMenuValidationRoute`)
also supports ordinary authority, not a list of issue IDs. The protected Python and JS owner adapters and proposed Windmill wrapper
retain historical issue cohort maps for legacy originals. Ordinary new work
now uses the same immutable native authority via the protected owner projection.

`offmenu_source_authority.project_original` is a source-only proof of that
bounded contract. Its inputs are **not** a new external API or new authority:
the existing protected publisher must load the owner-only retained route
record, independently verified native original stage, and current authoritative
owner readback rather than issue prose, model output or caller-supplied JSON.
The existing native owner coverage semantics permit a fresh path superset with
unchanged description/owner identity, but the original exact paths still bound
all effects. The projection records the exact original authority digest,
original source identities, public branch, handoff and changed-path subset;
it cannot be used by itself as an approval or a remote execution credential.

Retain the original native `offmenuIdentity` operation hash exactly (the nine
existing source identity fields and `target=test`). Keep the protected
source-authority projection separately in the immutable owner reservation and
bind it to that existing operation. The dedicated authenticated Windmill wrapper
must receive the exact original projection from the protected caller, not a
caller-chosen command, path, target, provider, project, repository, alternative
executor or credential. The remote execution remains fixed to the existing
`u/admin/project_checks` child and its fixed OffMenu npm locked install/test
arguments, preserving exact original RUN UUID and bounded STATUS reconciliation.
The wrapper receives no general project credential, and has no cancellation,
release, root-script, mutation or alternate-target method. The existing v4
controller and independent post-validation reviewer still require the exact
published PR/base/head/tree, policy/adoption, cleanup, validation and full
issue acceptance. Preserve the current bounded public reviewer projection; the
private owner-authority metadata is not sent to a model.

Source-only acceptance: ordinary non-pilot exact owner stage can be projected;
foreign route/owner/repository, changed description, missing fresh proof,
changed source, expanded path, evidence/read-only, configuration/deployment,
private, arbitrary operation, and unknown original outcome all refuse. The
current protected PR-only preparation seam is tested independently; it does not
install or activate the owner route. The exact projection is now consumed by the protected Python/JS owner
adapters and the standalone fixed Windmill wrapper. The existing native
operation identity and bounded reviewer projection are unchanged. The
`offmenu_owner_flow.begin_ordinary_validation` entrypoint is for the existing
protected publisher: independently read the native original and fresh owner
authority, prepare/re-read the canonical open PR, retain the original scope and
advance one exact validation continuation under that original. It never merges,
settles or fabricates approval. Once actual validation succeeds, existing
native review and `settle_reviewed_original` consume the current exact original.
Full ordinary delivery still requires connecting this entrypoint to the current
protected publisher, an independently verified existing owner identity, exact
restricted native caller authorization and installed wrapper/child code.
There is no claim that those credentials or deployed wrapper exist. No new
scheduler, control gate, owner scope, credential, or product effect is created.

The protected transport now provides `Transport.from_owner_file`, loading only
new dedicated `~/.config/uif/offmenu-validator-delivery` from the existing
0700 owner directory and exact 0400 one-link regular file, with no symlink
following, broad credential discovery, environment export or output. This
source-only loader does not create a credential. The existing authenticated
owner must issue the one approved token scoped to the wrapper path in Foo,
with administrative rights off, and verify its own workspace/scope metadata.
Use native issuer route introspection to verify exact RUN/READ allowed and
all unrelated run, cancel, write, settings, credential and workspace routes
denied without calling them. Descendant-only read is verified from actual
original wrapper/child UUIDs and deployed script hashes. Owner-only setup
records exact script hashes and custody; absence of the new file never
selects another credential. Do not put raw token in chat, source, logs,
worker environment or an operator's ordinary shell history.
