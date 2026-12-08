# Foo-local per-original Assess-only binding

This helper adds a local receiver admission for a completion pin. It **does not**
create a claim, submit a provider turn, post a tracker report, or release a claim.

Install only in the enrolled Foo receiver. Startup selects a fixed root-owned
0700 index directory below its existing protected state directory, the exact
Native/Control role UIDs and enrolled sessions, and the protected receiver
installation digest. Bind a typed Native retained-result reader
`(attempt_id, claim_request_id) -> NativeRetainedAssess` to the real Native owner.
Neither the request body nor the reader's return value supplies a path.

1. For POST `/v1/completion/assess-only/register`, after kernel peer verification
   and a bounded canonical JSON read, call `pins.prepare(raw, uid=..., session=...)`
   **before** acquiring the existing receiver engine lock. This independently
   resolves the Native result and exact lease. The registered transport sends
   the existing version 2 packet and nothing else.
2. Under the same engine lock used for other authorities, call
   `pins.publish(prepared, observe_claim=..., observe_no_write=...)`. These closure
   callbacks use the **receiver's installed Native peer** against the existing
   engine `/v1/claim/read` and `/v1/claim/no-write`, require successful exact JSON
   replies, and execute no transition. Do not use the incoming Control peer or
   any caller-provided reply as the Native authority. Return only
   `{"attestation_sha256": "…"}`; register is a receiver-local route, not an
   engine route and not an attestation.
3. Existing settlement routing first checks the pinned historical singleton
   (both versions remain unchanged), then `pins.lookup(path, uid, raw, session)`.
   This returns the same pinned version 2 packet for exact Control attest /
   original observation or exact Native completion-read / release / original
   observation. Keep existing engine reply validation and the independent
   completion read before release. Neither a local file nor a successful
   register reply is evidence that the engine has accepted an attestation.

Two request aliases are made visible before the primary pin. Lookups compare
the alias to the primary bytes, so a partial registration is not usable.
Retries reconcile the same original, and a conflicting registration cannot
replace an existing pin.
