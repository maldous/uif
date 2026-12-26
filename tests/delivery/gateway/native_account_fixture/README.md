# Manual isolated native account recovery fixture

Run only in a disposable Linux network namespace with loopback and no
provider credentials. This test is opt-in engineering evidence, not a new
deployment gate. Copy these files and the reviewed gateway `quota.py`,
`owner_quota_receipt.py`, `groq_overflow_retry.py`, `external_free.py`,
`endpoint.mjs`, `guard.mjs`, `payload.mjs`
into an owner-private scratch directory mounted as `/fixture`. Copy the
exact OpenAI 7.21.0 dependency to `devkit/node_modules/openai`. Render the
reviewed `Caddyfile.example` with both path placeholders replaced by
`/fixture`. Mount the existing pinned OpenCode v2.3.2 executable read-only as
`/opencode`, the existing Caddy executable as `/caddy` and the existing
LiteLLM 1.114.2 virtualenv at its original path. Mount only these required
paths, system binaries/libs, scratch, and no credential/provider home.
`bwrap --unshare-all` provides only loopback; run `/bin/sh /fixture/run.sh`
there. The fixture uses only fabricated request data and provider keys.

Initial synthetic plan metadata qualifies only the mock subscription route.
Its real guard sees one upstream typed SSE quota and holds the account. The
actual OpenCode original returns terminal quota; the native response call UUID,
owner Caddy log and immutable private receipt must correlate exactly. The
fixture then makes the independent mock account eligible; a separate fresh
native invocation uses the inherited unchanged shared availability/filter and
completes through the same still-running gateway, while plan upstream calls
remain exactly one. This proves immediate fresh work after a qualified hold
under synthetic metadata, not actual live provider/account availability or
safe replay of the original. The native custody tests separately preserve
original worktree/session and prohibit generic replay.
