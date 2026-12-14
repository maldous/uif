# Foo paused release capture, 12 December 2026

This is a historical evidence index, not a deployment recipe or a statement of
current project state. See [the dynamic Native release runbook](../../../operations/foo-dynamic-release.md)
for the normative Native overlay procedure. Operational evidence is on [UIF-1359](https://linear.app/maldous/issue/UIF-1359).

- The combined paused activation selected source commit
  `07b1c42d082aa7d25c73870e6a289521af56c1ce`. The current capture branch
  preserves that commit in its history. The `develop` baseline at activation
  was `0d3f0128feab80d6c9e7dd0518cc735bb179d995`, including the prior Review
  retry hotfix. This capture is not a promotion to `develop`.
- The activation recorded 101 exact file effects and six directory prerequisites.
  Native, Control, normal admission Publisher, Git custody, source owner and
  deployment readback were online. Independent Review was preserved; the
  retired canary services and activation socket were disabled.
- Six projects remained paused. Seven retained original settlement hashes and
  two retry rows remained intact. No live issue run, final Linear receipt,
  publication, or automatic refill was exercised by the paused activation.

## Reconciliation and custody

The selected Native package contains 328 Python members. Of those, 303
matched the selected source revision exactly. The other 25 were pre-existing
installed members, not new edits made during the switch. Two source-only
Control recovery imports from that set are now tracked byte-for-byte:
`stokowski_author_scope_amendment.py` and `stokowski_retained_author_result.py`.
The existing record schemas and authority checks are unchanged. The remaining
installed-only bytes, including owner-filled and generated bindings and
historical compatibility members, stay in protected custody; this record does
not copy or select them as portable runtime source.

The version-independent boot wiring renderer captures the live normal peer
dependencies and runtime-directory ownership rules without embedding the
installed account or checkout, project/issue IDs, or release hashes. Socket
and Native group inputs must come from the enrolled configuration. No runtime
profile or host state is published in this repository.

| Protected evidence | Verification anchor (SHA-256) |
| --- | --- |
| Exact cutover manifest | `e209132ffb5bb65311bec8bc16526cc677d06c2a8a4a4a0703d017650b99dd12` |
| Foo source-parity archive index: 756 members, both selected and predecessor bytes | `5f6fdcd2737d65d7779a69389b29ac08adf12ae10ecb2924c17f0d2733fcc87e` |
| Foo enrolled payload archive: seven roots, 1,498 members | `33cc8adc8c23dc9f624757357146333b2d975eeeeb15bc50a6b10d9982e171c9` |

Only the portable Git source and this evidence index are pushed to the
repository. The rollback installer, exact host payloads, authority and profile
records, settlement originals, and service invocation identifiers remain
protected on Foo. The predecessor archive is not a release candidate.
