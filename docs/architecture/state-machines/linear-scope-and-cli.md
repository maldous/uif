# Linear scope projection

This UIF-249 and UIF-260 account concerns Linear scope only. Inputs come from
`maldous/uif` edition `43fa5e645e1cdb91ec75136a7509b8c88c085ab9`, tree
`3e527ec703921bb8efe9e8087b16e5fdcfdcfbae`. Source-test assertions below were read,
not executed. This is neither a whole-repository coverage claim nor a fresh
qualification receipt.

## Source boundary


| Path | Git blob | Scope in this account |
| --- | --- | --- |
| `src/uif/linear_scope.py` | `5bb30283117c89ac825d1eb23abccdcbfac562fe` | Full, 65 lines |
| `tests/agents/test_linear_scope.py` | `f558319402e45c03f99da6d86b1cb0ebf66076ea` | Full, 106 lines; ten test methods |

## `UIF-SCOPE-PROJECTION`: presentation to an expected native digest

Source: [linear_scope.py](../../../src/uif/linear_scope.py), especially lines
17–65. Owner boundary: a caller supplies both the issue mapping and an
**independently authenticated** expected native SHA-256. This module authenticates
neither the expectation nor the issue's owner or permissions.

### States, events and guards

| Decision state / event | Guard and next result | Side effect |
| --- | --- | --- |
| Receive expected digest | Exactly 64 lowercase hexadecimal characters; otherwise `ScopeNormalizationError` | None |
| Hash presented mapping | Mapping contains `id`, `identifier`, `title`, `description`; first three values are strings; description is string or null | None |
| Direct digest matches | Return the original mapping object, without projection | None |
| Direct mismatch | A null description refuses; a string proceeds to the fixed renderer substitution | None |
| Project description | At least one exact supported renderer token must match | Allocate a shallow `dict` copy and new description only |
| Projected digest matches | Return the projected mapping | No input mutation |
| No token, invalid shape/Unicode, or final mismatch | Raise the typed error; no alternate historical scope is guessed | None |

`native_scope_sha256` hashes the UTF-8 encoding of
`json.dumps([id, identifier, title, description], ensure_ascii=False)` in that
fixed field order, with Python's **default separators**, not compact JSON. Null
and empty descriptions are distinct. CR/LF, tabs, Unicode and trailing whitespace
are significant. Extra mapping fields are not hashed or authenticated; their
presence is not an error. These are shape checks, not UUID or issue-ID validators.

The one renderer grammar has fixed attribute order, double quotes and spacing:
`<issue id="lowercase-hex UUID-shaped value" label="TEAM-1" href="https://linear.app/.../issue/TEAM-1..." />`.
The label starts uppercase, its issue number is positive, and the URL must repeat
that same label. The matched UUID-shaped attribute is dropped in projection; it
is not independently resolved or checked against the linked issue. The URL,
including a supported slug/query/fragment, is retained verbatim in
`[LABEL](URL)`. This is not general HTML canonicalization, URL authorization,
entity unescaping or Markdown parsing. It does not recognize code fences or
literal-example context. If the original digest already matches, even a literal
renderer example is left alone; on the mismatch path every matching token is
subject to the same substitution.

The input mapping is returned by identity on a direct match. On a projected
match, nested/extra values retain shallow aliases; the result is not a frozen
snapshot or a sanitized issue object. No input-size cap, durable state,
transaction, lock, remote lookup, retry receipt or independent observer is
implemented here. Repeated calls compare their supplied inputs anew. The caller
owns freshness, authenticated scope identity and effect admission.

### Source-test oracles and illegal conclusions

The ten test methods cover exact field order/Unicode/default separators; two
renderer links and other-byte preservation; direct-match literal examples;
non-issue HTML refusal; changed requirements/title/identifier/id; unsupported
renderer syntax; no unescaping of other markup; null versus empty; malformed
expected digests; and invalid mapping/value shapes. The copy test also asserts
that the original is unchanged and its `extra` value is still shared by identity.
These are source assertions, not measured results from this documentation pass.

A real issue title/requirement correction is not a presentation-only change.
It cannot be made equal to an obsolete digest by this projector. Reconcile the
new scope with its owning native operation; do not treat projection as permission
to preserve old admission or reconstruct historical requirements.
