# Assemble a standard Codex rollout candidate

Use the [general delivery continuation guide](../agents/delivery-continuation.md)
to resume from the last verified source or original receipt. This is a
stock App Server, ordinary read-only route. It does not qualify assessments,
review, publishing or unattended delivery.

## Build only in the release owner's custody

The [pinned assembler](../../tools/delivery/assemble_stock_codex_target.py)
is a reproducible profile for the exact predecessor, renderer, UIF wheel and
WebSocket wheel recorded in its source. It is not a generic repinning tool.
A different predecessor or wheel is a different candidate; retain its actual
pins and review the corresponding source instead of relabelling these bytes.

Use the current required branch base for repository work. For this historical
assembly profile, separately verify that the Python modules resolved by the
assembler are the exact reviewed renderer and helper source. A recorded
renderer commit in the candidate receipt does not verify imported code.
Obtain the predecessor's accepted upgrade original, archive, selector and
drop-in from its installer-readable owner custody; a digest by itself is not
a locator.

Complete the [unfilled owner template](../examples/managed_codex_owner.py)
only in the existing protected owner workspace. The configured identity,
model, approved socket and included-only decision come from that existing
owner, not from this repository. Have the existing owner retain independent
SHA-256 pins for the completed owner module and exact authority and policy
inputs. The private pin record has exactly `owner_module_sha256`,
`authority_sha256` and `policy_sha256`. Never calculate the expected pins from
the inputs during verification or commit the filled template, pins record,
configuration, archives, credentials, or identity values.

After obtaining these existing inputs, run from the verified checkout with
no unrelated Python import overrides. Variable values below are existing
private owner references, not defaults:

```sh
(
  umask 077
  PYTHONPATH=src python -B tools/delivery/assemble_stock_codex_target.py \
    "$predecessor_directory" "$target_stage" "$uif_wheel" "$socket_wheel" \
    "$reviewed_owner_module" "$authority_record" "$provider_policy" \
    "$new_candidate_directory" --approved-pins "$retained_owner_pins"
)
```

The new candidate directory contains an archive, member map, selector,
drop-in and candidate digests. Report `detached_candidate_only` and keep
the private installer-readable locator with the existing owner handoff.
Nothing in the assembler originates an `UpgradeOriginal`, chooses a live
stage, transfers custody or authorizes installation. Use the existing
[protected install and readback workflow](../windmill/foo-installer-workflow.md#fix-forward-from-an-existing-normal-selection)
when the actual authorized operation is ready.

## Existing owner listener recipe

If the verified owner listener is not already provided, the rollout owner can
adapt this stock 0.171.0 system service example using the existing service
identity and that owner's protected home and authenticated Codex profile.
Replace every angle-bracketed value with the verified local setting. The
same owner must control the selected App Server and its private Unix
rendezvous; do not substitute a desktop bridge, new login, API key or paid
fallback. This example is not proof that a unit has been installed.

```ini
[Unit]
Description=Private stock Codex App Server for Stokowski
After=network.target

[Service]
Type=simple
User=<existing-service-user>
WorkingDirectory=<existing-protected-working-directory>
Environment=HOME=<existing-owner-home>
RuntimeDirectory=uif-stokowski-stock-codex
RuntimeDirectoryMode=0700
UMask=0077
ExecStart=<verified-stock-codex-binary> -c 'forced_login_method="chatgpt"' app-server --listen unix:///run/uif-stokowski-stock-codex/app.sock
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Verify the actual listener build, executable and owner-local socket custody.
On Linux the configured path is a rendezvous symlink to the private owner
socket; do not replace it by hand. On the same private connection,
initialize and read the configured ChatGPT identity and plan with
`account/read` and `refreshToken: false`. Do not print account identity or
credentials from the result. Confirm scope and keep normal startup, ordinary
read-only turn proof, and full delivery verification separate. For an
uncertain turn, reconcile the original instead of resubmitting. Retain the
prior accepted selection and see the
[archive and recovery evidence labels](../windmill/foo-installer-workflow.md#verify-archive-pins-and-recovery-evidence).

## Offline checks

From the repository root, run these synthetic delivery fixtures without any
owner values or App Server:

```sh
(
  umask 022
  for test in test_assemble_stock_codex_target.py \
              test_render_detached_normal_stage.py \
              test_stage_commissioned_normal_runtime.py \
              test_render_normal_upgrade_receiver.py test_normal_upgrade.py; do
    PYTHONPATH=src python -B -m unittest discover -s tests/delivery -p "$test" -q || exit
  done
)
```

The fixtures prove byte pinning, archive parsing and forward recovery logic,
not the rollout owner's actual private inputs or a production rollback.
