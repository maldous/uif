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
