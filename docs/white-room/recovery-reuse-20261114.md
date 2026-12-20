# Recovery evidence from 14 November 2026

This dated record credits accepted comparisons. Use the [startup and recovery
guide](startup-and-recovery.md) and current Linear issue for authorized work.
The [original record](https://github.com/maldous/uif/blob/de84a1decacf0d56761c7ce704e6d2eef18fee9e/docs/white-room/recovery-reuse-20261114.md)
retains the separate candidate identities for audit.

## Reused source and its limits

| Source | Reuse in this change | Evidence boundary |
| --- | --- | --- |
| Accepted [989cb0d](https://github.com/maldous/uif/commit/989cb0deb28ce09fd8a0740f17260bc278e913f2) | `tools/white_room/check.py` supplies exact declaration/evidence comparison, per-Foo/cloud requirements, freshness, recovery/ownership/checkpoint bindings and explicit unknowns. | Accepted comparison logic; supplied evidence is not authenticated authority and the result never authorizes execution or proves runtime readiness. |
| Accepted [e6ecba5](https://github.com/maldous/uif/commit/e6ecba5e391d86f4464cbcd381bb6aed960f91f4) | `remote_evidence.py` retains bounded GitHub branch/commit/PR/ancestry and native Linear scope/dependency reads. Current source adds explicit reviewed `ProjectScope`. | Original accepted scope is UIF/cloud; extended project/executor bindings require qualified authenticated readers. No generic automatic discovery, writes or dispatch is added. |

The two accepted commits are ancestors of the selected UIF develop baseline.
Their acceptance is credited. Later contract changes need focused verification
of changed bindings; they do not justify repeating unchanged completed work.

## Origin, successor and accepted work

Preserve the origin's immutable issue/source, graph/thread/namespace/checkpoint,
code/schema pins, completed/pending stages and original operations. A successor
claim has its own current owner/generation and must bind explicitly to that
reconciled origin through the verified handoff. Do not rewrite historical
checkpoint metadata to make predecessor work appear successor-authored.

Read the registered latest checkpoint tuple rather than selecting an old saved
ID that hides a newer superseding tuple. Verify identity, wire/code/schema/source,
metadata and pending writes. Verified absence requires a read of the registered
thread/namespace; silence or a missing local file is insufficient. Incompatible,
superseded or pending checkpoint state holds its dependent resume.

Preserve uncertain outcomes under their original operation IDs. Verify the
original destination before repeating any work. Prior acceptance applies only
to the reviewed source, checks and scope.
