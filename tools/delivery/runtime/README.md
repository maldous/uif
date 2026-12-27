# Portfolio startup verification

The runtime owner installs `verify-delivery` beside a private
`portfolio-grants.json` and `delivery.sha256`. Maintain these inputs in
the owned deployment directory across application upgrades. The verifier
only reads local state. It never starts a service or dispatches work.

## Standing authorization

Use the reviewed owner decision to populate each project entry. Retain
that entry when a provider becomes unavailable, a check fails or a route
is temporarily deactivated. Record a revocation or scope change explicitly.
Never infer authority by importing settings or an issue description.

The `delivery-grants-v1` object contains `projects`, `tracker_filter`,
`private_packages`, `asset_directory`, `runtime_directory` and `runtime_uid`.
The runtime directory is a sibling of the deployment directory. The tracker
filter must equal the configured intake. Private package directories are
relative to the deployment directory and supply their own checksum lists.

Each project ID maps to a record with three fields.

- `authorization` records the scope of the owner decision for review.
- `protect_retained` selects the archive checks for existing workspaces.
  Keep this enabled where required even if no new work qualifies.
- `qualified_routes` maps route keys to the reviewed `digest` and
  `fresh_profiles`. An empty mapping grants no fresh admission.

## Qualification and upgrades

Verify the owner, repository, base, allowed paths, isolation, reviewer and
destination against the standing decision before admitting a route. Pin the
SHA-256 of the UTF-8 route object encoded with Python JSON defaults, sorted
keys and compact separators. Use the same ordered list of authorized launch
profiles as the scheduler. Profiles represent execution permissions. Model
and provider selection remains dynamic within each eligible profile.

Stage the settings, policy, verifier, package checksums and delivery manifest
together. Pin the policy, settings and verifier in the manifest. Test the
staged generation and retain the previous verified generation for rollback.
An upgrade that drops a qualified route or changes its scope must fail until
the owner reconciles the change. Never rebuild the policy from an unverified
candidate. Verify the installed generation again before admission and check
live delivery and settlement separately.
