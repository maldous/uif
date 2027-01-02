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

### Troubleshooting: stale deployment witness after restarting the same release

**Scenario.** The operator restarts revision `abc123` (same commit, same sidecar bytes).
Intake appears to advance, but the previous health sample has expired.
The sampler renders a witness that *looks* correct — same revision, same
unit digest, same observer binary hash — yet the deployment is stale.

**What changes on restart.** Even with identical artifact bytes, the
invocation identity changes: the manager PID, the systemd invocation ID,
and the observer's runtime pin (a fresh cryptographic nonce bound to the
new process). The sampler includes these in the five-field target
`(release, unit, connector, sidecar, gateway)`. Matching artifact bytes
alone cannot establish freshness because the same ZIP can be invoked
multiple times; only the live invocation identifiers prove currency.

**Verification.** After startup, derive the actual deployment from the
new invocation: read the manager PID from the unit, the invocation ID from
systemd, and the observer pin from the running observer's status endpoint.
Confirm all three match the sampler's rendered witness. The prior
witness — even with the same revision and unit digest — carries the old
PID, old invocation ID, and old observer pin. Never reuse a prior witness
or copy an acceptance row across deployments. The renderer and health
sample alone establish no consumer acceptance or permission to open
intake.
