# Repository and executor setup

1. Select the role and repository using the [environment profiles](../agents/environment-profiles.json).
   Confirm its current baseline from the authorized source and project rules.
   CircularQuay uses `develop` following its bootstrap PR merge. Confirm
   the selected installed profile and current project source before work.
   Use the Cloud infrastructure baseline on `main`. Keep separate checkouts
   for the CIX product and operations repositories, and verify visibility
   and custody individually. Verify retained local source before isolation.
2. Identify the actual checkout, mount and OS owner. On Foo, independently
   verify the host and operation's user, paths, source, dependencies and shared
   resource headroom. In cloud, verify storage, credentials and dependencies
   from the selected executor. Treat Foo files and other cloud storage as
   separately scoped, authorized transfers.
3. Verify the toolchain and locked dependencies selected by the repository.
   Confirm only the configured services and data dependencies used by the
   operation. Use authorized metadata and test surfaces. Keep private payloads
   and credentials with their original custodian.
4. Check actual workflow credentials, connector permissions, skill visibility
   and useful invocation in the calling environment. Verify a commissioned Foo
   host route's caller, schema and specific task grant before use. Keep any
   retained historical receipts under their original operation identity and
   reconcile uncertain effects before authorized follow-up. Preserve the
   distinction between a tool's source, installation, discovery and success.
5. Run the affected checks for the exact revision and target. Record terminal
   results separately from submissions. Recheck ownership and destination
   rights before any integration, publication, release or deployment.

Follow the [startup and recovery guide](startup-and-recovery.md) when evidence
is missing or ownership, source or executor changes.
