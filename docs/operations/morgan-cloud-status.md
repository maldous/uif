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

## Renew through the credential owner

Use the existing issuer and protected vault owner to renew the same approved
Morgan identity and update its existing reference. Reconcile the immutable
issuer operation and vault update first if the result of a previous write is
uncertain. When the platform confirms the replacement reached this instance,
perform a new authenticated read. A same-instance renewal can pair reads with
`begin_identity_readback(expected)`; a replacement uses the single-read
function and the independently retained pre-replacement pins. An issuer
receipt and applied vault/instance readback are needed to establish that the
observed access used the renewed credential. None of these functions creates
an approval, claims an issue, renews a secret, or runs during startup.

Unattended renewal requires a supported issuer operation and protected vault
update/readback available to the existing owner, plus supported delivery to
the managed runtime. Until those interfaces are identified, use the existing
owner workflow. A successful GET with the previous credential does not prove
renewal or automatic propagation.
