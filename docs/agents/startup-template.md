# Environment startup and delegation template

Verify the selected environment's reviewed bundle, including the installed
policy version, manifest, SHA-256 and source revision. Compare with the
[source policy](uif-worker-policy.md) and apply the
[policy reconciliation](policy-adoption.md). Verify source and installation
independently.

For an authorized pointer update, run the
[installer](../../tools/agents/install_policy_bundle.py) from the exact clean
reviewed checkout as the startup file owner. Supply the absolute paths to
`--bundle` and `--startup`, the full reviewed `--source-commit` and the current
file digest as `--expected-preimage-sha256`. Review the dry-run output and
apply through the same command with `--apply` once the change is authorized.
Read back the resulting startup pointer and verify source, digest, profile
and actual instruction discovery in the consuming environment. Preserve
immutable installations. A pointer update alone establishes no runtime
readiness.

Complete the applicable fields from current evidence. Supply only relevant
context and accessible references, keeping secrets and private material in
their original custody.

| Field | What to verify |
| --- | --- |
| Role | UIF, ANQR, OffMenu, CircularQuay, CIX or the assigned Cloud infrastructure role and its actual profile |
| Instructions | Installed policy, readable source, version and digest, profile, capability inventory, memory rules, project AGENTS.md, nested instructions and applicable skills |
| Intake | Native Linear workspace, project, immutable issue UUID, link, outcome, dependencies and acceptance criteria |
| Portfolio observation | Native workspace and project identity, authorized component and Sentry bindings, coverage freshness, delivery eligibility and current restrictions |
| Source | Repository, accepted baseline, branch, exact commit/tree, owned paths and retained local work |
| Authority | Current owner, disjoint scope, exclusions, holds, permissions, integration writer and publisher |
| Environment | Actual executor, supported tools, account scope, relevant white-room checks, available entitlement and shared resource limits |
| Recovery | Original operation IDs, accepted results, pending or uncertain effects, custody references and first unaccepted stage |
| Result | Focused checks, exact evidence, limitations and next action on the existing issue |

Native Linear is the sole live intake. For UIF use only the active verified
enrollment for new intake. Preserve historical identities for custody and
reconcile uncertain original effects before retry. Verify ownership again
before mutation. Keep project-specific pauses in force. Continue unaffected work
when a needed capability is unavailable. Keep Cloud infrastructure outside
the five-product delivery matrix.

## Source-only startup

For a generic isolated checkout with no installed policy, no live profile
and no inherited credentials, the executor must verify the selected
repository and its exact revision/tree before any operation. Use only the
source instructions below; do not assume a configured host, grants, publisher
rights or service activation.

| Field | What to verify |
| --- | --- |
| Repository | The exact remote and branch or reference (e.g. `maldous/uif` on `develop`) |
| Revision / tree | The pinned commit SHA or tag that defines the checkout; record the digest |
| Source instructions | The project's AGENTS.md and any nested instructions; read-only, no modification |
| Toolchain | The minimal toolchain required (e.g. `python` from the project's `pyproject.toml`); dependency lockfile if present |
| Dependency lock | The resolved dependency manifest (e.g. `pyproject.toml` `requires-python` and any `uv.lock` / `requirements.txt`); report if unavailable |
| Report unavailable checks | If any field cannot be verified (no network, no lockfile, no manifest), record `report-unknown` with the exact missing item and preserve the record; do not infer or substitute |

A source-only checkout is distinguished from a configured host by the absence of
any installed policy, live profile, publisher grant or service activation. The
executor works from the bare source tree only; no credentials, grants or
entitlements are inherited. If a capability is unavailable, report it as
`report-unknown` and continue unaffected work, keeping project roles intact.

## Collaborative subtask creation

Where delegation is authorized, keep the task bounded and pass the verified
fields above. The receiver checks access, source, policy version and digest,
scope, original operations and applicable holds. Record actual acknowledgment.
A local path alone does not transfer files, permission or ownership.

For Foo-local Codex work, choose the least costly supported model and effort
suitable for the task within current instructions. Preserve existing sessions.
Record requested settings separately from effective settings shown in the
product receipt. Mark unreported settings unverified. Do not start a session
solely to prove a preference. Verify the exact result before integration and
assess actual findings. Apply binding repository controls and verify trusted
checks, review-thread disposition and publication rights.

The installer replaces repeated, byte-identical generated startup sections for the same bundle parent and policy. It retains locally edited text, other policy versions and unrelated instructions. The complete prior file remains in the preimage backup. Check the resulting instructions and retained holds after adoption.
