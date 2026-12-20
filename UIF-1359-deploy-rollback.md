# UIF-1359 · Foo native Stokowski deployment manifest

Prepared only. The owner is deciding whether to retire commissioned write authorization. Fresh processing has no activation approval from this work. The earlier native workflow and test receipt remain in this worktree.

| Item | Proposed production setting |
|---|---|
| Scheduler | One existing `stokowski-foo.service`, running as `user`. The separate Codex app-server socket is not a scheduler. No Morgan or Cloudflare authority, startup hook, dispatcher or settlement client in the proposed scheduler. |
| Package | Build a versioned production package from baseline `414fd1d9ecfa880f5efffa2fcdc4e4fe1c3c4892`. Its installed launcher is `/opt/uif-stokowski/uif1313-normal-uif1348-414fd1d9/launch.py` (SHA-256 `62d99115e4c46a228ce88d7ad82a2068847bee47371eb022e3d45ed01ead7365`). This existing artifact still installs the authority hooks. A revised production launcher has not been built or qualified. Never point the service at the isolated checkout. |
| Entry and credentials | Production launcher retains inherited `StandardInput=file:/etc/offmenu-stokowski-current/credentials/linear-api-key`, consumes it once, reopens stdin on /dev/null, binds the tracker key only in controller memory, and strips LINEAR_API_KEY and CREDENTIALS_DIRECTORY from agent environments. Retained reference implementation is `native-core-20261113-a1/uif249-readable-native-inputs-20261114/launch.original.py` (SHA-256 `53e060a1e8bd41aab82891ce7ee65cffc3b1839775d49b3442971b26f5ca9ab8`). |
| Runtime | Retained production Python 3.12 environment `/opt/offmenu-stokowski-current/venv/bin/python -I -B`; retain native core `/opt/uif-stokowski/native-core-20261113-a1/python` and its packaged dependencies. Keep the established package paths and installed prompt assets. Pinned Codex binary is `/opt/uif-stokowski/releases/819ac713063e8f6eb581efaeca182cf718b91aaa/bin/codex`. |
| Workflow | Preserve six roster entries from the installed package’s `workflow/workflow.yaml` (SHA-256 `ec8871ff1bfcc2fa172b3ed01fe72434a561ec52ad4e1e4241e07d7d0f649b24`). Use the prepared active-project settings in `config/stokowski-native-codex.yaml` for OffMenu and UIF. Copy CIX, CQ, ANQR and Cloud entries unchanged with paused=true. Keep one shared agent.max_concurrent_agents=64. Stock pause still permits polling and startup cleanup. The tested two-entry fixture does not qualify six-entry startup with zero paused-project side effects. |
| Custody and controls | Retain the existing workflow-relative ledger, each project’s workspace root, saved attempts, settlement files, OS identity, filesystem permissions, GitHub credentials, branch protections and repository review rules. Keep UIF-1327 and UIF-1337 original report-unknown settlements in place. Keep service sandbox and spend controls. Native review has not been shown equivalent to the commissioned sole publisher. |

## Runner inventory

Only Codex appears in the candidate’s runner fields. The retained runner switch accepts codex and claude. Provider status below follows that installed switch and the repository’s provider-readiness inventory.

| Binding | Native support and rollout setting |
|---|---|
| Codex, gpt-6.2-sol | Native CLI runner. Included-account entitlement and paid fallback exclusion for the final production launcher remain unverified. The App Server protocol would require a thin adapter. |
| Claude Code | Native agent runner exists. Entitlement and spend behavior unverified. Disabled. |
| OpenAI Responses, OpenCode/Groq, OpenCode/OpenRouter, Antigravity, Gemini/Vertex, Anthropic Messages, Copilot CLI | Each needs its own qualified model binding or thin adapter. None is selected. |
| Workers AI | Requires an adapter. Excluded from this rollout. |
| Other catalogued APIs, gateways and local runtimes | No native route in the retained switch. Unverified and disabled. |

No automatic provider substitution or paid fallback. See `docs/operations/stokowski-provider-readiness.md` for the individual reference bindings.

## Deployment and rollback scope

1. For an owner-directed rollout, stage the versioned production launcher, six-entry workflow and dependencies together. Preserve the effective unit/drop-ins, selector target, prior package and workflow, and the existing ledger path. Switching workflow directories without binding the same ledger would split custody.
2. Switch only the original service under the owner's single-writer coordination. Preserve the disabled recovery timer. The local manifest supplies no executable activation instruction or new runtime check.
3. To roll back, quiesce the same service, reconcile any in-flight original using its existing workspace and ledger, restore the captured package selector, workflow and drop-ins, and return the service to its prior operational state. The previous 414fd1d9 installation failed activation. Restoring its files does not establish a healthy running scheduler. Preserve new receipts and held work across rollback; never reset, replay or copy an old ledger over them.

Evidence is recorded in `UIF-1359-native-codex-receipt.md`. The owner separately verified authenticated no-dispatch discovery on the installed six-entry workflow. Neither that result nor isolated two-project completion establishes a successful production dispatch, independent publication or rollback.
