# Standalone native terminal settlement

`install_native_terminal_settlement` in
`src/uif/stokowski_native_terminal_settlement.py` is an explicit source adapter
for a newly authorized standalone Core edition. It handles a full Git publisher's
existing worker settlement after its report is independently visible. It does
not install a writer or change any existing receiver's permissions.

The ordinary release carries the optional owner port through
`FooDeliveryPorts.terminal` and `MixedRoutingRelease.native_terminal_port`.
`bind_mixed_routing` mounts the adapter in the selected managed UIF edition,
using Core's supported resolver. A selected edition without an owner port
returns an explicit held settlement before creating an intent or submitting an
effect. An unselected legacy release keeps its prior path.

The owner supplies a `ProtectedNativeTerminalPort` and Core's supported
`stokowski.config._resolve_linear_state_name` resolver. The port must own the
whole serialized, fenced effect boundary and independently authenticate the
outcome of the exact original operation. A normal Linear `issueUpdate` after a
separate state read does not implement this contract. Neither a typed callback
nor a configured credential proves that the contract is installed or qualified.

The adapter requires canonical accepted full Git publication, a current merged
GitHub observation, the exact posted report body and comment identity, matching
issue scope and current issue-task custody. It persists its original in the
existing settlement before submission. That original binds project, immutable
issue, run, scope, repository/candidate, publication operation/record, report and
exact configured terminal target. For the parsed `linear_state: terminal` key,
Core's scalar resolver returns the literal key. The adapter follows Core's
terminal transition contract: the primary name is the first entry of the
owner's ordered `linear_states.terminal` configuration; remaining names are
recognized terminal outcomes. It requires that scoped configuration and
`terminal_linear_states()` agree, and rejects empty, duplicate or conflicting
mappings. It never selects a convenient terminal from an unordered set.

After submission, only independent original receipt and fresh publication,
report and tracker observations can establish completion. A missing response,
crash before submission, cancellation or missing original receipt remains
unknown. Later ticks read the same original without resubmission. A refused
original stays refused even if somebody later changes Linear to Done. A factual
terminal state by itself establishes no native delivery receipt. Source
contributions cannot close the full original. The accepted completion is saved
before native retirement and slot release; workspaces and original evidence
remain available for recovery.

An already attempted predecessor settlement without this adapter's intent
continues through its predecessor reconciliation. This adapter neither replays
it nor turns that old refusal into a new operation. The existing
`_LinearClient.update_issue_state` refusal and authority
`linear_atomic_state_cas_unavailable` refusal remain unchanged.

At source preparation there is no enrolled live terminal owner port, no new
Linear mutation implementation and no runtime installation evidence. Remaining
owner work is to provide and qualify that effect/original-reader boundary for a
genuinely fresh standalone edition, then explicitly mount the adapter and verify
the original receipt, canonical publication, exact report and terminal tracker
readback through that installed edition. The authenticated original reader is
called again after fresh tracker, canonical publication and report reads; both
original responses must match the exact retained operation and outcome. A
changed or missing second destination receipt preserves custody. Retained UIF-1361/PR294 history proves
its earlier delivery, not this current owner binding.

Qualification uses
`tests/delivery/test_stokowski_native_terminal_settlement.py`. It covers normal
report recovery, persisted intent before submit, lost acknowledgement,
cancellation, refusals, mismatched originals, replaced report identity, partial
publication, custody/scope changes, exact terminal mapping and saved completion
recovery. With the retained native Core fixture available it also exercises
Core's real `_observe_terminal` retirement and slot release. The normal ordinary
release installer is also exercised with a qualified port, an absent port and
an unselected legacy release; the terminal adapter itself is not mocked. These are offline
qualification results; they do not prove live Linear closure.
