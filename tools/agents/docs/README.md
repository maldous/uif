# Local documentation checks

With Node 24 and Python 3.12, run `npm ci --ignore-scripts` in this directory.
Run `node node_modules/agnix/install.js` for the pinned native binary and
verify its checksum. Install Lychee 0.24.2 from its upstream release and check
the archive against the release digest. Put lychee and node_modules/.bin on PATH.
MADR supplies the decision template. ADR Manager is an optional editor.
Do not connect private repositories to an external editor without permission.

Run `bash check.sh /path/to/checkout` here. The generator checks role, repository,
policy digest, guide paths, ADR IDs and rendered output. Markdown and offline
links cover the generated index. Agent diagnostics are advisory while reviewed.
Run `python3 -B -m unittest discover` here to test the generator.
See the [standard](../../../docs/agents/documentation-standard.md).

## Search a reviewed revision

With the repository-docs-review skill installed, run
`python3 search.py /path/to/checkout "environment-owned"` here.
The first record identifies the governing root instructions regardless of
query rank. Check nested rules for the selected path. Each supporting match
includes the source status and verified hash. Temporary search indexes are
removed on exit. Keep results within the repository audience.
