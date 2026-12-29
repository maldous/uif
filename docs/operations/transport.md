# Private operations clients

The optional coordinator listener binds to `127.0.0.1` on the port selected
in the verified operations configuration. Use a configured HTTPS origin on
the approved private network, or an explicitly configured loopback HTTP origin
for local browser work. Use the same origin for the application and API. The
compiled dashboard serves the sign-in screen on this listener. Session
information, operational data and command discovery require authentication.

## Credentials

The coordinator opens its owner-private `auth` directory in the Operations
state directory. On the checkout owner's host, use the bundled Python
environment to provision credentials in that exact directory.

```sh
python -m uif.ops_cli local-auth set-secret --directory "$UIF_OPERATIONS_AUTH_DIR" --role operator
python -m uif.ops_cli local-auth set-secret --directory "$UIF_OPERATIONS_AUTH_DIR" --role admin
python -m uif.ops_cli local-auth issue-token --directory "$UIF_OPERATIONS_AUTH_DIR" \
  --actor review-client --scope get_system_status --scope get_history --scope events
```

Choose different strong secrets for the two roles. The prompt hides role
secrets and existing tokens. Capture the newly issued bearer securely when it
is printed. Its default lifetime is one hour and the maximum is 30 days.
`local-auth rotate-token` replaces a token atomically with the same identity,
scopes and expiry. `local-auth revoke-token` removes it without affecting
other tokens. Both require `--directory` and prompt for the current token.
Only salted role-secret digests and machine-token digests persist. Replacing
a role secret invalidates its active browser sessions.

Browser sessions expire after one hour by default and use a Secure, HttpOnly,
SameSite Strict cookie. Login and browser-authenticated POST requests require
an explicitly configured origin. Retrieve the current CSRF value from
`GET /api/v1/session` and send it as `X-CSRF-Token` with authenticated browser
POST requests, including logout. In a future commissioned deployment the individual who prepares a
confirmation is the only persona that can submit it. The coordinator checks
the exact payload, expiry, target revision and one-use receipt. Machine
credentials have separate identities and exact capability scopes. This build denies all submissions. Only a
human administrator with separate authority could confirm after commissioning.

Machine tokens using `ask` need `get_system_status`, `list_operations`,
`get_provider_capacity` and `search_logs` to assemble evidence. Machine requests receive local guidance only. Only an authenticated private browser session can submit a question to an approved model. No guest or remote connector can invoke inference.

## HTTP and CLI

`GET /openapi.json` describes the authenticated caller's JSON operations.
Call `POST /api/v1/{name}` with an object of named parameters. Send an empty
object for calls with no arguments. The transport validates argument types
and the coordinator applies operation-specific bounds and permissions.

Point the CLI at an approved origin with `--url` or `UIF_OPERATIONS_URL` and
provide the bearer through `UIF_OPERATIONS_TOKEN`.

```sh
python -m uif.ops_cli list
python -m uif.ops_cli get_system_status
python -m uif.ops_cli get_pull_request --number 42
```

The CLI derives flags from the caller's authenticated schema. Integer and
Boolean flags accept JSON scalars. Array and object flags accept JSON values.
String arguments are passed as text. Successful calls print one JSON object.

## Events and MCP

`GET /api/v1/events` accepts a browser session or a machine token with
`events` scope. Supply `after` for the initial cursor and `Last-Event-ID` to
resume. When both are present, the header takes precedence. If the named
`gap` event arrives, close the stream, refresh the history and reconnect
with its current cursor. The server rechecks bearer and session credentials
during streaming.

Use an official MCP Python SDK v1 Streamable HTTP client with the private
`/mcp` URL and a bearer header. Call `initialize` before listing or invoking
tools. Ordinary MCP tools use the shared HTTP schemas and dispatcher. Administrative operations are excluded from machine MCP discovery and invocation. Private [input validators](desktop-qualification.md) use a separate, effect-free path. The protocol
endpoint is stateless, so a new connection reinitializes with the current
token and lists its available tools again. Independently replayable delivery
events are provided by the event stream.

The live transport has bounded request bodies, rate and concurrency limits.
The default coordinator installation leaves the optional listener disabled.
