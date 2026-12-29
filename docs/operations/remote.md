# Morgan Operations MCP

The optional remote listener serves authenticated, read-only Operations MCP at
`/mcp` on its own Foo loopback port. The existing Operations dashboard and
local bearer clients use their existing listener. The Tunnel route for Morgan
targets only the remote MCP port and preserves the configured public Host header.
The remote listener has no dashboard, REST API, event stream, assets, public
wallboard, chat, administration or delivery controls.

## Access and origin configuration

The Cloud infrastructure owner configures the dedicated hostname in
Cloudflare Access and enables Managed OAuth for the protected MCP application.
The Access policy grants only the approved Morgan identity. Cloudflare handles
OAuth discovery and authorization at the edge. A compatible MCP client
connects to the protected HTTPS URL and signs in through Access. Cloudflare
resolves the client access token and sends the signed `Cf-Access-Jwt-Assertion`
to the origin. [Cloudflare Managed OAuth](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/managed-oauth/)

The private listener and its verified bundle must be enabled first. Supply
exactly six fields in owner-only `~/.config/uif/operations-remote.json`. Keep the exact identity and application binding in owner-private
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
