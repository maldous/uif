# Client integration boundaries by product

This document maps the declared UIF project profiles to the currently documented client surfaces. It records documented boundaries only. It does not prove installation, current grants, live availability, client sign-in, telemetry, hosted calls or any project activation.

## Sources used

- Project profiles: `docs/agents/environment-profiles.json`
- Project boundaries: `docs/project-integration.md`
- Shared capability inventory: `docs/agents/skills-and-plugins.md`
- Delivery flow and limits: `docs/operations/business-as-usual.md`, `docs/agents/delivery-continuation.md`, `docs/local-inference.md`, `docs/operations/uif-publication-destinations.md`
- Portfolio structure: `docs/architecture.md`

## Shared client surfaces

These surfaces appear in current documentation for one or more products. Presence in documentation is not evidence that a live client is installed or currently authorized.

| Surface | Current documented boundary | Source paths |
| --- | --- | --- |
| Native Linear | Sole live intake for scope, dependencies, acceptance and durable coordination. A GitHub connection does not create another intake. | `docs/agents/skills-and-plugins.md`, `docs/architecture.md`, `docs/operations/business-as-usual.md` |
| GitHub/native Git | Read source and verify publication outcomes under the owning project's controls. Publication and destination verification remain separate from issue intake. | `docs/agents/skills-and-plugins.md`, `docs/agents/delivery-continuation.md`, `docs/operations/uif-publication-destinations.md` |
| Foo Codex session controls | Use only the supported session-control surface actually exposed to the authorized owner. MCP shell execution does not imply session creation or resume rights. | `docs/agents/skills-and-plugins.md` |
| Foo Workspace MCP | Deterministic host-command transport only when the connector schema, host, source and authorization are verified for the selected operation. | `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md` |
| Foo Workspace MCP | Deterministic host-command transport only when the connector schema, host, source and authorization are verified for the selected operation. | `docs/agents/skills-and-plugins.md`, `docs/agents/environment-profiles.json` |
| OpenCode via Itervox route | OpenCode runs as an isolated worker inside an Itervox OpenCode delivery route on the Foo host. The worker is restricted to read, edit and write within the scoped worktree and returns handoff text through the same route. Local inference is excluded from this effort (it is documented separately as “local inference” and not part of the OpenCode worker pool). | `docs/local-inference.md`, `docs/stock-products.md` |
| Shared hosted inference pool | Supports planning, edits, self-review and handoff within the OpenCode route. It is shared capacity, not a project selector or publication client. | `docs/local-inference.md`, `docs/stock-products.md` |

## Project profile map

| Product profile | Repository binding | Current documented client surfaces | Configuration boundary | Lifecycle boundary | Consent and verification boundary |
| --- | --- | --- | --- | --- | --- |
| UIF | `maldous/uif` | Native Linear intake, GitHub/native Git, Foo Codex, optional deterministic Foo MCP, OpenCode on Foo for ordinary work. | Baseline `develop`; product instructions `AGENTS.md`; local sessions require verified Foo host, available local allowance, supported admission, project owner, shared-resource admission and current claim. | Native UIF pickup is standing project permission for fresh work from remote `develop`; one isolated worktree per issue; publication and destination verification are separate steps after implementation. | Verify current issue scope and ownership in Linear, candidate checks and publication destination separately. Self-review is sufficient but advisory. Source paths: `docs/agents/environment-profiles.json`, `docs/local-inference.md`, `docs/operations/business-as-usual.md`, `docs/agents/delivery-continuation.md`. |
| ANQR | `maldous/anqr-v3` | Native Linear intake, GitHub/native Git, Foo Codex, optional deterministic Foo MCP, shared policy and capability inventory. No separate ANQR client package is documented. | Baseline `develop`; follow current product `AGENTS.md`, toolchain pins and conformance contracts. | Use the owning project's existing review, publication and release rules; resolve repository, grant, publication destination and holds before admitting work. | Verify actual product instructions and later additions rather than inferring an ANQR-specific plugin or client. Preserve holds and current state. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/operations/business-as-usual.md`, `docs/project-integration.md`. |
| OffMenu | `maldous/offmenu` | Native Linear intake, GitHub/native Git, Foo Codex, optional deterministic Foo MCP, plus a documentation-only skill surface. | Baseline `develop`; `.agents/skills/offmenu-impeccable/SKILL.md` is documented as frontend guidance only and does not install an engine, hooks or server. | Existing acceptance evidence, publisher and production controls remain with OffMenu; resolve project-specific repository, grant, destination and holds before admitting work. | Distinguish the documentation-only skill from any executable client integration. Preserve separate publication and production custody. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/operations/business-as-usual.md`, `docs/project-integration.md`. |
| CircularQuay | `maldous/CircularQuay` | Native Linear intake, GitHub/native Git, Foo Codex, optional deterministic Foo MCP, plus portable product operations and UI metadata files. | Baseline `feature/initial-implementation` with an explicit bootstrap exception while `develop` is the empty initialization tree. `integrations/skills/cq/SKILL.md` and `agents/openai.yaml` describe operations and metadata only. | Revalidate the branch exception before any checkout or publication; resolve repository, grant, destination and holds before admitting work. | The documented files do not establish a client-plugin manifest, verified app binding or registry publication. Treat them as descriptions, not proof of an installed client surface. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/project-integration.md`. |
| CIX | `cix-project/cix` and `cix-project/cix-operations` | Native Linear intake, GitHub/native Git, Foo Codex, optional deterministic Foo MCP, with separate product and private-operations disclosure boundaries. | Baseline `develop`; repository isolation is explicit: public product and private operations remain separate. | Keep current state; no pause, start, restart, dispatch or transfer. Resolve product and private-operations destinations separately before any admitted work. | Product files called plugin are not evidence of an AI-agent plugin. Keep private operations material out of public packaging and preserve current holds. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/project-integration.md`. |
| Cloud infrastructure | `maldous/aldous-info-platform` | Native Linear intake, GitHub/native Git, Foo Codex, optional deterministic Foo MCP user/root, and existing infrastructure/provider adapters within the repository's own custody. | Ordinary source work starts from current remote `develop`; `main` remains the published infrastructure baseline; role kind `infrastructure-provider-adapter`; not a member of the five-product delivery matrix; public-safe config may live in the repository without exposing secrets. | Infrastructure assignment only; verify separately scoped destination and grant before publication. This role remains outside the five-product delivery matrix. | Distinguish infrastructure adapter work from the product delivery matrix. Public exports do not prove live equivalence, installed clients or provider authorization, and Cloud publisher verification remains separate and unverified here. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/project-integration.md`, `docs/architecture.md`. |

