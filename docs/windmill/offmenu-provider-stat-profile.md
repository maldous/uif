# Proposed normal-user Foo provider metadata profile

**Design, not a deployed grant.** UIF owns supported Windmill/host admission;
OffMenu owns each data release, use decision, source checkout, and audit output.
The two existing provider issues and the [inert first-wave specification](offmenu-provider-stat-wave.json)
are the only first-wave scope. No changes to other projects, normal/root/legacy
routes, host identities, data ownership, services or ACLs. No new acquisition.

## Why a sibling, not a retry or permission edit

The current ordinary route in workspace **foo** is a supported non-root control
route. Deployment descriptor SHA-256 `27894ef9da36dd58f947afccc80c2a32dd37aa16bb67ff371096c6230ae48a97`
explicitly excludes the retained root and permits only its isolated input/output.
It matches the Nov 13 original successful validation receipt
`01a1d638-2f26-0972-7669-8fac223c4a1c`; UID 880 is the **gateway**, not an
authorization to read originals or evidence of its child's UID. Nov 18 root
jobs used a different forced command and authority. The Oct 29 resource-job
successes were in historical workspace `offmenu`, with different pins. Never
change this descriptor's protected roots, use root to do data work, copy
originals into the ordinary sandbox, or switch to the historical bridge.

The failed ordinary legacy-status Windmill receipt from workspace `foo`,
`01a1f0c3-dd04-a6dd-4b9a-0f0189ab2382`, remains immutable. Its failure means
remote exit or truncated transport output; the exact cause remains unproved.
The old private checkout state needs traversal, job/lock/receipt writes and
nested permissions. Its resource validator does not authorize the retained
mounts. A chmod, ACL, symlink, blanket bind, alternate root or bypass is no fix.

The observed host installation has **multiple** source bindings. The ordinary
host gateway uses UIF release `2d2782862330fdc738ebce6d125a9e254ca80f44`
(`src/uif/host_jobs.py` and `tools/windmill/foo_user_exec.py`) with a separately
pinned local ordinary host gate. Its fixed shared-authority wrapper invokes
the admission helper as UID/GID 1000:1000; that helper pins the shared admission
module from **different** release `ec6ba73a932ebae5fdabcffbe97baac11cb5d78e`
(SHA-256 `78121ac8b4faa07740a025135be214dc582b6bea51caa902bf04f66e9d7fd379`),
and the Nov 13 project-scope module (SHA-256
`2815ba456f9522d72ffa8c53ab95cd1ac49f76e6d3a766cdb8f4511d4140e85d`).
The existing project scope requires its exact isolated input and output roots
and must remain intact. A helper identity does not, on its own, establish
the project worker's actual identity or allowed data. Its observed capacity policy is `67fa447cae65672c3e6e6d0059c54924bfd6aa1db9fe0e35caaf3e74cc688e2a`.
These operational sources are not all in the current published develop tree;
do not copy the installed tree into it, assume deployment from this proposal,
or relabel an owner's in-progress candidate. The system owner must select
the actual supported owner branch and independently review exact host integration.

## Before any installation or dispatch

1. **Identity and contract.** Designate one owner of the new sibling script,
   protected descriptor, exact Windmill schema and normal-user host handler.
   The enclosing system service may establish cgroups, broker opaque receipts
   and reserve host capacity. It may **not** open/read provider originals or
   run project code as root. Only the verified normal Foo `user` (real AND
   effective 1000, expected primary/supplemental groups pinned from authoritative
   account metadata, no inherited service/admin groups or elevated capabilities)
   resolves the authorized file and performs all project/data work. Never
   infer identity from a request, path name or a successful transport.
2. **Independent private inputs.** Bind normal owner, host, source repository,
   provider, dataset, edition, original representation, file, operation,
   rights/evidence decision for *local metadata only*, existing issue/claim
   generation, expiry, handler/version and exact prior receipt digest. Require
   trusted, pre-existing file identity (device, inode, regular type, size and
   nanosecond mtime/ctime) for this frozen original. The checked-in historical
   SHA is NOT a current hash. Reject a stale/absent/wrong-edition identity;
   do not discover files by directory scan or open a held file to resolve it.
   No provider network, image, API, download or filesystem content hash is
   authorized. A missing original acquisition clock stays unknown.
3. **Contemporaneous isolation.** The normal-user system-managed worker opens
   one fixed non-readable O_PATH file handle: securely walk from the privately
   pinned root with no symlinks, mount changes or escape; bind ancestry,
   device/inode, identity and trusted current claim while held. Do not accept
   caller filenames, roots, commands, code, shell/env settings or file handles.
   Use a frozen mount/snapshot or equivalent held writer exclusion covering
   resolution **and** fstat, with an authoritative monotonic fence for the
   whole operation. A read-only mount alone still allows content reads.
   The confined worker inherits only one metadata handle, no browsing of the
   corpus, do-not-reopen FD paths or host filesystem, no credentials/network,
   syscall/process launching or filesystem write capability outside a tightly
   bounded result channel. Do not make the parent dataset directory visible.
   The included optional leaf checks uid, owner, regular/single-link type,
   O_PATH, and exact metadata; it does not implement the issuer or sandbox.
