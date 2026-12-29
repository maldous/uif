# Qualify local Operations hosts

The desktop owner can use this fixture to compare the bundled Codex app-server
and the standalone CLI against the same Operations contract. Each host gets
a separate synthetic journal and loopback listener. Every connection starts
a fresh process in a temporary home with only the fixture MCP configuration.
The check requests an ephemeral read-only thread and sends no model turn.
It never opens the signed-in desktop client or changes its configuration.

## Run the fixture

Use a clean reviewed checkout, Python 3.12 with the
[optional Operations libraries](packaging.md), and the private web distribution
from the reviewed UI source. The default Foo executables are
`/usr/lib/chatgpt/resources/codex` and `/bin/codex`. Both must already be
installed. From the repository root, run

```sh
PYTHONPATH=src python3 -B tools/operations/desktop_acceptance.py web/dist
```

The path may instead point to an equivalent private fixture build. The check
uses the checkout's HEAD as the synthetic release. It does not qualify a
packaged installation or inspect a running coordinator. No account sign-in,
external endpoint, production credentials or user configuration are needed.

## Read the result

Require a successful exit and one JSON record for each host. Keep the
revision and both host versions with the private qualification evidence.

- Each connection must list exactly five reads. The status and sampled intake
  finding must match the fixture. The operation, issue and timeline must match
  the journal and private HTTP projections. The Linear adapter stays disabled.
- Between connections the fixture increments the scan count and sets an
  unrecognised synthetic error on the operation. The next connection must
  retain the intake finding ID, link the new delivery finding to the original
  operation and issue, and return only the error class. Private marker text
  in a tool response fails the check.
- Both connections must deny history outside the selected grant, restart and
  confirmation. Revoking the fixture grant must cause the connected host to
  request authentication and the HTTP client to receive 401.

If either host fails, preserve the failed stage and version. Check the existing
host installation and fixture environment before repeating the test in fresh
temporary homes. Keep actual desktop discovery, signed-in conversation and
recovery acceptance separate. Follow the [field guide](README.md) with the
responsible owner for those checks.

## Validate all command inputs locally

The validation set combines the Operations contract and administrative
definitions, counting shared names once. Each `validate_<name>` tool checks
one input shape. It returns no input values, credential, approval or live
target data. Success sets `inputs_valid` to true and leaves
`target_verified`, `authorized` and `executed` false. Supply synthetic
examples only. Confirmation checks accept the literal
`synthetic-confirmation-only`. They cannot consume an approval.

Use the reviewed source with the pinned Operations dependencies and a local
CPython 3.12 interpreter. Run both host checks from the repository root.

```sh
PYTHONPATH=src python3 -B tools/operations/validate_capabilities.py bundled
PYTHONPATH=src python3 -B tools/operations/validate_capabilities.py standalone
```

Each run starts a temporary loopback fixture with an isolated journal and
a five-minute validation grant. Both discovery and calls check the admin
machine role, exact validator scope, loopback peer and loopback hostname.
The fixture checks valid and malformed arguments, rejects raw command
calls, verifies revocation and removes its temporary home. The public
listener does not register validators.

For a separate local conversation, `tools/operations/validation_stdio.py`
offers only these pure checks on standard input and output. It needs no
credential or connection to a running coordinator. Scope it to the dedicated
validation workspace. Verify the actual conversation can discover and invoke
the tools after loading that workspace. The observer's live read grant and
the validation workspace are separate. Neither one can grant administrative
execution or prove an operational change.
