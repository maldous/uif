# OffMenu reviewed release transport restrictions

The draft profile `offmenu-native-upgrade-v1` for `maldous/offmenu` depends on
an unavailable unit. Keep this route disabled. Its fixed role was
`/usr/local/lib/offmenu-native-upgrade`. The operation is not a shell command.
The request permitted only action, profile, operation ID, release
digest, package digest and digest of the protected signed OffMenu request. No
caller-controlled path, executable, user, permission or authority field is used.

The maintained `foo_root_jobs.py` is the legacy Windmill wrapper. It forwards to
the host helper under a technical SSH identity. Its caller-supplied job ID and
Windmill admin audit label do not authenticate the effective request principal.
Do not forward this operation as a legacy `run` command, add it to the deployed
schema, or treat a successful wrapper receipt as owner approval. Neither the
resident helper's source provenance nor a trusted current-job bridge is
established. The draft entrypoint therefore always denies even valid requests.
No signing, staging, enrollment, replacement, start or publication is provided.

The draft required independent host-side verification of the executing Windmill
job, its effective principal, exact reviewed runner release, OffMenu profile,
original operation, release, package and request digests, and independent host
owner authorization. Missing, expired, stale or mismatched evidence blocks the
operation. Neither the caller nor the forwarding wrapper can grant authority.
Reconcile lost acknowledgments under the original operation ID. OffMenu retains
its separate installer-key and protected packet checks.
