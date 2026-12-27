# Native provider transport successor

## Ordinary UIF release installed on 23 December 2026

The operator confirmed deployment at 12:18 AEDT after protected
[PR #497](https://github.com/maldous/uif/pull/497) merged with both checks
passing. The separate successor package and manifest preserve the original
[exact native v6 shared scheduler package](shared-itervox-scheduler.md)
and binary as historical qualification artifacts.

- Merged UIF source: `4a8a45f97e44c3b182d7b9ab64d9c1d9f9d4e6aa`
- Source tree: `86b1ad5fc2404cfcac774114d3d1697d614cb3b0`
- Installed native revision: `d4426f68e1e3c28de15d856389becb8b7242526b`
- Installed binary SHA-256: `60e29c44ec7c1f3303f731bc5948a1e12e3e231ba1a39113ac0ec5a9b5f5569d`

At cutover the operator verified one scheduler (PID `3016402`), global
capacity 64 and only the enrolled UIF repository route, using profile
`public-uif-tools-gateway`. Gateway health returned HTTP 200 and protected
publisher recovery exited with status 0. Dispatch resumed after the controlled
idle restart with original receipts retained. The log reported no original
repository route for a legacy terminal workspace, so removal was not forced.
These observations describe the cutover, not ongoing health or configuration.

## Foo scheduler cutover on 27 December 2026

The installed scheduler revision was `fee0315977fcd9d9ffaf8f0d6d46e62ed6ec78d2`. Its binary SHA-256 was `ad410076f4e262fa79caae3bb46e7f7802f26c4b13bd4a4faaa1799cf2c1a222`. The offline race suite passed in 54 packages. One scheduler held both locks after restart. All 1,066 original registry records were unchanged at cutover.

The configuration retained 42 profiles and added three fresh transports for two evidence-only report routes and one independently reviewed documentation route. Enrollment does not authorize historical replay. The first completed poll started no work. Verify pickup, publication, settlement and refill separately.

For rollback, drain new work and confirm no pending effects. Restore the previous service unit, settings, grants and manifest together. Preserve any changed workspaces and receipts. Verify the original executable, both locks, package checks and a fresh tracker poll before resuming.

Verify the diff is confined to this one section and compare every revision, digest and count with this record. Documentation only. No runtime changes.

Describe the actual changes and decisions in one short paragraph. Distinguish edits made from checks left to the host. If blocked, state the unresolved question explicitly.

## Qualifying nonprivileged Foo cutovers

The release record above predates ordinary user systemd. In this arrangement,
one Itervox user service runs the nonprivileged scheduler, relying on native
process isolation; the trusted launcher creates the separate model sandbox.
An outer Bubblewrap around the daemon prevented inner namespace creation on
Foo. The historical fixture results below do not qualify this arrangement.

Qualification requires separate evidence for isolation and delivery:

- Verify the effective user service, runtime identity and exact candidate
  revision, with one scheduler and no competing legacy services or sockets.
  Verify that the selected gateway is private and included-only, with no paid
  fallback; a configured endpoint alone does not establish this boundary.
- In an isolated disposable fixture, exercise the actual native isolation and
  trusted launcher/model sandbox with the candidate: require a real scoped
  repository edit and a denied write outside the model's allowed scope to a
  fixture-owned target. Verify that target remains unchanged. A stubbed boundary
  or successful launch alone is insufficient; do not test writes against live
  shared state.
- Separately require real authorized delivery evidence bound to the original
  route, run/session and source revision, including destination readback of the
  approved protected publication and completion effects. Synthetic fixture
  publication, a version probe or a health response cannot qualify delivery.

This is a qualification checklist, not current acceptance or authorization for
service operations, deployment or permission changes. Keep failed or unverified
routes closed and preserve existing ownership, receipts and holds.

## One shared provider selection and immutable custody

The single scheduler continues to own one fungible 64-issue ceiling.
The native optional `agent.fresh_launch_profiles` is an unordered set of
**already enrolled, currently eligible, equivalent transport profiles**.
Native lane load determines selection; issue-specific hashing breaks ties
instead of provider precedence, and existing breaker/native global capacity
applies. Multiple models sharing one account share the same quota pool.
Do not assign a fixed provider to a delivery stage or split the 64 slots by
provider or project. Keep each provider's existing verified spending/access
restrictions. An unavailable or unverified provider cannot be admitted by
adding its name to the list.

The optional `agent.fresh_launch_scope` intersects the shared unordered set
with the exact original repository route key. The reviewed public scope
fixture is `tests/delivery/fixtures/native-public-account-scope.json`.
Its `public-hosted` profile is only a fixture label; use an exact qualified
profile ID. Included/free ordinary public source is approved for UIF,
CIX public, OffMenu, ANQR, CircularQuay and Cloud. The separate CIX private
operations route has no qualified transport and is absent. This does not
expand repository write or protected publisher permissions. Existing
funding, data and provider access restrictions still apply. With the scoped
unordered set, keep the legacy preference-chain setting
`agent.backend_fallback: false` (the existing default).

Native review and ordinary automation retain their role/profile instructions
and permissions while selecting transport from that same eligible pool.
The original route retains implementation `native_launch` and independent
`native_stages` claims. The stage map is append-only; a native session once
known cannot change. Duplicate events, restored unresolved stages and
unbound legacy originals cannot adopt a different provider by redispatch.
A verified paused session can resume the same native session with its
original claim. Native completed history carries actual `agentSessionID`,
provider profile, pool, original run identity, explicit resumed state and
claim stage separately from the timeline log session ID.

The protected UIF receiver continues to establish original issue, repository,
branch, owner, source tree and protected effect custody using the existing
private route/stage/handoff receipts. Provider metadata is non-authorizing
evidence; the successful native source run must agree with that original
launch and actual completion session. Earlier valid stage snapshots may
remain a prefix of a later private record (including one authorized session
fill), but an existing known original stage or session cannot be replaced.
Neither successful model completion nor a provider receipt authorizes
protected publication or Linear Done.

The native Codex argument-order correction keeps global permission flags
before the exec subcommand. Its parser/client qualification does not make a
Codex provider live. A native Codex Responses-compatible transport and account
identity must already be available before eligibility. A Chat Completions-only
route is not a substitute. No paid fallback or provider billing change is
included.

## Interrupted account quota

The existing gateway's owner receipt is the evidence for a typed account
quota event, not prose, status text or tool output.
A native event retains the exact original run and branch/session and, when verified,
account receipt identity; it keeps an unresolved original out of ordinary retry,
replay, dismiss, reply and cleanup. The unverified original remains held even
without owner readback. Unrelated healthy work continues where the existing
runner breaker permits it. Account-specific exclusion is not established until
the exact authoritative request/session binding is independently verified.
A gateway transport outcome alone does not establish downstream effect
custody: verified original settlement remains on its own protected route.
Do not reopen or transfer an ambiguous original simply because another
provider is available. Recovery still needs affirmative exact owner evidence
of the original disposition and compatible native continuation. The bounded
private owner-file reader is candidate source, not a live installed binding;
the exact call/session association has offline source and synthetic
positive/negative evidence. The gateway retains one immutable private owner
receipt correlated to the independent Caddy access log by call UUID, issue,
native run/session and 429 status. The source fixture
`tests/delivery/gateway/native_account_fixture` exercises actual OpenCode,
Caddy, LiteLLM and mock upstream providers: only one plan request after the
terminal quota, a held account, and a successful fresh independent account
turn in the same gateway. A fresh worker is not replay of the held original.
The daemon optional operator environment `ITERVOX_GATEWAY_OWNER_RECEIPTS`
is a same-UID private absolute directory validated without following
symlinks; absent or invalid preserves unresolved hold. The daemon captures
this operator setting and unsets it before dotenv loading, excludes the
owner receipt directory from routed model isolation, and restores unresolved
custody before destructive terminal cleanup. Malformed retained state cannot
authorize workspace removal. No such live binding is established here.

The provider admission/source diagnostic tests are distinct from live provider
recovery, account renewal, protected publication and actual throughput.

## Offline composition fixture and isolation boundary

The native successor retains the source test
`TestFixtureActualNativeThreeEdits`. It uses disposable local Git repositories,
two synthetic transport profiles, an actual reviewed source launcher and a
local synthetic model server. It verifies three real source changes over two
repositories, shared capacity/refill, the actual native authenticated commit
refresh, exact native provider/session metadata, immutable stage/handoff
records and separate source-only completion. It creates a private disposable
fixture root marker. The UIF script
`tests/delivery/fixtures/native-daemon-publish.py` consumes that unmodified
native history, verifies the original protected custody, uses a disposable
local forge and synthetic tracker effects and demonstrates the protected
push/create/merge/attach/Done sequence for one UIF issue. It refuses a root
without the explicit disposable fixture marker. No sibling protected publisher,
real hosted scanner, real provider account or production owner credential is
used.

Run the native fixture in an isolated temporary directory with an empty
fixture HOME plus nonsecret test Git name/email, explicit fixture launcher and
the exact compiled candidate binary. See the separate release package fixture
instructions. The default composition fixture stubs the **outer** native
process mechanism; the inner reviewed launcher actually uses Bubblewrap.
Use `V6_ACTUAL_OUTER=1` for the stock native mechanism and
`V6_ACTUAL_OUTER=landlock` for its documented Linux Landlock helper only in
this explicit fixture. On Foo both real outer mechanisms currently fail
the nested Bubblewrap namespace operation. No source commit, native stage or
protected publication occurred in those failing outer runs. There is no
supported proven configuration-only workaround; do not disable outer
isolation, expose shared state or namespace mapping paths to work around
the failure. The typed native model action instead retains the real outer sandbox for
the reviewed launcher and launches the narrow model child independently under
its existing single Bubblewrap boundary. Native daemon-side authorization
pins the original route, run, prompt, session and launcher bytes and
reserves the action under the private per-issue lock across daemon processes;
an unknown reserved original cannot execute twice. The model receives no
host action token. Only the original nonsecret issue/run attribution is
inserted in the reviewed provider config. No caller-supplied process command,
path or privilege break is accepted. The actual native and actual OpenCode
synthetic gateway fixture exercises this path with
`V6_ACTUAL_OUTER=1 V6_ACTUAL_NATIVE_TYPED=1` and explicit
`V6_REAL_OPENCODE` (a reviewed executable copy). The integrated test checks
actual provider session custody, negative original action cases, exact
repository edit and native commit-refresh/stage followed by synthetic protected
UIF publication. The readonly reviewer uses the same native pool and
separate original stage/run/session; its only writable artifact is the exact
existing review verdict and it cannot alter source HEAD. Actual integrated
qualification proves that reviewer stage and verdict after the three edits.
Report-only automation separately retains its original stage/session and
private handoff output without changing the staged author branch. Set
`V6_ROLE_PARITY=1 V6_REPORT_ONLY=1` for the combined actual fixture.
Actionful automation and native Codex role dispatch are separate acceptance
work, not implicitly admitted by this ordinary source candidate.

Provider source tests and offline actual composition are not permission to
activate a multi-project or provider-native production route. The existing
UIF source route remains separately owned and unchanged until the operator
can demonstrate the actual full approved end state.
