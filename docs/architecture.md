# UIF architecture and interfaces

See the [state-machine map](architecture/state-machines/README.md) for scoped transitions.
Use the [policy manifest](agents/uif-worker-policy.json) to verify the selected policy.

## Execution domains and roles

Five fixed project roles cover UIF, OffMenu, CIX, ANQR and Circular Quay. Each has
its own authorized Cloud Git checkout, CPU and storage, independent of Foo.
The sixth Cloud infrastructure role owns the explicitly assigned
maldous/aldous-info-platform source and infrastructure/provider adapters, outside
the five-product delivery matrix. Existing live-site/publisher custody remains
separate. Fixed roles are logical assignments, not
immutable processes, dedicated physical hardware or guaranteed capacity.

Authorized project owners use their available GitHub interfaces and Foo MCP
directly for deterministic work. MCP is optional execution capacity, not a
reasoning host or a mandatory checkout. Cloud work can continue when Foo is
unavailable. Reasoning allowance, tool access and host resources are separate
observations.

Morgan coordinates Foo-local Codex session creation and resumption through the
native tools actually available to Morgan. Project owners retain scope,
decisions, detailed status and delivery ownership. Native analysis workers,
Cloud durable roles, deterministic MCP jobs and Foo Codex sessions must not be
counted or described as interchangeable admissions.

Cloud-primary and combined operation follow the
[shared policy](agents/uif-worker-policy.md). Actual source, issue, owner,
operation and evidence identity remain continuous through a handoff; their
receipts retain their true execution origin.

## Authority map

| Surface | Authority | Boundary |
| --- | --- | --- |
| UIF requirements and owner | Common infrastructure obligations, integration, dependencies and reusable lessons | Shared parent governance; no invented API hierarchy or product-history migration |
| Product requirements and owner | Product scope, local acceptance and implementation | Self-contained operation with explicit optional parent integration |
| UIF repository | Common architecture, methodology and shared implementation contracts | No duplicate execution state, private payload export or competing runtime |
| Product repositories | Exact source, toolchain, checks and product implementation | Bind repository, commit and tree; a branch name alone is navigation |
| Stokowski | Admitted coding attempts, leases and workspace/resource scope | A temporary worker is not automatically an admitted attempt |
| LangGraph / LangChain | Selected finite decisions and checkpoints | Checkpoint persistence is not proof of an external effect |
| Windmill / backend | Actual operation, terminal receipt and child termination | Wrapper success is not accepted output |
| Existing integration / publisher | Reviewed source integration and authorized publication | Integration, release, served state and functional acceptance differ |
| Private evidence custodian | Original receipts, logs, data and access-controlled artifacts | Publish only permitted bounded references and hashes |

UIF must not require any product's checkout, data or build assets to function.
Product-local adapters can depend on that product when explicitly selected.
Shared third-party infrastructure dependencies remain legitimate parent
dependencies. Current source-role separation and deployment migration belong to
their existing owners; this document does not adopt a replacement package.

## Current Foo route and qualification limits

Use the [Windmill workspace guidance](agents/windmill-workspace.md). Its scoped
connection checkpoint identifies workspace `foo`, the generic Foo Workspace
interface, and script `u/admin/foo_root_jobs` with the runner arguments nested
under `args`. The fixed legacy wrapper is not retargeted by that connection.

A connection inventory does not establish a root grant, credential placement,
host execution, native roots, lock closure, capacity or runtime readiness.
Preserve original receipt namespaces. Active shared
infrastructure naming and bindings must be project-neutral under the current
requirement; the actual source/deployment migration stays with its integrator.
Do not infer a new account, grant or service transition from a name.

## Current consumer qualification

For a current unit, inspect only its actual producer, origin, handoff and
selected consumer where that dependency applies. Verify the consumer accepts the selected output type. Do not fabricate a
lease, native session, completed-native receipt or resolved model to satisfy a
consumer.

A real incompatibility belongs to the existing runtime/source owner with scoped
impact and independent review. Preserve original readers and pending operations;
do not build a second implementation or retry an uncertain effect.
