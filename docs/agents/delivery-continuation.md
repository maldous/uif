# Delivery continuation

Use this guide for any requirement, issue, commit, release or recovery.
It is tool- and project-neutral. Apply the relevant local instructions and
existing authorization; the guide adds no approval or deployment condition.

## Start from the intended outcome

1. State the required end result and the evidence that will prove it. Include
   live or downstream behavior only when the request calls for it.
2. Map what remains from current source and original receipts. Identify the
   exact target, owner and scope, and reusable verified work. For a source
   change, use the current required base; preserve existing work and verify
   ancestry again before committing.
3. Assign independent work in parallel where useful. Keep one writer per
   shared resource. Give each handoff the exact scope, expected evidence
   and source or artifact locator, not just a general task title.

## Decide the next action from evidence

| Last verified state | Next action |
| --- | --- |
| Requirement identified; no verified implementation | Build the smallest complete change, run relevant tests, and prepare it for integration. Do not stop at a proposal if implementation is authorized. |
| Change reviewed or tests passed | Integrate the exact reviewed revision if authorized; build the required package from that revision and retain its digest and usable locator. Source success is not production success. |
| Artifact missing or pin mismatched | Reconcile the expected original and its custody. Recover exact bytes if available. Otherwise preserve the original, qualify a replacement from accepted source, and continue unrelated work. Never repin untrusted bytes to make a check pass. |
| Target staged but not active | Verify the target and predecessor against retained evidence, then use the existing authorized selection or deployment action. Do not invent an alternative route because the supported action is unavailable. |
| Action implemented but no verified runtime invocation | Read the current handoff and reconcile the original once. If it has no callable owner binding, record missing runtime wiring, not missing approval or incomplete source. Under the existing scope, restore the binding and record its invocation locator and live readback; do not repeat discovery without new evidence. Continue independent work. |
| Effect committed but runtime or consumer has not applied it | Keep the durable receipt, perform the applicable supported activation or readback, and verify the exact revision at the actual consumer. Do not reinstall just to obtain another receipt. |
| Runtime active but intended behavior unverified | Exercise the required representative workflow and verify its outputs, downstream effects and unattended continuation where required. An active process and a successful diagnostic are narrower claims. |
| Submission or outcome uncertain | Resolve the same original in the system that owns it. Do not replay an ambiguous effect. Keep helping on independent parts; escalate only the precise unresolved dependency or permission. |
| Required outcome verified | Record the evidence and how to repeat or recover it. Move non-blocking edge cases to follow-up; do not keep the requested work open for unrelated improvements. |

For Foo, [extract recovery evidence from the owning systems](ordinary-issue-pickup.md#extracting-foo-recovery-evidence)
before classifying a missing input. Use the local runbook for exact commands
and receipt formats. Inspecting
rollback inputs, testing recovery offline, and actually restoring a previous
release are different results; claim only what was exercised.

## Leave a handoff another agent can execute

Record the outcome and acceptance checks, latest exact verified state, current
source, artifact pins **and usable locators**, current owner, original operation
and receipt, next concrete action, and any exact missing input.
For a wait, record what new evidence will reopen the step and how it will be
checked. Keep credentials out of notes and artifacts. Update instructions
when a real execution gap is discovered, not to add administrative steps.
