# Read-only Morgan Cloud status

This diagnostic is separate from Foo's native credential file and controller.
It performs only GET of the exact UIF authority HTTPS `/v1/status` route, through
the configured environment HTTPS proxy. It does not start, stop, claim, send,
renew, publish, mutate quota, or perform provider inference.

In the authorized Morgan Codex Cloud environment, use the environment owner's
HTTP-secret settings to provision `UIF_MORGAN_ACCESS_CLIENT_ID` and
`UIF_MORGAN_ACCESS_CLIENT_SECRET` with the already approved scoped Morgan
identity. Restrict both to the exact hostname built into the client, port 443.
Use network secret bindings, not plain environment variables, chat messages
or credential files. Run only in the intended managed runtime that receives
those placeholder bindings and normal environment HTTPS proxy. Do not unset
proxy settings or redirect the request. An environment republish does not
retroactively bind a running task.

From exact UIF source in that environment:

```sh
python3 -I -S -B tools/delivery/morgan_cloud_status.py
```

The command emits only role, stopped and coordinator epoch. Missing bindings
or a bypassed proxy cause a pre-request refusal; redirect, invalid content,
different role or ambiguous status is not a verified status. This verifies the
authenticated Morgan-role route from the invoking runtime, not its enrollment
provenance or global work status. Keep the operation receipt when proving the
specific runtime. Do not report this as a binding on a different existing task.

## Restore the attached instance and retain the configuration

1. Read the attached instance via Cloud Environment status. Record its
   environment ID, source configuration ID and version, desired and observed
   revisions, network enforcement and nonsecret binding readiness. Use the
   settings for this instance. Saved environment settings are a separate
   surface and do not establish the running instance's applied configuration.
2. Reconcile the original approval in the parent Dot conversation. An uncertain
   submission or an absent card in search is insufficient to submit again.
   When the platform finds the original, act on it through that approval and
   wait for a current applied revision. If the platform explicitly confirms
   that no request was created, use the normal Cloud Environment change
   request for that exact attached instance. Preserve its other grants. Add
   only the authority hostname and use **Network secrets** to select the
   existing approved Morgan references for the two variables above. Verify
   both mappings are restricted to that hostname over HTTPS on port 443.
   Use the owner picker for reference identification. Runtime status does not
   establish the exact vault reference IDs or the original approval outcome.
3. Once applied, check the same instance's enforced settings and run the
   authenticated GET above. Record only redacted identity status and the
   environment/revision receipt. Where available, persist the approved
   configuration through **Promote**, or have the saved-profile owner update
   the exact source profile under **Settings → Codex Cloud → Environments**.
   Preserve the existing reference mappings and other grants.
4. For a rebuild or replacement, read the new instance's source profile version
   and fresh applied revision and compare with the approved profile and
   reference mappings. Run the probe **in the replacement instance**. To
   verify authority continuity, call
   `tools.delivery.morgan_cloud_status.verify_runtime_identity(expected)` from
   the trusted UIF checkout with its `src` on the Python import path. Supply
   an `IdentityReadbackExpectation` retained independently of the candidate
   instance and response, using the existing authority, logical session,
   installation, deployment, policy, epoch and stop pins. Record the redacted
   result alongside the new environment receipt. If a pin legitimately changed,
   reconcile it through the existing owner record before testing continuity.
   A matching identity readback does not itself establish runtime replacement;
   the platform's new instance and applied profile receipt provide that evidence.

## Refresh expiry or rotate a secret through the credential owner

**Routine expiry refresh.** Use the existing Cloudflare Access service token
in the authorized issuer account. Cloudflare resets expiry to the refresh
time plus the configured duration. The client ID and client secret stay the
same, so an existing Network secrets binding needs no vault rewrite or runtime
replacement. For automation, the existing issuer owner can use
`POST /accounts/{account_id}/access/service_tokens/{service_token_id}/refresh`
with an authorized management credential holding `Access: Service Tokens Write`.
Use the pinned issuer account and token resource ID, keep the configured
duration, and retain redacted issuer evidence for the same token and its new
expiry. If the reply is lost, read back that token before deciding whether to
retry. A deployed unattended caller for this token has yet to be verified.
[Cloudflare renewal guide](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/#renew-service-tokens)
· [Refresh API](https://developers.cloudflare.com/api/resources/zero_trust/subresources/access/subresources/service_tokens/methods/refresh/)

**Secret rotation.** When the issuer actually changes the client secret, the
protected vault owner updates the existing reference. Reconcile the issuer
operation and vault update before retrying an uncertain write. Verify that the
managed instance has applied the new secret version and then perform the
authenticated GET. If the old secret remains valid during a grace period, a
successful GET alone cannot establish which version was used.
[Cloudflare rotation guide](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/#rotate-service-token-secrets)

**Runtime evidence.** The 26 November issuer recovery recorded an expiry
extension for the existing Morgan token. The original UIF-1320 hostname
approval, the applied vault binding, and authenticated `role: morgan` from
the attached runtime require their own evidence. For an already bound runtime,
`begin_identity_readback(expected)` can pair reads across an issuer change.
A replacement uses the single-read function and independently retained
pre-replacement pins. The probes are read-only and run on demand.
