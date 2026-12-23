# UIF-1633 gateway source custody (source only)

This directory records the existing installed gateway integration, not a new
service or scheduler. It contains the byte-exact UIF-1451 plan endpoint,
quota guard and payload mapper, and the UIF-1447 shared router callback at
its installed revision. `ORIGINAL-SHA256SUMS` records their independent
baseline. The current plan unit imports the endpoint through its existing
`serve.mjs`; digest comparison with both current sibling source files and the
retained concurrent release agrees. The current gateway callback agrees with
its retained original digest. No lease, account identity, secret, environment
file, authentication token, generated model inventory, process config, or
credential-bearing launcher is included.

The endpoint uses the existing DevKit SDK `openai` 7.21.0 under `./devkit`
(DevKit commit 0a36fefeb913055c8c7a1a29b63d82b96b2e841a), Node 24.24.0;
the callback uses LiteLLM 1.114.2. These are runtime dependencies, not
vendored in this repository. Materializing the reviewed runtime integration
with these exact sources remains with the existing owner. Do not execute
this source against live providers simply to qualify it.

No deployment, route activation, policy, scheduler, permission, or secret
change accompanies source custody. UIF-1633 acceptance additionally requires
an authenticated exact-account failure and original-attempt disposition
contract at the native runner boundary; recording the baseline does not
establish that end state.

## Boundary correction (not standalone rollout)

The successor filters narrowly recognized pre-observable subscription
terminal SSE into HTTP 429; after observable/unknown data the original SSE
is kept without a second request. Existing account eligibility exclusion
remains unchanged. `tests/delivery/gateway/test_plan_boundary.mjs` uses
only a synthetic loopback server and the exact SDK dependency;
`test_router_filter.py` uses synthetic metadata and a mocked catalog under
LiteLLM 1.114.2. These tests do not certify native runner failover.

## Existing native request correlation

Source-only owner receipt continuation uses the existing private gateway
folder, generated Caddy call UUID, native OpenCode session and routed worker
run/issue IDs. Native provider options may interpolate the already-exported
`ITERVOX_ROUTE_RUN_ID`/`ITERVOX_ROUTE_ISSUE_ID` into `X-UIF-Run-Id` and
`X-UIF-Issue-Id`; no key, permission or signer is added. LiteLLM's native
`include_call_id_in_error_body` returns its exact Caddy-generated call UUID.
The owner receipt writes only a SHA-256 of the canonical pre-call body plus
nonsecret account, call, run, native session, issue and error status. No raw
request body, credential, or provider output is retained. Final account
attribution is written only for exact known subscription deployment
quota observations with the typed provider code and matching final proxy failure;
other/mixed deployment failures write no receipt. Duplicate identical native
bridge callbacks are not proof of repeated provider requests or absent replay. Transport disposition
is conservatively unknown, which cannot authorize replay. Existing owner
Caddy access log's exact call/session/run/issue/status independently qualifies
the native readback. Missing, rotated, partial, ambiguous, or delayed metadata
leaves original custody held. This does not settle previously observed
GitHub/Linear/tool effects and never replays unknown operations.

## Optional offline catalogue discovery (UIF-1658)

The independent `catalog_discovery.py` report reads retained anonymous public
monthly catalogue bytes and their raw Ed25519 signature. It uses the existing
runtime's cryptography package with the pinned upstream public key. It has no
network, credential, configuration, router, account or eligibility write
path. Run `python catalog_discovery.py catalog.raw catalog.sig` offline;
optionally supply `--observed identities.json` containing only exact separate
nonsecret provider/model pairs, not credentials or requests. It reports
tool-capable text metadata and provenance; claims and existing mechanism
labels must never be treated as current free pricing, account scope, health,
or admission. Unsupported and remote models remain discovery only. The
current native gateway still independently qualifies each exact account and
model; missing/invalid/older catalogue reports never disable or enroll routes.
