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

The install command only prepares files. Under separately authorized rollout, the owner selects the sidecar with the matching `release` and `manifest` fields in the owner-only `~/.config/uif/operations.json`. Keep the previous zipapp, sidecar revision directory and detached digest. A separately authorized rollback selects the previous release and restores its matching operations configuration. A failed sidecar installation leaves the previous directory available. With no operations configuration the default service loads no sidecar.
