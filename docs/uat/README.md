# UAT synthetic actors (shared)

This directory provides a small, **source-controlled** set of **synthetic** UAT actors for project playbooks to consume **without using real user data**.

- **Source-only use:** do not create live accounts, do not deploy, do not submit externally, and do not run UAT execution from this directory alone.
- All emails use the reserved `example.test` domain and are non-deliverable by design.

This is the remaining shared-directory work referenced from UIF-494.

## Files

- `actors.json` — canonical synthetic actor records (exactly five).
- [UIF acceptance journeys](uif-journeys.md) — planned scenarios and acceptance evidence for the five actors.

## Schema (actors.json)

Top-level object:

- `schemaVersion` (number): schema version for this file. Current: `1`.
- `actors` (array): list of actor records.

Actor record fields:

- `id` (string): stable actor ID in the `UAT-###` namespace (e.g. `UAT-001`).
- `name` (string): display name (synthetic).
- `email` (string): unique synthetic address using `example.test`.
- `locale` (string): UI locale tag (BCP 47 style, e.g. `en-AU`, `es-MX`).
- `country` (string): ISO 3166-1 alpha-2 country code (e.g. `AU`, `MX`).
- `projectRole` (string): the actor's testing role/focus for playbooks. **This is intentionally separate from** `locale` and `country`.

## Naming and deterministic load convention

The five `UAT-###` actors above are intentionally fixed and human-curated.

For larger synthetic loads, create additional actors using the **deterministic** ID namespace:

- `UAT-LOAD-000001`, `UAT-LOAD-000002`, ... (zero-padded, incrementing)

To keep generation reproducible across projects and environments, use a **fixed seed** (for example: `"uif-uat-load-v1"`) and derive any generated names/emails from that seed plus the numeric suffix. The goal is that a playbook can re-generate the same synthetic identities locally without ever requiring real user data.

Example (illustrative; do not run against production):

- ID: `UAT-LOAD-000123`
- Email local-part suggestion: `uat-load-000123` (still using `@example.test`)

## Safety / non-goals

- No real people, no real inboxes, no live accounts.
- Not a directory of credentials.
- Not an authorization to execute UAT, load tests, or deployments.
