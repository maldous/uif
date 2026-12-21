# Minimum Evidence Handoff Between UIF Delivery Stages

| Stage               | Minimum Issue                                                                      | Immutable Source                                                                 | Ownership                              | Tool Access                              | Acceptance                                    | Receipt (next stage)                                                                 |
|---------------------|------------------------------------------------------------------------------------|----------------------------------------------------------------------------------|----------------------------------------|------------------------------------------|-----------------------------------------------|---------------------------------------------------------------------------------------|
| **Intake**          | Linear issue UUID (e.g., `UIF-1234`) – `Ready` status                            | Accepted baseline commit/tree on `develop` (immutable hash)                     | Issue assignee / UIF team              | Isolated editor access (sandboxed worktree) | Issue scope, dependencies, holds validated    | Passes to **Implementation** with issue acceptance and source baseline                |
| **Implementation**  | Same Linear issue, now on a feature branch off the baseline commit                | Feature‑branch commit (full tree, no dangling refs)                              | Executor (developer)                   | Isolated editor access (sandboxed worktree) | Code complete, unit‑test passed, lint OK      | Passes to **Verification** with artifact digest and check results                    |
| **Verification**    | Linear issue reference, status `In Review` or `Needs Change`                      | Verified commit/tree that passed all required checks (CI digest)                | Verification owner (e.g., CI owner)    | Trusted publisher access (CI system, test runner) | All acceptance checks green, no failing tests | Passes to **Publication** with passing‑check receipt and digest                      |
| **Publication**     | Linear issue reference, `In Review` → `Done` transition                           | Merged/release commit or immutable tag (GitHub `develop` head, `main` tag, or wheel) | Publisher (trusted UIF publisher)      | Trusted publisher access (GitHub release, tag publish, private wheel) | Publication checks passed (GitGuardian, zero‑approval merge) | Passes to **Settlement** with publication receipt and destination reference          |
| **Settlement**      | Linear issue closed or resolved, final outcome recorded                           | Final state snapshot (issue closure, settled receipt)                           | Original issue owner                   | Both isolated editor and trusted publisher as needed for reconciliation | Issue resolved, all outstanding holds cleared, settlement receipt | Closes the loop; unknown outcomes are recorded with original owner for reconciliation |

**Links**

- [Delivery continuation](../agents/delivery-continuation.md)
- [UIF environment alignment SKILL](../../.agents/skills/uif-environment-alignment/SKILL.md)

**Access distinction**

- **Isolated editor access** – sandboxed worktree, no broad repository or publication permissions; used for intake and implementation.
- **Trusted publisher access** – GitHub release/tag push, private wheel publishing, CI with appropriate grants; used for verification, publication, and settlement reconciliation.

**Unknown outcomes**

- Any stage where the outcome cannot be determined must be recorded with the original issue owner (Linear assignee) for reconciliation; the record stays in the issue and its private receipts, not in a cross‑project tracker.

*No new approval, system change, or claim about measured performance is implied or created.*
