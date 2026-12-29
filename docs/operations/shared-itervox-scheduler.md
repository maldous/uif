# Shared native Itervox scheduler candidate

23 December 2026. This is a reviewed source candidate and operator integration
recipe, **not an installed or activated multi-project service**. The existing
UIF service, protected publisher, account restrictions, receipt custody, branch
protections and existing owner holds remain in force. The operator's approved
end state is one native scheduler and one fungible **64 concurrent issue**
ceiling, not 64 per repository and not a fixed division across projects.

## Reproduce the native product candidate

The source contract in
[tools/delivery/native-itervox-v6.json](../../tools/delivery/native-itervox-v6.json)
pins upstream Itervox v0.3.3 commit
`507e19a30a17fbc6c0ec0dd24918bae424cda6ac`, native reviewed commit
`6ec8d35e0478d2bfac532d9cdaea0cbb8b69b39b`, tree
`535545ab4ff46032fec70566931f89fc39857bb0` and exact cumulative patch
SHA-256 `c402e031210929e478cd7a42ccf4ff1d602438b94c948066811889106ac8dde7`.
The patch is a separate reviewed internal release artifact, not an assertion
that upstream has accepted or released these changes. No new dispatcher,
polling loop, provider chooser or external callback service exists.

Use an isolated checkout of the approved upstream source already available
to the operator. The following are **build and inspection** steps, not service
activation. The file name refers to the separately packaged exact patch.

```sh
git switch --detach 507e19a30a17fbc6c0ec0dd24918bae424cda6ac
test "$(git rev-parse HEAD^{tree})" = 8f67ffe1817111e78bdfc6d99b03719653db0251
printf '%s  %s\n' c402e031210929e478cd7a42ccf4ff1d602438b94c948066811889106ac8dde7 "$PATCH" | sha256sum -c -
git apply --index --check "$PATCH"
git apply --index "$PATCH"
test "$(git write-tree)" = 535545ab4ff46032fec70566931f89fc39857bb0
make build
./itervox --version
sha256sum ./itervox
```

Use the upstream pinned Go 1.26.11 module, lockfile-based pnpm installation and
native `make build` (web build and Go build). Record the binary digest and
actual version/build metadata; a patch-applied tree does not by itself report
the private reviewed commit ID. Use cached dependencies/offline where available.
For the reviewed Linux amd64 build, use the same upstream GoReleaser
version fields but a local candidate label, not an upstream release label:

```sh
CGO_ENABLED=0 go build -trimpath -buildvcs=false \
  -ldflags '-s -w -X main.version=0.3.3-uif-native-v6 -X main.commit=6ec8d35e0478d2bfac532d9cdaea0cbb8b69b39b -X main.date=2026-12-23T11:05:41+11:00' \
  -o itervox-linux-amd64 ./cmd/itervox
./itervox-linux-amd64 --version
sha256sum itervox-linux-amd64
```

The observed isolated Linux amd64 build used Go 1.26.11, Node 24.24.0 and
pnpm 10.9.0. The frozen lockfile install, actual embedded dashboard build
and Go build of all packages succeeded. Its version readback was
`0.3.3-uif-native-v6` with exact reviewed commit, and binary SHA-256
`f8b8049efe020d7a26051d40c59ed486bb035bdd3dee54baf8b2ba1aaa4b1ab4`.
This is build evidence, not a production installation or live provider result. The subsequent native Codex argument-order correction at local commit `586067fcfba089948bcd23aeef14115fc1f6f116` is a separate candidate, not included in this exact v6 patch or binary; combined review and actual native CLI identity remain separate acceptance work.

The isolated native qualification command is:

```sh
go test -tags dev -p 2 ./internal/workspace ./internal/orchestrator \
  ./internal/agent ./internal/server ./internal/guardrails ./cmd/itervox \
  -run TestProjectRoute -count=1
```

Use a clean fixture HOME, fixture-only Git name/email and no live credentials.
Run the reviewed native broader targeted suites and the protected publisher
suite in its existing offline network-isolated fixture. A placeholder embedded
web page is acceptable only for focused non-web source tests, never for an
installed binary.

## Existing native configuration and custody

