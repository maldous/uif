# Delivery continuation

Read the [operating limits](../operations/business-as-usual.md) and the
owning project's instructions. Use the current Linear issue to confirm scope,
ownership, holds and acceptance. Keep one writer per shared resource. Preserve
uncommitted work and private evidence in their original locations.

1. Identify the requested outcome, destination and last verified result.
   For each outcome, identify the check that would demonstrate success.
   Compare the evidence with those checks and list the work still needed,
   its dependencies and its owner. Run independent work in parallel within
   the project's existing permissions and available capacity.
   Match previous checks to the actual commit, tree, artifacts and scope.
   Reuse valid results. If the base moved, check ancestry and review the
   effect of the change before continuing.
   At fresh pickup, compare the worktree base with the remote develop commit.
   If fetch fails or the base changes, preserve the original work
   and reconcile it before retrying.

   For each requested outcome, compare it against the destination evidence:
   - Verify the outcome maps to the expected destination (e.g., GitHub develop,
     main/tag, private wheel, installed software, instruction bundle, shared
     checks, private plugin).
   - Confirm the evidence (branch head, checks, PR merge, commit, parents,
     tree, digest, build receipt, version, manifest, source/target) matches
     what the outcome requires.
   - If the outcome is partially complete or the evidence differs, record the
     gap as a missing outcome on the Linear issue and preserve the original
     work and owner until the gap is resolved.
   - Only after all requested outcomes are satisfied at their destinations
     should settlement proceed; otherwise keep the issue open with the
     continuing owner and next concrete action.
2. Complete the authorized work and relevant checks. Record available
   feedback on the exact candidate. Self-review is sufficient. Use only the
   project's existing authorized route for integration or release.
   Fix only authorized defects; after fixing one, repeat the affected checks
   before continuing.
   When the parts are integrated, run the full set of applicable checks
   against that revision. Summarize results and outstanding work in the
   original issue and pull request. The owner stays responsible through
   handoff until each result is verified or explicitly transferred.
3. Verify each requested result at its destination. Read the merged revision
   from the repository, the artifact digest from its destination and the
   active revision from the actual consumer when applicable. Confirm any
   required Linear update independently. Before settlement, re-verify the
   corrected destination (e.g., branch head, PR merge, commit) and confirm
   that no authorized defect remains; if a correction was made in Linear,
   repeat the affected checks on the updated evidence.
   Preserve uncertain operations and explicit holds where results are unresolved.
4. When a reply is missing, consult the original operation and destination
   with the current owner. Preserve unknown outcomes and avoid duplicate
   submissions. Continue unrelated authorized work.
5. Leave the issue with the evidence, original receipt locator, remaining
   uncertainty and next concrete action. Keep credentials and private
   payloads out of public records.

## Reciprocal blockers and reopened work

Read both issues' current Linear states and blocking relations. If A and B
each block the other and both are open, hold both paths. A previous Done
receipt for B cannot clear A after B reopens. Continue unrelated eligible
work through native admission. If Linear refuses a reciprocal relation,
record that limitation and the actual edges observed.

Ask the current owner to correct any mistaken edge in Linear. If B no
longer depends on A, B can be reconsidered under the normal admission
checks. A still depends on B until current evidence shows B has completed
or the owner corrects that relation too. Recheck remaining blockers and
holds before proceeding.

The [read-only reconstruction](../../tools/white_room/remote_evidence.py)
reads a target and its direct blockers twice. Stable reciprocal relations
can be observed. A change during the reads makes the result inconclusive.
Neither result grants execution authority. The fixture exercises evidence
collection only. Linear supplies the relations and the native worker makes
the dispatch decision.

For examples, see [prior issue outcomes](ordinary-issue-pickup.md) and
[UIF publication destinations](../operations/uif-publication-destinations.md).
