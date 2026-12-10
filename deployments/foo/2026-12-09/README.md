# Foo production source snapshot — 9 December 2026

This snapshot preserves the UIF source delta from `develop`, including the
running Assess and Author rollout, the Foo-local claim receiver and engine
bridge, installed source overlays, and reference copies of the selected Python
launch wiring. It records observed installed SHA-256 values in the manifest.
The rollout commit in the manifest is the commit used for the previous
installation; this snapshot commit adds source already running on Foo. It is
not a production deployment and does not change active selection or intake.

Reference files under this directory are not installation inputs. Some are
generated per host and contain placeholders instead of organization, account
or enrollment values. Re-render and verify them using the established owner
inputs and procedure in the [Foo installer runbook](../../../docs/windmill/foo-installer-workflow.md).
Claim authority stays on the pinned local Unix socket; Workers AI is only an
inference provider.

Credentials, protected enrollment and claim records, runtime databases,
provider accounts, host-specific workflow configuration, and protected
dependency/owner bundles stay in their existing custody. The manifest records
selected protected-artifact digests for comparison without copying the inputs.
This source capture does not restore live lease state or grant Author access.