## Configuration boundaries by executor profile

These are documented execution requirements, not proof that a client currently satisfies them.

| Executor profile | Documented boundary | Source path |
| --- | --- | --- |
| `cloud` | Requires an authorized environment, available reasoning and applicable project instructions. Optional connectors include native Git, GitHub, Linear and Foo MCP user/root. | `docs/agents/environment-profiles.json` |
| `foo_codex` | Requires verified Foo host, available local allowance, supported session admission, project owner, shared-resource admission and current claim. | `docs/agents/environment-profiles.json` |
| `foo_mcp_user` | Deterministic host-command surface as checkout owner; no reasoning or session control is provided by this profile. | `docs/agents/environment-profiles.json` |
| `foo_mcp_root` | Privileged transport with specific host authorization; repository commands still run as the verified checkout owner. | `docs/agents/environment-profiles.json` |

## Lifecycle boundaries

Current documentation separates product behavior from proposed or unverified future use.

### Documented current behavior

- Linear is the sole live intake surface for eligible work and durable coordination. Source: `docs/agents/skills-and-plugins.md`, `docs/operations/business-as-usual.md`.
- The shared UIF local route runs Itervox with OpenCode in an isolated worktree and limited writable roots for ordinary UIF work. Source: `docs/local-inference.md`.
- Planning, edits, self-review and handoff occur through the same OpenCode route; publication, destination verification and settlement remain separate deterministic operations. Source: `docs/local-inference.md`, `docs/agents/delivery-continuation.md`.
- Review is advisory; self-review is sufficient. Source: `docs/operations/business-as-usual.md`, `docs/agents/delivery-continuation.md`.

### Documented proposals, cautions or non-proof statements

- Environment profiles declare operating profiles and required capability identifiers; they do not assert installed capabilities, live status, intake or scheduler behavior. Source: `docs/agents/environment-profiles.json`.
- Skills and plugin inventories are capability maps, not installation manifests. Source: `docs/agents/skills-and-plugins.md`.
- The architecture diagram describes required acceptance outcomes and is not itself service qualification. Source: `docs/architecture.md`.
- Stock-product comparison and hosted pool notes are evidence records and route qualifications, not proof that a given product profile currently has a live client admitted. Source: `docs/stock-products.md`.

## Consent and verification boundaries

| Boundary | Current documentation | Source paths |
| --- | --- | --- |
| Consent to work | Use the current Linear issue to confirm scope, ownership, blockers, holds and acceptance before acting. | `docs/agents/delivery-continuation.md`, `docs/operations/business-as-usual.md` |
| Consent to host operations | Foo Workspace MCP use requires verified connector schema, host authorization, exact source and original receipt for the selected operation. | `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md` |
| Consent to publication | Follow the owning project's existing publication and release rules; publication authority is distinct from editing authority. | `docs/operations/business-as-usual.md`, `docs/agents/delivery-continuation.md`, `docs/operations/uif-publication-destinations.md` |
| Verification of completion | Settlement follows destination verification, not merely a local edit, commit, review note or issue-state transition. | `docs/agents/delivery-continuation.md`, `docs/operations/uif-publication-destinations.md`, `docs/local-inference.md` |

## Missing evidence

The following evidence is not established by the current source documents and remains missing unless verified separately at the destination or in the selected environment.

- No current document proves a live client is installed, signed in or authorized for any specific product profile.
- No current document maps a distinct executable client binary or hosted tenant to each non-UIF product profile.
- No current document proves ANQR, OffMenu, CircularQuay, CIX or Cloud currently use the shared UIF OpenCode route in live operation.
- No current document proves a project-specific plugin, app registration or client-manifest installation for ANQR, OffMenu, CircularQuay or CIX.
- No current document proves current telemetry behavior, retention settings or hosted data-plane boundaries for any product client.
- No current document proves present-day publication grants, destination credentials or release authority for each product; those must be verified per issue and destination.
- No current document proves that any capability listed as optional in `docs/agents/environment-profiles.json` is installed in the selected environment.
- No current document proves that portable metadata files such as `integrations/skills/cq/SKILL.md` or `agents/openai.yaml` correspond to a live registered client integration.

## Scope note

This document is limited to documented client integration boundaries by product. It does not change project behavior, activate any route or qualify any client for live use.