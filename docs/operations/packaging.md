# Optional offline operations bundle

The operations listener uses a revision-specific ZIP sidecar for the standard UIF zipapp. Prepare both artifacts from the same clean, reviewed commit. Native Python extensions load from the installed sidecar's `site-packages` directory.

The lock targets CPython 3.12 on Linux x86_64 with glibc 2.34 or newer. It pins all resolved wheels, including native wheels for cffi, cryptography, pydantic-core and rpds-py. Review the entire resolution and regenerate the lock for a platform or dependency change. The offline build rejects source distributions and checks each wheel against its pinned hash.

The standard service command uses `-I -B`. The coordinator can preload distribution cryptography and its native cffi backend. Qualification must exercise that startup order and verify that the distribution cffi package matches the loaded backend. UIF's other operations libraries load from the verified bundle.

## Prepare the release

Run from the owner checkout. Use an existing owner-only artifact parent. Acquire wheels into a separate approved staging directory. This first acquisition step uses the configured package index. Subsequent sidecar preparation and installation use local files.

```sh
umask 077
revision="$(git rev-parse HEAD)"
python3 -m pip download --only-binary=:all: --require-hashes \
  --dest "$wheelhouse" \
  -r tools/operations/requirements-linux-x86_64-cp312.lock
npm --prefix web ci
npm --prefix web run build
/usr/bin/python3 -I -B tools/package.py "$artifacts" "$revision"
/usr/bin/python3 -I -B tools/operations/bundle.py build \
  "$artifacts/operations-$revision.zip" "$revision" web/dist "$wheelhouse"
```

Use the private Vite distribution produced from the same reviewed checkout. The builder checks the private HTML marker and includes the HTML entry and hashed static files from its `assets` directory. The public replay build has its own output. Keep the sidecar in private release custody.

The build reports the revision and `manifest_sha256`. Carry that detached digest with the reviewed release evidence to the installation owner. The manifest binds the source revision, platform, relative payload paths, exact sizes and SHA-256 digests. Repeating preparation with the same wheelhouse, assets, revision and toolchain yields the same ZIP bytes.

## Install and retain rollback

Use the approved detached digest. For qualification, use a private staging parent and substitute its path below. An authorized installation targets the revision directory under `~/.local/lib/uif-operations`.

```sh
/usr/bin/python3 -I -B tools/operations/bundle.py install \
  "$artifacts/operations-$revision.zip" \
  "$bundle_parent/$revision" "$revision" "$manifest_sha256"
```

The installer verifies each staged file before publishing the new revision directory. It rejects unexpected files, conflicting contents, links, loose permissions and an existing destination. The runtime verifies the installed manifest and content again before loading libraries or assets, without processing site `.pth` files.

The install command only prepares files. Under separately authorized rollout, the owner selects the sidecar with the matching `release` and `manifest` fields in the owner-only `~/.config/uif/operations.json`. Keep the previous zipapp, sidecar revision directory and detached digest. A separately authorized rollback selects the previous release and restores its matching operations configuration. The recorded predecessor commit and its matching sidecar manifest identify the intended pair. A previous symlink alone is insufficient evidence. A failed sidecar installation leaves the previous directory available. With no operations configuration the default service loads no sidecar.

## Successor observation

Keep the existing observer and sampler in Operations custody. Before an
authorized selection, retain private hashes of both helpers, the exact old
target, old PID, unit, connector, sidecar, gateway assets and source grants.
Validate the protected commit, tree, core, matched manifest, dependency
digest and rollback independently. Verify the previous health file and
its marker before placing that file in owner custody for the transition.
An expired sample for another revision can block the sampler.

Use the [pure sampler renderer](../../src/uif/ops_binding.py) with the
verified old bytes and hash. Supply the original and new five-field
targets, old and new observer bytes, actual manager PIDs and unchanged unit
digest. It verifies the literal mapping regardless of key order and
replaces only the target values, observer pin and PID. It runs no helper
and writes no files. Rehearse both directions before the authorized stop.
After startup derive the actual deployment from the new invocation, verify
the startup event, original journal and lock, then render again. Rollback
uses the restored release's new invocation and PID. Never reuse the prior
witness or copy an acceptance row across deployments. For unchanged offline
or original-operation claims, see [reviewed reuse](sources.md#restart-and-evidence-reuse).
Verify current health and permissions independently.

Before [monitored intake](../operating-procedure.md#monitored-startup),
require two scheduled refreshes and an independent signed-in read after
the second. The exact-target witness must be at most 60 seconds old.
The owner-only, single-link `operations-health.json` must have mode
`0600` and its `user.uif.foo.observation` marker must equal the SHA-256
of the exact bytes. Check the same release and one row each for
`foo=available`, `systemd=current` and `deployment=current`. Each row must
share the witness time and its 65-second validity must still be current.
Read the target again to exclude a split refresh. Preserve the private
readbacks. The renderer and health sample alone establish no consumer
acceptance or permission to open intake.

### Troubleshooting: stale deployment witness after same-revision restart

After a same-revision restart, the sampler may report an expired health sample. Compare the new journal's MainPID and InvocationID with the observer; the deployment value derives from InvocationID. Verify the sampler pins the current target, observer SHA-256, and PID. The health file holds `release` and `items` with three fresh rows sharing one witness timestamp: `foo=available`, `systemd=current`, `deployment=current`. Before monitored intake, require two scheduled refreshes and an independent signed-in read after the second. The witness must be ≤60 seconds old. The owner-only `operations-health.json` (mode 0600) must have its `user.uif.foo.observation` marker equal the SHA-256 of the exact bytes. Re-read the target to exclude a split refresh. Never accept a witness whose InvocationID or PID mismatches the live manager.

Packaging requires a complete candidate covering all requested files; a partial diff fails qualification.

## Paired maintenance

An owner can commission a paired installer for unchanged service units and
unchanged Operations inputs. Keep standalone release disabled. The private
paired-release.json binds the enrollment generation, configuration digest,
unit, connector and observer templates. Removing the grant disables new
paired releases. Preserve a pending selection for its original owner.

The coordinator checks the predecessor, stages a clean core and separately
verified copy of the unchanged Operations payload, and records both manifests
before switching. A changed frontend, packaging input or service unit needs
a fresh owner build. The original merge must be an ancestor of the observed
protected branch. Later source merges do not select a different release.

The Operations owner runs the pinned observer handoff before each existing
destination observation. The handoff renders fresh inputs from verified
templates after a successful poll and connector startup. The observer
and sampler still produce their own evidence. No acceptance is copied.
The separately commissioned recovery command can restore a verified
predecessor after systemd exhausts its start limit for an unverified
successor. It ignores intentional stops. A paired-inverse.json receipt
holds further service upgrades for reconciliation and prevents a retry loop.