The operator's existing daemon still owns Linear intake, claims, branch
selection, worktree construction, retries, capacity, provider choice, immutable
completion and native tracker outbox. The route fields are host-owned metadata:
exact Linear team/project IDs, repository URL, develop branch, private route
root, private bare staging repository, optional exact issue UUID selector and
trusted executable/inputs. Each selected issue derives an independent directory
`<route.root>/issues/<sha256(issue UUID)>` with its own `.bare`, worktree,
HOME/runtime and provider session state. No sibling Git ref/object/state access.
Route identity does not choose a provider or give an agent forge credentials.

The route registry is private daemon state, not a model-accessible workspace.
Keep the existing original `route-<sha256(issue UUID)>.json` alongside
`stage-<sha256(issue UUID)>.json` and
`handoff-<sha256(issue UUID + NUL + runID)>.json`. Stage intent binds exact
issue UUID, issue key, native run, repo and stage, feature branch, head, one
parent base, tree and handoff digest. The native successful completion carries
both `repositoryRoute` and `publicationPending`. Handoff contents are separate
private evidence, never committed to the source candidate. Unknown original
stage/merge/settlement outcomes are reconciled, not replayed.

The reviewed protected receiver and currently enrolled launcher authority remain **UIF-only**. This successor source adds a common launcher with explicit operator-owned exact file-scope enrollment, as documented in [native route enrollment](../../tools/delivery/local/NATIVE-ROUTE-ENROLLMENT.md); it does not install any sibling enrollment file, grant publisher access, or activate a project. The exact reviewed UIF receiver independently checks all those originals,
private file ownership, live tracker scope, current develop ancestry, source
tree and existing issue-owned author identity. It alone performs the existing
protected GitHub/Linear effects under PR #493 election/custody and preserves
PR #494's approved implementation-only requested tracked-source condition.
Existing report-only work remains unchanged. The diagnostic
`finish-document --verify-scoped-project` returns only fixed metadata and
expressly does not enroll a project or grant publication authority.

### Configuration example (UIF-only; intentionally not a runnable file)

Use this example to interpret existing settings. The UIF team and projects
were recreated. A familiar team key, issue number or repository can refer to
different records. The `Ready` state below belongs to the historical candidate.
Do not create it or change intake to reproduce this example.

For a read-only check, resolve the workspace, team, project and issue in
native Linear. Compare their UUIDs with the original operation and the
owner's approved route. The tracker uses the project's `slugId` while the
route uses its UUID. Both must identify the same project. If any identity
differs or cannot be verified, leave the route and pending operations intact.
Record the discrepancy on the current coordination issue. Rebinding requires
separate authorization from the existing owner.

Use operator-owned absolute paths for path placeholders.
Do not manufacture directories, grant permissions, widen
the model pool or copy existing credentials as part of this example. Leave
existing provider settings unchanged. The same common launcher can be used as the native trusted executable for a sibling only when its exact operator-approved tuple and issue file scope are enrolled. The optional owner-only native-launcher-routes.json beside the reviewed launcher is absent from this package; when used it is an additional exact read-only trusted input. The common launcher offline fixture tests ANQR and OffMenu through the same synthetic local pool. An optional actual OpenCode run of the same fixture proves denied out-of-scope and successful exact allowed edits without production inference or remote effects. A native filter replaces legacy
`project_slug`, `team`, `assignee` and `labels`; do not set both.

```yaml
tracker:
  kind: linear
  api_key: <existing-scheduler-credential-reference>
  filter:
    - teams: ["<team-uuid>"]
      projects: ["<project-slug-id>"]
  active_states: ["Ready", "In Progress"]
  working_state: "In Progress"
  completion_state: "In Review"
  terminal_states: ["Done", "Canceled"]
  outbox: true
agent:
  max_concurrent_agents: 64
  push: daemon
  isolation: process
guardrails:
  enabled: true
workspace:
  root: <existing-UIF-workspace-root>
  route_registry_root: <existing-service-state>/.itervox/repository-routes
  repository_routes:
    - key: uif
      team_id: "<team-uuid>"
      project_id: "<project-uuid>"
      clone_url: https://github.com/maldous/uif.git
      base_branch: develop
      root: <existing-service-home>/.local/share/uif/local-inference/workspaces
      staging_url: <existing-service-home>/.local/share/uif/local-inference/outgoing.git
      trusted_launcher: <reviewed-source>/tools/delivery/local/opencode
      trusted_inputs:
        - <canonical-reviewed-opencode-binary>
        - <existing-local-inference>/SHA256SUMS.opencode
        - <existing-local-inference>/shared
        - <existing-local-inference>/empty
        - <reviewed-source>/tools/delivery/local/entry
        - <reviewed-source>/tools/delivery/local/create-only
        - <reviewed-source>/tools/delivery/local/local-provider.json
hooks:
  after_run: <existing-protected-hook-with-required-feedback-suffix>
  after_run_required: true
  timeout_ms: 60000
```

