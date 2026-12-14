# Optional-provider Assess successor

`uif.stokowski_assessment_site_release` renders a successor for a selected
protected assessment site. Rendering is source preparation only. It cannot
change selected configuration, restart a service, call a provider, enroll an
account, or open worker admission.

## Render and select a successor

The release custodian supplies the actual predecessor, accepted digest, and a
new private staging path. Render with `--predecessor`, `--predecessor-sha256`,
and `--output`; the output is exclusive-created, mode 0600, and reports only
its digest. Keep protected owner metadata in existing custody.

The launcher must select the exact successor bytes and digest through its
protected loader. Preserve source, selector, claim, publisher, review, and
installation bindings. The successor's package closure must be independently
verified. Use the established guarded installation and restart procedure for
any effect. Rendering supplies none of those authorities.

## Policy and provider boundaries

The successor validates managed stage policies at every load. Unknown states
refuse the reload and preserve the prior accepted view. Alias policies require
explicit role and capability declarations. Projects outside the selected policy
retain their own owner-controlled contracts.

Provider lineage must match the verified project scope. A fallback scope carries
only workspace, project, and repository identity. It supplies no account
authority, credentials, sender, or provider enrolment. Missing sender,
capability, source, or observer holds the affected stage and preserves pending
originals. It never authorizes a resend.

## Verify before adoption

Run the selected delivery tests for rendering, assessment-site loading, and
workflow policy with the pinned Core and dependency closure. They establish
source behaviour with fixtures. After an authorized installation, separately
read back the site digest, actual enrolled healthy routes, and same-original
recovery through the existing operation receipts.
