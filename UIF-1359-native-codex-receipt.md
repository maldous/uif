# Foo native Codex candidate

The isolated checkout and freshly fetched develop both resolved to 414fd1d9ecfa880f5efffa2fcdc4e4fe1c3c4892. The required fast-forward merge reported already up to date. The previous six-file tracked diff retains SHA-256 acde34a2c0f37bfa35ddb1e1769c5491065ca097ed2b67f1ecb1520f2f220b59.

## Candidate inputs

- Candidate workflow: config/stokowski-native-codex.yaml (SHA-256 72bf1458ddcd62e2270d0186ca82c596f02016119342318b1c5ba64c1e8849be). Source is the installed 414fd1d9/workflow/workflow.yaml under /opt/uif-stokowski/uif1313-normal-uif1348-414fd1d9. It retains 64 shared slots, the complete assess/investigate/review/publish/gate/terminal configuration, workspace roots and pinned release prompt locations. Only UIF and OffMenu are included so startup cleanup and reads cannot reach the four paused projects. The source six-project workflow is untouched.
- UIF checkout uses its exact original after_create hook from native-core-20261113-a1/uif249-readable-native-inputs-20261114/workflow.original.yaml. Its delivery target is maldous/uif on develop. OffMenu retains its original delivery metadata. Repo/base bindings identify targets; authenticated publication remains the existing publisher's responsibility.
- Native module path: /opt/uif-stokowski/native-core-20261113-a1/python/stokowski. Retained orchestrator digest 610cbf97a5f36c9dd305cfe456245a9efc29625287b44211adbd5cea77c3511f. This is the installed retained implementation; an unmodified upstream commit was not established.
- Existing credential-preserving entry: /opt/uif-stokowski/native-core-20261113-a1/uif249-readable-native-inputs-20261114/launch.original.py, SHA-256 53e060a1e8bd41aab82891ce7ee65cffc3b1839775d49b3442971b26f5ca9ab8. It imports native core and invokes its CLI. The matching tested interpreter is /opt/offmenu-stokowski-current/venv/bin/python with -I -B. The release interpreter by itself under -I lacked httpx.
- The base stokowski-foo.service supplies StandardInput=file:/etc/offmenu-stokowski-current/credentials/linear-api-key. The inspected normal ExecStart override leaves this directive inherited. The retained launcher consumes and closes stdin and removes LINEAR_API_KEY and CREDENTIALS_DIRECTORY from the child environment. The synthetic credential test verified the controller sees its input and the child sees neither field. No credential file was opened. Bare python -m stokowski does not consume systemd stdin; its default agent_env propagates a resolved Linear key.
- Proposed workflow install location for the operational owner: /opt/uif-stokowski/native-core-20261113-a1/workflow.native-codex.yaml, as a sibling of the original workflow, to resolve the same native .stokowski/ledger.jsonl. Keep the release prompt files that the candidate references. The running configuration and service selection were not changed.

## Offline reproduction

Run from the isolated worktree on Foo.

```bash
c=/opt/uif-stokowski/native-core-20261113-a1
p=/opt/uif-stokowski/uif1313-normal-uif1348-414fd1d9
v=/opt/uif-stokowski/uif1313-normal-stock-codex-scope-2c81c1eb/venv/lib/python3.12/site-packages
box=(bwrap --ro-bind / / --dev /dev --proc /proc --tmpfs /run --tmpfs /tmp --unshare-net)
"${box[@]}" --chdir /tmp -- env -i PATH=/usr/bin:/bin /opt/offmenu-stokowski-current/venv/bin/python -I -B "$c/uif249-readable-native-inputs-20261114/launch.original.py" --dry-run "$PWD/config/stokowski-native-codex.yaml" <<<fixture-only
"${box[@]}" --chdir /tmp -- env -i PATH=/usr/bin:/bin LINEAR_API_KEY=fixture-only PYTHONPATH="$c/python:$c/web-deps:$v" "$p/venv/bin/python3.12" -B -m stokowski --dry-run "$PWD/config/stokowski-native-codex.yaml"
"${box[@]}" -- env PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$c/python:$c/web-deps:$v:tests/delivery" "$p/venv/bin/python3.12" -m unittest test_stock_native_codex_workflow
```