Keep one shared cap and existing native effective hooks; no project-specific
slot reserve, no per-state cap and no second scheduler. Existing gateway socket
directory must contain only the approved narrow model endpoint. Native
`trusted_inputs` are exact read-only paths, including the real symlink target
of the existing executable. Do not expose a shared HOME, credential file,
provider session directory, stage/registry, sibling worktree, or global
temporary directory. Worker Git commit uses the native run-scoped refresh
shim before committing. The existing daemon's nonsecret Git name/email are
copied only into the new bare's local config; no global credential config is
copied.

## Project identity records and outstanding enrollment

The rows below describe the former UIF team
`53f584e7-70a1-4b1e-b982-b815210e47d4`. Preserve these identifiers for
reconciling historical receipts. Never copy them into a live filter or route.
Re-fetch develop and verify current grants before any release.
A Ready issue, GitHub pull permission or
advertised push permission is not an enrolled protected publisher.

| Route | Exact Linear project / slug | Repository, source branch and observed SHA | Pilot and existing outstanding condition |
| --- | --- | --- | --- |
| UIF | `ffb6c7d9-4eff-46eb-a805-99f0cc2edfa0` / `21558318e036` | `maldous/uif`, develop `9d2b6b396db83cfe5ab47667a5e4cd3e21a3efb3` | Existing protected owner, stage, elected receiver; actual native release and automatic eligible issue receipt still required. |
| OffMenu | `ce60c1ab-a732-4a71-8471-14c9dc393886` / `ccd080f4f6f0` | `maldous/offmenu`, develop `a671ae2f3f7457d52ba69b048d4dc4ddc0c8335f` | UIF-1614; existing integration owner, publisher adoption and current branch-protection gap. No host recovery or product release implied. |
| ANQR | `e780fce4-7412-4060-90bc-68b1fc000502` / `d89f5658aa84` | `maldous/anqr-v3`, develop `c20133cfca3fcab4dde8d52d7036ae1918c35677` | UIF-1646; existing owner-led PR path, unattended publisher and project checks unverified. |
| Cloud | `b434235f-cc3f-4077-b031-1ff52d7b63cf` / `8f2fed722b90` | `maldous/aldous-info-platform`, develop `6eec52b7bfe5f884d3a141a4754de59d6b2376ae` | UIF-1562; source build/test only, separate Cloud source publisher not verified. Published infrastructure main baseline remains unchanged. |
| CircularQuay | `98c8070a-2fb0-438c-9358-634064bf3cca` / `656f1967b41c` | `maldous/CircularQuay`, empty develop `faf8e0242847d9a0026139762d6558ecd39debac` | Dormant platform transport fixture (new); incumbent `UIF-1640` normal protected bootstrap; then authenticated CQ source-owner/project slug and exact actual source paths, isolated staging and native/protected independent-review/effect custody, one shared capacity pool without pilot issue lists, plus normal existing hosted checks. Existing eight hosted checks and scanner failures; no baseline assumption or bypass. |
| CIX public | `9015ca89-b012-4b29-98f9-dbc17c9b8eb6` / `36ab0f59f007` | `cix-project/cix`, develop `882480da5a734de0ac3650f394961397011221b7` | UIF-1647 candidate; public route needs independently verified exact issue UUID list and enrolled owner. Existing activation hold. |
| CIX private | same project and slug as CIX public | `cix-project/cix-operations`, develop `bc86bcdbc56c9f09d6aab6693a736e8f1a78d43b` | Existing private operations custody; UIF-1597 excludes publication, not a delivery pilot. Exact independent UUID list, isolated owner and existing release hold. |

