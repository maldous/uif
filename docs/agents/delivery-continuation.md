# Delivery continuation

Read the [operating limits](../operations/business-as-usual.md) and the
owning project's instructions. Use the current Linear issue to confirm scope,
ownership, holds and acceptance. Keep one writer per shared resource. Preserve
uncommitted work and private evidence in their original locations.

1. Identify the requested outcome, destination and last verified result.
   Match previous checks to the actual commit, tree, artifacts and scope.
   Reuse valid results. If the base moved, check ancestry and review the
   effect of the change before continuing.
   At fresh pickup, compare the worktree base with the remote develop commit.
   If fetch fails or the base changes, preserve the original work
   and reconcile it before retrying.
2. Complete the authorized work and relevant checks. Record available
   feedback on the exact candidate. Self-review is sufficient. Use only the
   project's existing authorized route for integration or release.
3. Verify each requested result at its destination. Read the merged revision
   from the repository, the artifact digest from its destination and the
   active revision from the actual consumer when applicable. Confirm any
   required Linear update independently.
4. When a reply is missing, consult the original operation and destination
   with the current owner. Preserve unknown outcomes and avoid duplicate
   submissions. Continue unrelated authorized work.
5. Leave the issue with the evidence, original receipt locator, remaining
   uncertainty and next concrete action. Keep credentials and private
   payloads out of public records.

## Dependency cycles and stale Done evidence

### Unsafe cycle + stale Done → verified hold

When A depends on B and B depends on A (reciprocal dependency cycle), and one issue is reopened while the other retains an old Done receipt, the cycle must remain **held** with explicit current evidence on both directions. Observations from either direction must not confer execution permission.

**What agents and tools must observe:**

- **Both directions of the cycle** must be read in a single logical session. The `linear.issue` read returns `blockedBy` relations for both A and B. If A is reopened (status changes from `completed`/`canceled` to `started`/`unstarted`) while B still has an old Done receipt, the cycle remains active and both directions stay held.
- **Stale Done vs genuine current closure**: A `Done` receipt is stale when it was recorded before the reopen event. The `linear.issue` updatedAt timestamp and `statusType` field determine freshness. If the still-held direction has `statusType='completed'` with an `updatedAt` timestamp **before** the reopen event, that Done is stale and does not break the cycle. If the direction has current evidence (updatedAt after reopen, status `started`/`unstarted`), the cycle is held by that current evidence.
- **Upstream issue reporting**: Any unsupported cycle configuration (e.g., both directions `completed` with no reopen, or orphaned dependencies) must be reported explicitly as unsupported behavior. The agent must not silently grant execution authority.
- **Unrelated intake continues**: While the cycle is held, independent work not affected by the cycle proceeds. New issues may be picked up and dispatched. The cycle hold does not block the wider portfolio.
- **Release condition**: Release occurs only after the current owner on **at least one** direction provides evidence that breaks the cycle — e.g., the direction reopens with fresh closure, or the dependency relation is removed. The other direction must also be reconciled or explicitly released.

**Stale Done receipt detection:** An old `Done` receipt (statusType=`completed`) whose `updatedAt` predates the reopen event on the other issue is classified as stale. It does not authorize execution. The agent must read both directions' current Linear state and compare timestamps to determine staleness.

### Acceptance criteria for cycle+stale-Done handling

- [ ] Both unsafe paths stay held with explicit current evidence
- [ ] Unrelated intake continues without dependency on the cycle
- [ ] Release occurs only after current owner evidence breaks the cycle
- [ ] Stale Done vs genuine current closure is correctly distinguished
- [ ] Any unsupported upstream cycle configuration is reported explicitly
- [ ] Observations never confer execution permission

For examples, see [prior issue outcomes](ordinary-issue-pickup.md) and
[UIF publication destinations](../operations/uif-publication-destinations.md).
