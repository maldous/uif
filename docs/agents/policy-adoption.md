# UIF source and installed policy reconciliation

At startup use the installed bundle selected by the environment owner and
verify its source and exact policy digest. Read the [source policy](uif-worker-policy.md)
and [environment profiles](environment-profiles.json) for the checkout under
review. Preserve current user directions and narrower holds when the installed
and source bundles differ.

| Evidence | Result |
| --- | --- |
| Selected installation | Policy 2.1.0 from reviewed source `bb972a9d8301e9b714a706dd8e7094e6641d715b`, SHA-256 `ae919c9135252628e13392b9276a756bf84f6d48cf7f1db391303ef7ea5f3c12` |
| Reviewed source compared | Policy 2.1.2 on authenticated develop `7d8c7c7b9deaec3fdfb97d53d5027087b207f588`, SHA-256 `c23abc740e04ce875667fdb30d72d9e78a46ab66a6478126bc4e491787d079cb` |
| Reviewed changes | Gitflow and the independent `maldous/uif-mcp` repository under the UIF role. Confirm the individual repository's visibility and custody before using it. [Merged host source](https://github.com/maldous/uif/pull/673) |
| Next source candidate | Policy 2.1.4 maintains the reviewed UIF and Cloud source assignments, preserves CIX and other holds, and retains portfolio observation and individual commissioning through the existing coordinator and separately commissioned owner paths. Use the candidate's [manifest](uif-worker-policy.json) for its digest. |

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