UIF-1677 leaves CircularQuay as a dormant platform transport fixture only: the
exact public `maldous/CircularQuay` repository/project mapping is recognized by
the shared launcher, while deployed ordinary publisher transport does not yet
enroll it. The current ordinary UIF edit scope (`docs/`, `src/uif/`, `tests/`)
does not permit protected publisher or launcher source edits (`tools/` is
read-only), so the incumbent `UIF-1640` normal protected bootstrap and the
owner-controlled `UIF-1632` delivery steps remain explicit: authenticated CQ
source-owner/project slug and exact actual source paths, isolated staging and
native/protected independent-review/effect custody, one shared capacity pool
without pilot issue lists, and normal existing hosted checks. Future normal
merge and source identities remain unqualified until independently observed;
the fixture does not implement or claim them.

For separately authorized sibling enrollment, verify the project `slugId`
and UUID together as described above. Check the repository URL, accepted
base branch and distinct enrolled absolute `root` and `staging_url` against
the owner's current grant. Each owner needs the native source checks,
exact receipt and protected publisher appropriate to that repository.
Do not install the UIF publisher under another scope or give sibling routes
UIF credentials. CIX's two route entries additionally require disjoint,
nonempty `issue_ids` arrays containing actual verified opaque Linear UUIDs,
never the same unrestricted project selector, inferred prose or an empty list.
Ambiguous CIX issues stay unresolved until their existing intended repository
is evidenced. The common launcher accepts only existing exact enrolled writable files for siblings and preserves its exclusions, including AGENTS.md and configuration files. Cloud and the CIX private documentation pilot therefore need their existing separately authorized source paths, and CircularQuay needs its existing initial-integration owner; no blanket root exception is introduced. The native route registry persists the singleton exact issue
authorization, not the mutable catalog list. The diagnostic currently has no
CIX scope.

## Cutover and rollback (existing owner only)

1. Verify remote develop, reviewed exact native source tree and build binary
   digest, merged protected publisher source manifest and actual installed
   executable/unit bytes. Follow the existing
   [operator-only publisher rollout](../../tools/delivery/protected-publisher/OPERATOR-ROLLOUT.md).
   Preserve original stage, registry, outbox, receiver journals, per-issue
   workspaces and original destination receipts. Do not snapshot/restore over
   later effects, rotate credentials, or delete any unknown original.
2. Verify actual native scheduler ownership and one running scheduler. Use
   the existing pause/drain/stop lifecycle only for the approved production
   integration, not to force a restart just to test recovery. Capture and
   wait for actual active/claiming/retrying and in-flight publication custody.
   Native product launch is the existing daemon command, `itervox`, in the
   existing workflow directory with its original service identity. Run
   `itervox doctor` (not --fix), `itervox status --all --json`, inspect the
   effective loaded workflow and existing singleton; avoid launching a second
   service. A staged config is not a live route.
3. Under exclusive existing owner, replace only reviewed executable and
   necessary exact settings-layer bytes plus reviewed publisher/launcher
   source. Retain previous executable/settings/unit bytes and hashes for
   rollback; preserve #494's already-installed required hook. Confirm current
   native process successfully read the correct config and exact 64 cap.
   Native source stage/publisher verification remains unchanged.
4. Accept an ordinary eligible existing issue only through native intake:
   exact repo/branch and issue-owned worktree, real requested source delta,
   current develop parent, private handoff and stage, native In Review, exact
   protected PR/merge and original Linear Done, then another issue's refill.
   Verify independent repos only as their current owner scopes become
   enrolled, never by overriding existing branch checks or activation holds.
   Report-only work remains report-only. Offline two-repo/three-edit tests
   prove source behavior, not real production publication or provider failover.
5. If rollback is needed, stop new dispatch through native controls, allow
   originals to settle or explicitly hold unresolved originals, restore only
   prior compatible binaries/configuration/unit bytes under the same owner.
   Retain all post-cutover originals, issue roots, receipts and tracker outbox;
   do not restore stale state snapshots, replay effects or reassign workers'
   claims by guessing. Verify prior service health/actual custody before
   resuming its previous eligible scope. An unresolved effect is a genuine
   dependency, not permission to duplicate work.
