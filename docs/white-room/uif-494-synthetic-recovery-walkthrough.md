# UIF-494 synthetic recovery walkthrough

**Scenario**: UIF-494-FRESH-ARTIFACT-01, a single CLI run, two scripted
perspectives, one local synthetic artifact, no concurrent workload. Prepared
and exercised offline on 22 November 2026 via an isolated Foo checkout.
This is functional journey evidence, not a product UAT sign-off.

- Nominal novice perspective: UAT-001 Alex Example (en-AU).
- Nominal reviewer perspective: UAT-005 Sam Example (en-GB).
- Tested source commit: 24db02f31339af8c154f20058f45eb3196815df3.
- Tested tree: 69d7b2079212c53f1ba6a7cbd6371485c5e4c00e.
- Fresh full clone from the local source candidate, no object alternates; a
  clean HOME and checkout, with exact commit/tree and clean fsck.
- The artifact was a non-executable text file named demo-release.bin.
  The provenance reference used example.invalid; no remote lookup,
  provider credential, service, real binary, or installation was used.

| Step | Actor perspective | Expected | Actual | Meaning |
|---|---|---|---|---|
| Validate exact Git source and compare an independently digested test file | Novice | Exit 0 and identity matched | Exit 0, identity-matched, no errors | Supplied source and artifact identities agree. |
| Remove artifact bytes without changing Git or evidence | Reviewer | Exit 1 and a specific artifact blocker | Exit 1, external artifact not readable as a contained, non-symlink file | Git source alone does not establish artifact availability. |
| Restore bytes, then supply a missing evidence path | Reviewer | Exit 1 and a specific evidence blocker | Exit 1, missing or unsupported provenance schema | Bytes alone do not establish the evidence contract. |

All three results left provenance authenticity, rebuild/install verification,
and deployment authorization false. The CLI reported identity matching
separately from deployment authorization. No downstream consumer interpretation
was tested. Exit status plus
JSON gave a machine-readable outcome, but no actual reader was observed;
human comprehension, phrasing, translations, assistive technology and device
coverage remain untested. The missing-artifact diagnostic groups missing,
unreadable and non-contained files and therefore does not distinguish
specific operator recovery steps. The evidence diagnostic similarly groups
missing and unsupported schemas. Record that as a usability question
rather than changing the verifier in this walkthrough.

## Reproduction

In a pristine private clone of the precise source above, read
[the verifier procedure](release-artifact-identity.md). Create a local
plain-text artifact with owner read/write permissions and no execute bits,
record its SHA-256 in the synthetic provenance schema together with the exact
commit/tree and credential-free example.invalid reference, and run the
verifier. Do not fetch the reference. Repeat once with the file absent and
once with the evidence path absent. Abort if any step asks for credentials,
executes the artifact, touches a real installed or production target, or fails
to distinguish a blocked result. Record status, reason, and exit code; retain
the scenario outcome, not the temporary material. Do not activate a runtime.

Remaining full UIF-494 acceptance includes observed operator/reviewer
comprehension, independent candidate review, localized/accessibility surfaces,
contention and workload qualifications. The reviewed local verifier is not
shown installed or part of a released UIF version.
