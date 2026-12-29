# Morgan Operations MCP

The optional remote listener serves authenticated Operations MCP at
`/mcp` on its own Foo loopback port. The existing Operations dashboard and
local bearer clients use their existing listener. The Tunnel route for Morgan
targets only the remote MCP port and preserves the configured public Host header.
The remote listener has no dashboard, REST API, event stream, assets, public
wallboard, provider chat, administrative execution or delivery controls.

## Access and origin configuration

The Cloud infrastructure owner configures the dedicated hostname in
Cloudflare Access and enables Managed OAuth for the protected MCP application.
The Access policy grants only the approved Morgan identity. Cloudflare handles
OAuth discovery and authorization at the edge. A compatible MCP client
connects to the protected HTTPS URL and signs in through Access. Cloudflare
resolves the client access token and sends the signed `Cf-Access-Jwt-Assertion`
to the origin. [Cloudflare Managed OAuth](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/managed-oauth/)

The private listener and its verified bundle must be enabled first. Supply
the six required fields in owner-only `~/.config/uif/operations-remote.json`. Keep the exact identity and application binding in owner-private
configuration.

| Field | Value |
| --- | --- |
| `release` | Exact installed revision matching the private listener |
| `port` | Separate approved loopback port from 1024 to 65535 |
| `issuer` | Exact HTTPS Access team origin ending in `.cloudflareaccess.com`, without a trailing slash |
| `audience` | Access application's 64-character hexadecimal AUD tag |
| `email` | Exact case-sensitive email claim for the approved Morgan identity |
| `origin` | Canonical HTTPS origin of the protected MCP hostname, without a port, path or trailing slash |

`create_remote(core, config)` creates the dedicated ASGI application.
The coordinator uses `uif.ops_http.serve(app, port, stop)` with a distinct
loopback port and its shutdown event. The server disables proxy-header trust.
The app admits requests only from a loopback peer, checks the exact Host and
validates any Origin against the configured HTTPS origin. The shared request
limits bound body size, body read time and request rate. Shutdown stops new
requests and tool work waiting for a worker.

The origin verifies an RS256 Access application assertion on every request
using the pinned PyJWT and cryptography dependencies. It checks the exact
issuer, single intended audience, email, expiry, issuance time, nonempty
subject, application token type and any not-before timestamp. It reads signing
keys from the configured issuer's HTTPS `/cdn-cgi/access/certs` endpoint without
redirects. At most eight signing keys and 32 KiB of response data are accepted.
The cache expires after five minutes. An unknown signing key can trigger a
refresh, with at most one attempt per ten seconds. If the cache has expired
and the keys are unavailable, authentication fails closed. The origin requires
the signed assertion. Client bearer headers, identity headers and cookies
provide no origin authorization. [Cloudflare Access JWT validation](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/authorization-cookie/validating-json/)

## Remote capabilities

- `get_system_status`, `list_projects` and `get_project_status` show the
  coordinator status and granted project inventory.
- `get_health_report` returns diagnostic findings from the same read model
  as the dashboard. Finding IDs, release, evidence references and dashboard
  links let an operator correlate a finding across both surfaces.
- `get_issue_status` returns the normalized state of an issue already observed
  by the coordinator journal. It uses local evidence and includes the operation
  identity when available.
- `get_history`, `search_logs`, `inspect_error` and
  `get_operation_timeline` return normalized observations, outcome classes,
  trends and replay gap metadata. The remote response schema permits specific
  fields for each tool and omits raw issue text, log bodies, archive paths,
  project hold text and credentials.

The SDK transport is stateless. On each connection, initialize the client
and list its available tools. Requests can be correlated to the restricted
Morgan operator principal without sending the email claim to the coordinator.

## Optional UIF request drafts

The runtime owner may add an explicit nonempty `draft_tools` array of approved
names from `src/uif/ops_drafts.py` to the revision-bound remote configuration.
Omitting all optional lists retains the nine observer reads. Duplicates, unknown names, local-only
controls and non-UIF bindings fail closed. Revert to the previous matched
configuration and release through the runtime owner if verification fails.

