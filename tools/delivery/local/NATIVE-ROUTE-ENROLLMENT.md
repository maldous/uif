# Shared model launcher enrollment (source-only contract)

Native Itervox v6 owns scheduling, route selection, project/repository binding,
worktrees, per-issue homes, original Git commit shims and local staging.
The common launcher owns the existing model sandbox and source boundaries.
It does not select a specific provider: all requests use pool/uif-tools, the
same OpenCode configuration and the existing narrow shared pool.sock.

The legacy UIF installation is unchanged when no enrollment file is present.
An operator-owned native-launcher-routes.json may be installed beside the
**same exact trusted launcher** for all enrolled native routes. The file is not
a repository worktree input, is not delivered by this source change, and must
be owned by the launcher runtime user, mode 0600, not a symlink or hardlink.
Native route enrollment must explicitly expose only this file, launcher,
entry, create-only, local-provider.json, binary/checksum, empty directory
and narrow shared socket directory as required. Do not grant service HOME,
provider authentication, caches or another issue's workspace.

The JSON top-level keys are asset_root (the existing canonical shared local
inference assets root) and routes (map of native route keys to tuples):
- team, project, repository, base: exact native identities; ordinary
  source work uses the verified develop contract.
- root, staging: exact unique absolute canonical route workspace root and
  local staging path. Paths for distinct routes must not overlap.
- editable_roots: the legacy UIF directories only; empty for siblings.
- issue_scopes: map of exact Linear issue UUIDs to existing editable source
  file names relative to that issue's worktree. Required for sibling projects.
  A UUID cannot be shared by multiple route records. CIX public/private must
  therefore remain separate even though their Linear project UUID is identical.

Existing launcher source exclusions (including AGENTS.md, credentials,
configuration and hidden files) continue to apply to this legacy exact
cohort. No source changes are made for missing files under that legacy grant;
existing file mounts are narrowly writable. A ticket requiring excluded paths,
release, publication or an unclear scope must be handled by its existing
authorized delivery path. The separately verified ordinary owner route below
can authorize new source files. No sibling project is activated by
installing this source. The operator must verify actual route identities,
source scope and publication route before live activation.

The offline two-project fixture uses real native worktree checks, separate
issue homes, the actual wrapper, bubblewrap, socat and a local mock socket.
It demonstrates direct edits of existing allowed files and no remote effects.
The optional same fixture with `UIF_OFFLINE_OPENCODE_BINARY` set to the exact
reviewed OpenCode executable (SHA-256
`e6543f6e5c39c40971ba38afd1819ac852c29ac735b5a89065d3d148d47f27ad`) also verified
actual tool behavior: both out-of-scope edits were denied and both exact file
edits succeeded against the synthetic server. It does not establish real
production inference, project publisher authority or actual 64-slot throughput.

## Owner-scoped ordinary routes (new immutable release only)

The existing protected owner source reader can bind further ordinary issues
without an issue-ID enrollment list. Use the new reviewed launcher and a
separate immutable route manifest/trusted-input set; do not overwrite an
existing retained original's launcher or manifest. Its native
`source_owner_id`, `source_paths`, `source_roots` and, when a project has
multiple repository identities, `source_explicit_repository` come from the
existing approved public source owner contract. The native owner readback
rejects ambiguous/mixed/private CIX. No new approval or accounting gate is
introduced.

For such a route only, keep `editable_roots: []` and `issue_scopes: {}`, and
add four manifest fields:
- `source_owner_id`: exact existing Linear source owner.
- `source_paths`, `source_roots`: existing ordinary owner allowed paths and
  directory bounds (not new task write permissions).
- `source_registry_root`: canonical existing daemon-private native route
  registry, outside all worker and staging trees; not an added worker mount.

The native host supplies `ITERVOX_ROUTE_SOURCE_AUTHORITY` as the typed
immutable original record (owner/issue/team/project/repository, true public
and ordinary-source flags, exact current owner description SHA-256, sorted
exact paths or existing approved source roots). The outer wrapper handles only the original native model action;
the direct trusted host independently reads the exact owned, private
`route-<sha256(issue UUID)>.json` and compares its original source authority,
branch and route tuple before model I/O. Neither the worker model nor its
child receives this metadata or private registry. Missing or stale original
evidence is not an alternative route. Legacy static route manifests and
originals do not acquire a source-owner grant.

Exact path-bound originals keep their original file list. Explicit ordinary
source-root authority enables existing tracked regular ordinary files in the
approved roots. A newly reviewed root-capable launcher may mount the exact
existing root directories in the private issue worktree for normal new source
files. Existing protected/untracked paths remain read-only; the trusted write
tool permits creation only at canonical, ordinary paths within those roots,
with an existing parent directory. An exact owner-bound absent filename
in an existing canonical tracked parent may also be created by the newest
reviewed launcher without making its parent writable: the trusted host
reserves only that regular file in the private original worktree. The normal
write tool may replace the untouched reservation once; the host removes an
unwritten reservation and refuses publication of its reserved marker. A
missing tracked file is not a new file. Interrupted or ambiguous original
effects remain under existing custody, not replayed. The native host's
existing full-candidate validation accepts new regular UTF-8 mode-100644
source within the bound root or exact path, never deletion, rename,
hidden/sensitive source or linked files. Previously pinned path-bound
originals and old launcher/manifest hashes remain unchanged. No public write
is implied. All other source remains read-only; the
existing reviewer/read-only role keeps its prior restriction. The native
owner publisher must consume the same original scope and incumbent
repository-specific qualification; this launcher alone does not activate
generic publication or any private/release/deployment work.
