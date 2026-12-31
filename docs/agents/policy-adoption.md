# UIF source and installed policy reconciliation

At startup use the installed bundle selected by the environment owner and
verify its source and exact policy digest. Read the [source policy](uif-worker-policy.md)
and [environment profiles](environment-profiles.json) for the checkout under
review. Preserve current user directions and narrower holds when the installed
and source bundles differ.

| Evidence | Result |
| --- | --- |
| Earlier installation | Policy 2.1.0 from reviewed source `bb972a9d8301e9b714a706dd8e7094e6641d715b`, SHA-256 `ae919c9135252628e13392b9276a756bf84f6d48cf7f1db391303ef7ea5f3c12` |
| Reviewed source compared | Policy 2.1.2 on authenticated develop `7d8c7c7b9deaec3fdfb97d53d5027087b207f588`, SHA-256 `c23abc740e04ce875667fdb30d72d9e78a46ab66a6478126bc4e491787d079cb` |
| Reviewed changes | Gitflow and the independent `maldous/uif-mcp` repository under the UIF role. Confirm the individual repository's visibility and custody before using it. [Merged host source](https://github.com/maldous/uif/pull/673) |
| Earlier accepted source | Policy 2.1.3 at `cd5f55852dbd703454061ca2d614b9749986bcf4`, SHA-256 `128120b37e67a5dd25e2968445b1f7bd6e650bd9e01171260448cb248d1c0566`. It extends portfolio observation, preserves project-specific holds and distinguishes Gitflow promotion from installation. |
| Earlier reviewed source | Policy 2.1.4 at `43f099f30922ab3f519a5bb8c35400ea2cccfba6`, SHA-256 `31947b61e5ff0d0d8b3b2d1cf919a79fab5dcb682d58bc238b08af0bcb8e1993`. The policy routes denied actions to their accountable owner. Compare the [manifest](uif-worker-policy.json) and the actual role profiles separately. |

Use the selected startup pointer and its matching manifest for installed
identity. The table records earlier comparisons only. After a policy change,
verify the selected version, digest and reviewed commit on the consuming host.
A clean source check alone cannot detect an older startup pointer. Confirm a
single active pointer and preserve any local instructions after its generated
header. Reconcile a hand-edited header with its owner before adoption.

The CircularQuay bootstrap exception ended when its integration PR merged.
Recheck current `develop` before relying on any older profile. The selected
environment retains its reviewed policy until a separately authorized adoption.

Keep the five existing delivery roles and assigned Cloud infrastructure role.
Operations and Sentry awareness includes Enterprise Calculus while its proof
programme, Lean permissions and custody stay with its existing owner. Apply
OffMenu's existing entrypoint, ledger and holds in its authorized environment.
Source preparation and generation do not authorize intake expansion, service
activation, production deployment, or a change to CIX control state.

Before adoption, the policy owner reviews and publishes the exact candidate.
Consumers use the [startup procedure](startup-template.md) for independently
authorized installation, acknowledgment, discovery and observed use. Keep a
matching reviewed checkout available for each still-selected version. Verify
separate release and go-live evidence through the runtime and release owners.