Each `draft_*` tool composes an unsigned document for a human to inspect.
No document is stored or sent to the coordinator. The project selector, where
required, is `UIF`. The document carries the enrolled project ID and revision.
Use opaque handles only. See the [agent procedure](../agents/uif-operations.md)
for the private handoff. The maximum approved set adds 25 draft tools to nine
reads. No remote tool can approve a request or invoke an adapter.

## Optional owner correspondence

The remote configuration can allow individual names in `operator_tools` and
`request_tools`. Start with a single archive retention request and verify
withdrawal before expanding. The reviewed lists are in `ops_remote._OPERATOR`
and `ops_requests.TOOLS`. The full profile contains 22 ordinary tools, 29
request tools and one status lookup. Drafts are optional and separate.
The remote guide uses local reference text only. Source reads still require
separate, expiring grants. For the public UIF repository the GitHub grant can
use `public_uif: true` and an empty deployment host list for anonymous GETs.
Never reuse a delivery credential. Limit Git paths to reviewed public material.

For each request supply a fresh UUID4 as `request_id` and reuse it with
identical arguments after an uncertain response. Use `qualification_only: true`
for inert exercises. Such records cannot enter review. Use opaque handles,
never authentication material. Read the returned reference with
`get_request_status`. A request records correspondence only. No worker
consumes it and no authority or permission is transferred. A new release
requires fresh review. Retained status is scoped to the origin identity and
enrolled project. Removing the request list disables remote tracking too.

The private nonprivileged Foo owner can use the following commands from an
independent shell with the verified package on the Python import path, even
when the listener stops. Set PYTHONPATH to the absolute path of the retained
uif.pyz. Keep the original Controls database and preserve it across rollback.

```sh
python3 -B -m uif.ops_requests list
python3 -B -m uif.ops_requests show "$reference"
python3 -B -m uif.ops_requests record "$reference" "$expected" "$state" "$owner" "$receipt"
```

Inspect the payload as untrusted text. Independently verify the named owner,
current permission, identity, release, exact target, holds and prior effects.
Only the accountable owner may approve or act through the existing private
procedure. The four local recovery actions always use the independent path.
The Foo custodian manually records a unique opaque private receipt reference
for each transition. Reports attest to an owner's evidence and confer no
execution rights. Start with reviewing, held or declined. Record submitted
before a possible effect. Preserve uncertain until destination evidence proves
verified or known_unsent. Never repeat an uncertain submission. A verified
report requires the action-specific readback and unrelated control check.
During a listener outage retain new requests for independent local handling
and consult existing references locally. No automatic retry runs.

## Verification

The deterministic tests use synthetic identity assertions and a local signing
key fixture. They cover signed SDK reads, denied claims and routes, signing key
rotation and expiry, bounded requests, and startup and shutdown on a separate
loopback port.

Live acceptance requires the approved Morgan MCP client to complete the Access
sign-in and read the remote tools. Verify the same finding through the private
dashboard and confirm the protected hostname rejects an unapproved identity
and unauthenticated access. Verify the Tunnel resolves to this listener through
the authorized Cloud infrastructure readback. Record the outcome without
credentials or assertion contents.

## Independent Morgan connector

The [UIF connector repository](https://github.com/maldous/uif-mcp) belongs to
UIF and uses its existing owner and intake. It releases the authenticated
Morgan transport independently. The host retains request validation, journal
access, private receipts and all approval decisions. The port is in process,
so review connector code as trusted release code. Interface v1 supplies only
the enrolled project metadata, permitted read schemas, scoped reads, and
allowlisted draft and correspondence functions.

For a reviewed installation, the release owner installs the exact connector
source under the owner-only directory ~/.local/lib/uif-mcp/<digest>/connector.py
and pins api, revision, sha256 and dependencies in the owner-only
~/.config/uif/mcp-connector.json. The dependencies field covers the canonical
site-packages entries in the independently verified Operations manifest.
A mismatched dependency set, missing artifact or invalid pin disables remote
startup. Only installations without either the connector root or a pin use
the built-in listener. Keep both files together through release changes.

Verify the startup digest, fresh observer, authenticated tools and existing
receipts at the destination. Keep previous grants and release pairs for an
owner-coordinated rollback. A restart requires a new destination observation.
Reuse component evidence only after reviewing compatibility. A successful
connector check supplies no formal release verdict.