Both CLI runs reported Config valid, 64 slots and exactly two projects. Native dry-run also tried candidate reads for those two projects. DNS was unavailable inside the network namespace and no production call was made. The isolated regression passed. Both owners used native polling, dispatch, local claim suppression, settlement, terminal release and distinct next pickup. A missing publisher receipt kept each third issue held across a repeated poll and attempted settlement. Model completion and publisher readback were synthetic; live review, restart recovery of the legacy held jobs, checkout credentials, and publisher effects were not proved.

## Operational limits

The native runner constructs codex exec --ignore-user-config --ephemeral and reads its JSON output. It does not dial the App Server socket. Native CLI execution needs no extra model adapter. Requiring that specific socket needs a model-only adapter at stokowski.runner.run_codex_turn; the repository's StockCodexBinding already implements its authenticated Unix RPC protocol. Its current dispatch also expects a claim and journal, so it is not directly interchangeable with native run_codex_turn.

Native _publication_preflight, publication intent persistence and canonical terminal readback remain essential. The installed overlay separately installs guarded tracker/source/publisher sinks, including sole-publisher handoff and original-result settlement. A direct launch omits those overlay call sites. Equivalence for existing external custody, including UIF-1327 and UIF-1337, was not established. The candidate is validated for isolated native operation; this receipt does not establish that shared-effect production activation is safe.

## Follow-up verification

The retained CLI selects dry_run() before run_orchestrator(). For each configured project it constructs LinearClient with project.resolved_api_key(), which the retained original launcher binds to its stdin value. LinearClient sends that value as the Authorization header. Dry-run paginates the candidate query, closes the client, and starts no worker. A local HTTP fixture in an externally disconnected namespace saw exactly two authenticated candidate queries, one per configured slug, no mutation, and no credential in captured output. Real Foo-to-Linear authorization and reachability have not been exercised. A failed candidate query is caught by dry-run, so require a candidate count for each project, not just exit code zero or “Config valid”.

Redacted validation invocation for the operational owner, under the existing unit identity and inherited StandardInput, using the proposed workflow location given above:

```text
/opt/offmenu-stokowski-current/venv/bin/python -I -B /opt/uif-stokowski/native-core-20261113-a1/uif249-readable-native-inputs-20261114/launch.original.py --dry-run /opt/uif-stokowski/native-core-20261113-a1/workflow.native-codex.yaml
```

The native publish contract revalidates issue/run/candidate, current human context, independently accepted review and recorded intent; Git publication needs canonical destination readback before terminal completion. Investigate and independent-review use plan/read-only Codex sandbox. Publish inherits workspace-write. The commissioned install_sinks additionally fences tracker comments and uploads, refuses issue state updates and label mutations, seals external source candidates, and requires the sole publisher's matching handoff and outcome. These are different enforcement points. Neither plan mode nor withholding Git credentials disables controller-side Linear writes. No verified native configuration supplied equivalent write authority for fresh end-to-end work; leave the sole publisher in custody and use dry-run for candidate discovery alone.

UIF-1327 and UIF-1337 both showed Todo and no labels. The two and four visible Linear comments respectively contained no native tracking markers. The configured workspace roots do contain their exact native settlement.json records. Read-only field inspection found matching issue UUIDs, investigate run 1, succeeded worker, phase report-unknown, report_posted false, session ID present, and no expected report body or post disposition. File digests:
- UIF-1327: 9316d862e4659f2b222076c7c1b1f9492f72efb6d4e203a2fe93cdf39c79088b.
- UIF-1337: e3e059c1d6ca80dfeb0d6a8190c2ed9b50d525e5c650f3d47993b1b39339ea08.

The retained orchestrator's _resolve_current_state checks the local settlement before choosing a fresh entry, reconstructs the original as settling/claimed, and calls _resume_settlement. A report-unknown record without an expected report body stays held before any report lookup or model start. The cold recovery fixture used the observed IDs and record shapes in temporary workspaces. It verified restored session identity and rejection by eligibility and dispatch on both issues. This protects against fresh dispatch for these retained records; it does not independently accept an author result, settle or release an old external claim, or prove an in-service restart.

Three isolated tests passed, including authenticated synthetic HTTP candidate reads, cold recovery and two-project release/refill. From the worktree repeat the unittest command above with both modules: test_stock_native_codex_workflow test_stock_native_tracker_dry_run. Candidate workflow digest remains 72bf1458ddcd62e2270d0186ca82c596f02016119342318b1c5ba64c1e8849be.
