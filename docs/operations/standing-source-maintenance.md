# Standing-source recovery before the first publication

The first-standing-source original is write-once. If canonical `develop`
advances after that operation but before the first normal publication, a
fresh issue cannot supply the release evidence that the normal refresh
path correctly requires. A stale source is not an empty queue.

A separately authorized Source-owner maintenance operation may replace only
the selected source for an enrolled project. It must not issue a publication,
acquire or release a claim, authorize a workspace, adopt an issue policy, or
reclassify any existing original. The installer and SOURCE owner must agree
on the active installation and release. Project and repository come from
current enrollment. The exact predecessor digest, candidate source, bundle
digest and operation identity come from an independently approved original,
not a caller's path, current ticket or stale configuration.

1. Verify the current selected source and preserve the first-standing-source
   original and all existing refresh and publication receipts. Validate the
   candidate bundle with the existing checkout custodian and re-observe
   canonical `develop` through Native. No Git operation runs as root.
2. Prepare and verify the maintenance original without effect. Enroll only the
   fixed action under the current SOURCE owner. Do not use the generic host
   carrier as evidence of enrollment or fabricate a normal release witness.
3. Under the existing source-owner lock, compare the exact predecessor and
   freshly verify the candidate source. Retain intent before replacement and
   verify the destination and same-original receipt afterward. A retry
   observes the exact original, or the protected successor intent proving
   that exact maintenance pointer was selected before supersession. An
   unrelated matching commit does not prove execution. Release notices and
   normal refresh approvals or intents take priority. Recheck expiry,
   enrollment and source after the Native observation and before replacement.
4. Verify Native's selected-source read through its enrolled peer. Fresh
   issue admission still needs its ordinary independently approved plan and
   stage policies. Source repair itself does not unblock retained originals.
   Verify reviewed publication, deployment, claim release and automatic
   pickup of a different issue independently.

Qualification must exercise a changed predecessor, a moved Git ref, wrong
scope or owner binding, a lost reply and same-original recovery. It must
also verify the initial-approval read path with the repaired source
selection and that regular release-driven refresh remains unchanged.
Offline tests and a detached proposal do not authorize or prove a live
maintenance operation.

## Implementation and commissioning boundary

`bind_source_maintenance` returns two no-argument ports, verify and apply.
The site binds the exact approval file and independent digest once. Its
protected record binds project, installation, release, operation,
predecessor, source, bundle digest, exact first-source original digest and
expiry. That original may name an earlier installation; its canonical
selection and protected digest must still match the approved lineage. A maintenance pointer is a
distinct record type: Native checks its exact bundle digest before intake.
The first-bootstrap original and the normal publication journal are neither
overwritten nor reported as maintenance receipts.

The Source launcher accepts an optional, independently pinned
`--maintenance-enrollment` and `--maintenance-enrollment-sha256`. No flags
means no maintenance. The protected envelope pins the Source profile,
installation, release, project/repository, action, approval file and digest,
and a separate protected journal. Use `action: verify` first. `action: apply`
requires a separately pinned envelope for the same approval; it repeats
verification before mutation. The existing launcher `--check` is still only
a configuration check. The real operation runs only from the verified
Source service identity after listener confirmation, and a held operation
does not disable the ordinary Source owner. An invalid optional enrollment
also leaves the normal Source owner running; a configuration check reports
the error instead of certifying the enrollment.

Maintenance and the approved Native publication-only release share the
enrolled Native event directory inode as their lock. Maintenance takes it
exclusively; release holds it in shared mode from immutable release intent
through Authority readback and the durable notice. If another writer holds
the lock, Native leaves the exact settlement pending. An intent without a
notice blocks maintenance and remains available for same-original release
reconciliation. Cancellation, including process task shutdown, retains the lock until a
started bounded worker returns. The worker owns no cancellable task. The normal observer never treats the intent as a release notice.
After a real normal release, use the release-driven refresh path; the
pre-first-publication repair does not remove or retire release evidence. Qualify that Source and Native are using the same enrolled directory
and current package before enabling the repair; a path alone is not proof.

Before live enrollment, stage the verified bundle and source record through
existing owner custody so Native can observe them. The adapter does not stage
or export a bundle. No absence of a readback, successful offline test, or
generic carrier receipt authorizes selection.
