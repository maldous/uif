# Foo Assess-only provider terminal failure contract (UIF-1356)

## Scope

An exact OpenAI Responses original can contain a fully received, durably
retained terminal failure instead of a valid assessment. Today the owner can
read its HTTP receipt, but Native and Control only settle valid reports.
This contract is for scoped no-write Assess, not for an ordinary workflow
transition, an Author run, or a failed transport with an unknown provider
outcome. Foo uses the existing local Unix authority only.

## Evidence and disposition

- Return a typed terminal-failure observation from the authenticated owner
  read-only socket, never a synthetic model report. Bind it to the exact
  persisted attempt key, request digest, operation, model, owner/account
  scope, HTTP status and retained response digest. Do not return the body
  as public evidence. Retain the body under the existing private policy.
- Recognize only a fully retained final HTTP error or a fully retained
  Responses envelope with matching identity and explicit terminal failure
  or incomplete status. A malformed body, short read, missing row, in-progress
  response, ambiguous transport failure, or mismatched evidence remains held.
  A successful response with unusable report output is distinct and needs an
  explicit disposition policy; do not infer a no-start or a refund.
- Native validates the existing durable locator, exact grant, live claim,
  no-write proof, same workspace identity and unchanged local original around
  owner observation. Before waking Control, preserve canonical failed-original
  bytes bound to the exact fence, original attempt, run, intent and failure
  evidence digest. Use a distinct failed-original schema, not the
  successful Assess report schema.
- The enrolled Native observer independently reads the failed original from
  that exact workspace. Control renders a typed failure attestation with a
  separate completion hash domain and no report or successor. The Foo root
  pin receiver independently verifies the same observation and recomputes the
  disposition hash. The local engine accepts only that pinned attestation and
  reuses the existing current-grant, no-write and absent-report checks.
  Preserve the existing byte and hash contracts for old success receipts.
- After exact authoritative completion readback, Native records a terminal
  unsuccessful assessment, releases the original claim and slot once, and
  leaves the tracker stage unchanged. Reconcile the original disposition and
  existing release receipt after interruption. An accepted authority fact
  means the failure was settled, not that the assessment succeeded. A failed
  original must not be consumable as the successful Assess-to-Author sequel.
  No provider replay, new claim, or budget refund is implicit.

## Release and verification

Roll the owner, Native, Control, Foo receiver pin validator and local authority
engine as one compatible release. Preserve Foo's Unix socket startup binding.
Do not restart or replace the authority using a generic deployment bundle that
could select a Cloudflare-hosted transport. Keep current success readers and
the existing held records compatible.

Verify on a fixture mounted on the local Unix path: failed-original observer
never calls the provider; duplicate wake reads existing completion without a
second attestation; wrong original/route/model/lease and stale workspace do
not settle; missing, corrupt or ambiguous original stays held; interruption
after completion or release does not rerun or reacquire; budget remains
unchanged; failure produces no report, stage transition, or Author sequel;
legacy success still verifies exactly. Live verification requires an explicitly
admitted bounded fixture and separate rollout ownership.