4. **Prior IDs and aliases before enabling.** No new queue. Under the existing
   shared admission owner's freeze/fence, reconcile every original logical ID,
   domain key (project+provider+dataset+edition+representation+asset+operation),
   lease/generation, aliases from other routes, private checkpoint, partial,
   terminal and uncertain effect. Consult protected original records under their
   authorized custodian, not by granting the worker read access to private
   developer state. Retain immutable originals in place. A complete, authenticated
   reservation/tombstone index binds old identity to any authorized redacted
   observation, including absent terminal receipts. Explicitly deny use of
   `om-provider-audit-preflight-20261119v1` and unresolved aliases for a
   *new* operation: that ID already denotes an uncertain status on the old
   bridge, not a completed provider audit. Unknown/incomplete source catalog
   blocks the affected domain until reconciled. Unrelated, proven disjoint
   domains may proceed. Old IDs must remain reserved across namespaces and
   rollback; a new textual job ID cannot bypass the logical-operation fence.
5. **Atomic shared capacity, not an independent slot counter.** Use the existing
   protected cross-workload shared host authority. In one serializable admission
   transaction reserve both the logical domain and the complete *unspent*
   concurrent demand across siblings, ordinary, root/system and other
   applicable work. Match exact claim, descriptor, request, handler, input,
   output, reservation ID and expiry; recheck those bindings at effect and commit.
   Count all live reservations (including not-yet-runnable jobs) plus the
   proposed request against policy, actual CPU affinity, fresh memory/FS/I/O
   headroom and host reserves. Do not mistake a snapshot for a reservation or
   blindly double-count charged consumption. If the existing authority cannot
   provide aggregate reservations or observe a relevant competing class,
   stay held. Enforce per-lane processor quota, memory, process count, I/O
   admission and I/O throughput, hard deadline, output quota and filesystem
   isolation **by host mechanisms**; preflight must exercise each denial.
   The proposed Lane 1 + 2 peak request together is 500 millicores, 128 MiB,
   two I/O slots, 8 processes maximum, and 8 KiB application-result output
   (control receipts/overhead require their own explicit limits). Values are
   proposed, not measured or granted. Keep sufficient space/memory/inodes for
   the host and ordinary users. Refuse when capacity unavailable; no busy-loop.
6. **Custody.** Use a private service-owned receipt/control directory distinct
   from project assets and inaccessible to audit child/peers; use a bounded
   normal-user-owned, per-operation audit-result namespace outside the originals,
   separate from control state. No ownership change on either repository.
   The trusted collector accepts only fixed result codes, flags and bounded
   counts plus the opaque operation descriptor/ref, never commands, raw paths,
   UIDs/inodes, logs, private filenames, provider records or bytes. It commits
   exactly once under the still-current fence using durable atomic creation,
   file+directory fsync and authenticated receipt; reconcile a saved terminal
   before any re-execution. Original checksum is historical evidence only;
   `metadata-match-only` establishes neither content correctness nor permission
   to normalize/translate/share. Release reservation only after cgroup has no
   surviving descendants, result committed or explicitly marked uncertain;
   never treat a transport failure or an empty queue as completion.
7. **Separate installation confirmation.** Before requesting approval, present
   exact candidate script, host handler, descriptor, policy and immutable file
   ACL/mount/ownership effect set, old/new config fingerprints, service/output
   namespaces and rollback. Installation is systems-only, by the authorized
   infrastructure owner, with independent review and exact action-time approval;
   this document does not authorize it. If unexpected existing ownership
   differs: stop, report exact one path and proposed correction for separate
   confirmation. Never recursively chown, chmod, grant directory traversal,
   add a wildcard grant, replace an existing route, or restart unrelated services.
   Publish nothing, start no timers, and do not schedule the first two until
   rights/claim/identity/resource and post-install synthetic gates accept.

## Host acceptance before the first two provider observations

Complete these on **entirely created synthetic files first** via the exact
candidate Windmill script and normal-user adapter. Preserve each original
Windmill UUID, logical ID, request/descriptor/issuer hashes and opaque terminal
reference. Never rerun an ambiguous operation.

