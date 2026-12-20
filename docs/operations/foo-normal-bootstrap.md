# Normal bootstrap and independent UIF cap prefix

`stage_foo_uif_cap.py` and `apply_foo_normal_release.py` implement the independent
configuration prefix before the physical normal-delivery edition. The current
supported mode is **cap-only**. It is not an authority/Control installer and cannot
resume a project, request inference, admit a claim or submit arbitrary commands.

The prefix contains exactly the current protected workflow, launcher and selector.
The workflow gains only `max_concurrent:1` in the UIF project. Global capacity,
other projects, both workflow declarations and all other settings stay byte-bound
to the predecessor. The launcher changes only its explicit workflow digest; the
selector changes only its launcher digest. Exact rollback bytes and POSIX/ACL
metadata accompany all three effects. Private credentials and owner packets are
not inputs to this prefix.

```sh
python3 tools/delivery/stage_foo_uif_cap.py --output /private/new-cap-prefix
python3 tools/delivery/apply_foo_normal_release.py --action preflight \
  --bundle /private/new-cap-prefix --manifest-sha256 "$manifest_sha256" \
  --baseline /private/new-cap-prefix/baseline.json --baseline-sha256 "$baseline_sha256" \
  --operation-id "$original_operation"
```

Preflight is read-only and verifies current protected source/payload pairings,
actual paused holds, zero real pool reservations and tracked tasks, plus unchanged
Control and authority processes. `stage_foo_uif_cap.py` refuses an already capped
or enabled predecessor. The shared Native helper remains an independently pinned
source dependency: SHA-256
`6bd16cce12da5eec8711d3e0a7e2e5de7f2d2a50936da816c56caf207ef674ab`.

After independent review, the sole host rollout writer installs the exact reviewed
normal helper and that exact Native helper as protected root-owned siblings. The
normal helper checks its sibling's bytes and custody before mutation. Use the
same manifest, baseline and original operation with `--action apply`. Only
`stokowski-foo.service` stops and restarts. Control and the local authority must
retain their observed PIDs/InvocationIDs. Source and metadata are rechecked after
stop and before replacement; any uncertain outcome retains the original phases.

Required postconditions are all six projects paused, identical retained-original
digests, actual reservations/tracked tasks zero, global cap64, UIF cap1 and the
same loaded workflow/owner wiring. The cap is observed through the actual Core
pool. No Studio write, unsupported cap API or hidden pause/resume is used.

`--action rollback` requires the same original's acknowledged apply stop. A live
successor must match its recorded start identity and exact selected postimages;
a stopped/partially written successor uses the original stop evidence. Rollback
restores all three exact predecessors, metadata and the uncapped paused state.
Repeated terminal observation revalidates selected bytes and runtime state rather
than repeating stop/start.

Root phase receipts live under the existing commissioned-normal custody at
`normal-bootstrap/<original>.<direction>.*`. Sanitized root-published readback uses
schema `uif.foo-normal-install-readback/1`, with separate apply/rollback records.
Use `--action status --direction apply` (or rollback) with the original pinned
inputs. Cap readback explicitly says `configuration_only:true` and
`runtime_source_commit:null`: it cannot satisfy a product code-deployment gate.

A full normal edition must separately join exact authority code/configuration,
Control/Native owner bindings, reviewer/publisher custody and terminal readiness.
It consumes the installed cap prefix as its next predecessor. This prefix does
not authorize broad privileged Native execution or manufacture that missing
coupled installation.

The physical normal bootstrap uses `tools/delivery/apply_foo_coupled_release.py`
with sibling `apply_foo_dynamic_release.py` (exact pinned dependency). It consumes
`coupled-manifest.json` and an independently pinned
`uif.foo-coupled-bootstrap-baseline/1` record. Both source files must be installed
under protected root-owned parents before a mutation. `preflight` performs no
writes; it requires root read access to the receiver envelope and authority
metadata and authenticates every declared socket against the current service PID
and UID. The operation ID is a fixed 64-character lowercase hexadecimal original.

```
python3 /protected/release/apply_foo_coupled_release.py \
  --bundle /staged/package --manifest-sha256 MANIFEST_SHA256 \
  --baseline /staged/baseline.for-coupled.json --baseline-sha256 BASELINE_SHA256 \
  --operation-id ORIGINAL_ID --action preflight
```

The release owner substitutes the independently reviewed paths and pins, then
uses the same command with `--action apply`. It stops Native, Control, Review,
and authority; verifies retained settlement/retry/ledger/authority originals;
installs only pinned changes; verifies selected source before starting anything;
and starts authority, Review, Control, then Native. Already identical protected
prerequisites retain their inode and modification time. Success requires the
exact effective service commands, authenticated sockets, protected source pins,
all six pauses, the UIF cap, zero occupied slots and unchanged originals.

`--action rollback` requires that same operation ID, manifest and baseline. It
supports a stopped or partially booted successor, and a live successor whose
recorded qualified identity is still current even when its HTTP readiness is
broken. Changed or unacknowledged sessions hold. Rollback restores recorded file
preimages and absence, never restores or resets SQLite, and refuses new normal
originals. Receipts live under the existing commissioned-normal
`coupled-release` journal; a missing sanitized public readback is reconciled from
the authenticated terminal without repeating service effects. A terminal reread
also verifies current service/source/original postconditions.

These bootstrap receipts identify a composite source closure and leave
`runtime_source_commit` null. They are not a future issue's canonical-merge
acceptance witness. The future release owner must deploy and independently
publish that issue's actual source, rollback preparedness and acceptance probe.
