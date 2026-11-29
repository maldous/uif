# Morgan claim recovery across task replacement

The existing OffMenu intake supplies the admitted typed claim and granted
attempt. The Morgan composition accepts those inputs and the caller's
`reserve_original(request_id, bytes)` binding. The binding must publish the exact
original durably before the sole first-writer return. An identical retained
record returns false. Divergent bytes under the same key are refused.
Replacement must recover the exact admitted original under the same enrolled
Morgan session. A historical receipt does not confer a current lease.

## Existing surfaces

The shared authority's `/v1/claim` stores the lease and original receipt with
the claim transaction. `/v1/claim/observe` compares the full wire fingerprint,
including attempt, of an already committed claim. `/v1/transition/original`
retrieves a retained transition result by installation, authenticated session
and original ID. These surfaces provide post-submit reconciliation. In
particular, a missing receipt cannot establish that a previous task had not
already attempted submission.

The authority's other original surfaces concern effects or source state under
an existing fence. The native assessment path retains its original locally
before claim and compares a control-enrolled digest at the authority. That
marked path is restricted to the native peer. No generic pre-claim Morgan
reservation/read surface or independently retained Morgan journal binding was
verified. The published Cloud environment and its credential bindings establish
the route and identity. A replacement task has a separate workspace from the
original.

## Production binding options

Prefer an existing approved private off-Foo journal if one can be verified.
The existing intake/dispatch owner should bind a stable operation namespace
scoped to this authority installation and enrolled Morgan session. The
namespace must persist across independent task provisioning and support exact
read plus exclusive durable publication. The existing admitted dispatch record
must retain the original ID for the replacement. A replacement reads that
record and uses observe-only recovery. This option needs no authority route,
queue, or claim policy change. A storage mount or grant would require approval
if it is absent from the existing profile.

If no approved binding exists, the narrow authority alternative is a proposed
`POST /v1/claim/original/reserve` and
`POST /v1/claim/original/read` on the same hostname. Reserve uses the existing
Morgan Access identity and validates the same installed realm, current epoch,
scope, source, reconstruction and granted attempt as the claim. Its atomic
record binds the existing immutable issue scope and granted attempt to the
exact original ID and canonical bytes. The namespace also binds installation
and Morgan session. It returns first-writer status only on initial durable
creation. An identical repeat is observe-only, including after a lost reserve
reply. Read returns the retained original to the same enrolled peer by the
stable issue scope and attempt from the existing dispatcher, without issuing
submission authority. An absent original under replacement is an unresolved
handoff. Claim observation remains on the existing route.

This alternative adds two application operations and durable record storage to
the current authority. It uses the same origin and credentials. If the
existing binding has method or path restrictions, those scopes would also
need explicit extension. The Morgan adapter would gain a prerequisite for
its first POST, successful exclusive reservation. It would not change the
current server-side claim admission or the native path. Neither operation nor
the prerequisite is currently deployed.

## Offline acceptance

Run from the repository root:

```sh
PYTHONPATH=src:tests/delivery python3 -B -m unittest -v test_morgan_replacement
```

The fixture uses the existing exclusive durable publication primitive in a
separate journal directory and an independent synthetic authority store. The
first launcher persists the exact admitted intent and loses its claim reply.
Its workspace is removed before a new interpreter starts with only the
original ID and the two fixture bindings. It reconstructs the request from
the journal and observes the exact original without resubmitting. The
receipt must bind the enrolled owner, epoch and generation. This exercises
the composition across process and workspace loss. Production storage
survivability, intake activation and live claim transport remain unverified.
