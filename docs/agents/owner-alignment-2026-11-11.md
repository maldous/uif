# Owner-driven operating-guidance alignment

Observed 2026-11-11 after the policy 1.2.1 rollout. This is a revision-scoped
source checkpoint, not a live work queue, an agent assignment or a runtime
readiness claim. Revalidate current branches, owners and operation receipts.
Preserve the earlier [adoption checkpoint](adoption-2026-11-11.md) as historical
evidence; its pending 1.1 candidates are not the later accepted source status.

## Verified source baseline

The following selected branches carried identical policy 1.2.1 bytes and matching
repository manifests when inspected:

| Project | Selected source | Accepted revision |
| --- | --- | --- |
| UIF | `develop`, PR 30 | `73e0b25f4e5604aa23208baba442541e43cd7326` |
| ANQR | `develop`, PR 6 | `2f7a1cb8957c97ac5bbe6edeefc474a7f1e0cc00` |
| OffMenu | `develop`, PR 220 | `349dbf9ff37d5bf9de15695d70391234b0f6f8ee` |
| CIX product | `develop`, PR 10 | `92610987853632dec8736b0cd9e5791da0e033c4` |
| Circular Quay | PR 1, `feature/initial-implementation` | `6c0315e49fdd5f907dc3e4a95a353b75d42023e1` |

Policy 1.2.1 SHA-256:
`979d77a79dd19b1dc4604463bcee7b9b34ebfe6109c39cb20e6ed9bd55381052`.
Circular Quay PR 1 was open and unmerged. Its empty `develop` initialization
tree did not supply bootstrap guidance. CIX operations remained separate
from the CIX product review.

## Later policy observations

Versions 1.2.2 and 1.2.3 distinguished project ownership from shared
infrastructure responsibilities. The observations covered scoped use of
available tools, economical settings, independent products and separate
evidence of publication, acknowledgment and execution. The reports did
not establish adoption in other environments.

The existing product owners supplied these bounded observations; this update
reconciles their reports without repeating their audits:

| Product | Owner-reported source | Evidence and remaining limit |
| --- | --- | --- |
| CIX product | develop `12a62a4c7f94d43848e32aa7cf6352f7fbe37d99` | Local build-input/manifests and dry build inspected; no required UIF dependency found. Compilation, provider loading and runtime untested; operations custody remains separate. |
| ANQR | develop `23c875e7870b5512133440c0e583e75f47163072` | Source/test imports are local or Node built-ins. No emitted build/start/deploy route; adapters remain synthetic. |
| Circular Quay | reviewed candidate `103d4271cb006b3fb52a949ea815ff057f3dc9b0` | The static inspection identified a Windmill integration and four passages needing clarification about optional use. Runtime behavior was untested. |
| OffMenu | baseline `349dbf9ff37d5bf9de15695d70391234b0f6f8ee` | CLI and imports worked without UIF. 36 core tests passed and 12 optional integration tests skipped. Web and deployed behavior remained unverified. The report identified a shared packaging dependency. |

The reports did not establish that UIF could run independently of all
products, that all five projects had adopted the policy or that any product
had completed its runtime acceptance checks. The dated references preserve
the scope of the inspections. Current work uses the selected project's
accepted source and existing owner.