| Challenge | Required result |
| --- | --- |
| Exactly two disjoint fixtures; externally held preexisting job makes aggregate budget unsuitable for a third | Two independently reserved/assigned if headroom permits. An overlapping domain or the third job refuses before opening an input. Other domains' receipts/counters unchanged. Record actual peak/rate/elapsed cost; scale only to measured residual capacity. |
| Changed rights, stale claim/session/expiry, wrong UID/GID, admin capability, forged request/descriptor, replaced/symlink/parent mount, readable FD, changed size, duplicate alias, wrong edition | Refuse before any private use or emission. An independently re-pinned fixture is not a live entitlement. Default and root descriptors remain unchanged; no root provider process. |
| Try body read, sibling listing, proc-FD reopen, command/network access or write to input/control, synthetic over-budget CPU/memory/I/O/timeout/output | Observe policy/OS denial, no leaked bytes, deterministic bounded disposition, zero escaped descendants. Record only counters and redacted error class/phase, no raw output. |
| Simultaneous same-ID, same semantic key under new textual ID, old terminal/uncertain ID, partial work, crash after reserve/observe/receipt/before release, changed writer generation | Historical effect returned/redacted or held; no new duplicate. Open old lease cannot be reused, no silent rollback to a blank root, no repeated already-committed observation. |
| Disable/drain only new sibling; service restart/clock skew at active fence | No new admission; preserve original+new tombstones and receipts; reconcile original operation in place, including remaining descendants and resource release. Rollback removes only proposed routing/mount binding after safe drain; never restores a pre-run empty ledger. |
| Two real first-wave originals | **Separate approval/admission, not a synthetic criterion.** One metadata-only observation each on existing issues, no content hashes, parsing, processing, downloads or edits. Report matched/held count, scope, observed UID class, receipt and unknowns. A failure on one does not grant another additional rights or metadata access. |

An independent reviewer can run the four focused Linux tests offline:
`python3 -B -m unittest discover -s tests/windmill -p test_offmenu_stat_asset.py -v`.
They exercise O_PATH and exact stat semantics only. They cannot certify remote
Windmill, systemd, the shared resource enforcer, mount fencing or real data.

### Uninstalled adapter revision

`tools/windmill/offmenu_provider_audit_adapter.py` implements the disjoint
caller-to-worker protocol, not a new resource pool. It pins the two-unit wave,
fixes semantic keys independently of run-ID/descriptor/claim changes, and accepts
only start/observe with exact request/descriptor identity. It accepts no path,
command, file handle, credentials, group or permissions from the Windmill caller.
The separate child helper checks all three UID/GID values and rejects non-user
supplemental groups before the O_PATH leaf. Supplemental/ambient capabilities
and real OS confinement must still be enforced by the protected host profile.
Its resource binding fixes proposed per-lane read/write I/O at 1 MiB/s and
64 KiB/s and 16/8 operations per second; these are block-device control ceilings,
not permission to read payloads. Application body I/O remains zero. Account
control-plane costs separately. Before real installation, qualify these numbers
against **the actual devices** (including cached/metadata I/O) and do not
silently ignore unsupported limits. No authority, helper installation, default
caller or direct shell route is included.

The protected broker must provide authenticated `authorize`, strictly read-only
`observe_only`, and atomic same-pool `begin` operations. `begin` must resolve
historical IDs, hold a per-domain fence and reserve resources as one operation;
it must never hold a global mutex for the entire worker execution. The returned
held authority verifies the precise registered reservation at each private step,
or performs no effect. `run_confined_stat` is a fixed child launch, with
metadata-only descriptor handoff, no extra inherited descriptors, and attested
zero unintended I/O; `commit_if_current` MUST perform fenced, durable,
exactly-once commit after checking the signed child-exit/whole-cgroup evidence.
Neither an adapter-generated hash nor a Boolean from request JSON suffices.
No ambiguous status is treated as not-found or a fresh start. On lost
acknowledgment the original is observed; on successful authorized reconciliation
across a descriptor, claim or boot epoch, return a prior receipt reference only,
not a newly verified result. No warm restart or cancel operation is introduced.

The adapter tests exercise two simultaneous synthetic reservations, an occupied
shared budget, old keys, unknown receipts, reaping/reply loss, absent fences,
expiry during work, mixed identities and a real O_PATH synthetic file handed
to the normal-user leaf. The test broker is not a live issuer, durable ledger,
OS sandbox or evidence of deployed host-wide capacity.

Only a completed exact metadata comparison (match or mismatch) counts as a file
observation. Refusals and unavailable handles have their own terminal state;
they retain their ID without becoming an observation. A historical cross-epoch
receipt of any kind is labelled **prior-terminal-reference**, not an observed
file. The broker's `authorize_disclosure` must atomically verify current caller,
scope, generation and revocation for each returned receipt/reference or domain
status, including after a delayed status lookup. Expiry is rechecked on both
sides of that final authorization. Unavailable disclosure never returns a
receipt reference, prior outcome or sensitive metadata and never re-runs work.
