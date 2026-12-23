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
configuration and hidden files) continue to apply. No source changes are made
for missing files; existing file mounts are narrowly writable. A sibling ticket
which requires excluded paths, a new file, release, publication or an unclear
scope must be handled by its existing authorized delivery path; this generic
source launcher does not grant permission. No sibling project is activated by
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
