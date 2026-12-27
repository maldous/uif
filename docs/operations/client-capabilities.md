# Client integration boundaries by product

This document maps the declared UIF project profiles to the currently documented client surfaces. It records documented boundaries only. It does not prove installation, current grants, live availability, client sign-in, telemetry, hosted calls or any project activation.

## Sources used

- Project profiles: `docs/agents/environment-profiles.json`
- Project boundaries: `docs/project-integration.md`
- Shared capability inventory: `docs/agents/skills-and-plugins.md`
- Delivery flow and limits: `docs/operations/business-as-usual.md`, `docs/agents/delivery-continuation.md`, `docs/local-inference.md`, `docs/operations/uif-publication-destinations.md`
- Portfolio structure: `docs/architecture.md`
- Gateway qualification source: `tools/delivery/gateway/quota.py`

## Shared client surfaces

Select by required capability, project permission and current availability.
This applies to every worker and reviewer, including Morgan. No particular
operator client, provider, account or model is a prerequisite for delivery.
Windmill is retired. Preserve historical job identities and receipts.

1. At pickup and before each independent request, refresh the eligible
   deployments in the existing shared pool. Use the current provider catalogue,
   account entitlement, quota, context, tool support and data boundaries.
   A newly discovered model can participate as soon as these checks pass.
   Discovery alone cannot establish cost, permission or compatibility.
2. Keep the pool unordered. An absent module, failed probe or exhausted
   account removes only the affected choices. Recheck unavailable choices
   through normal discovery. A reset needs current evidence. A client outage
   must not suspend unrelated providers, deterministic checks or publication.
3. With no eligible deployment, preserve the original and wait for the next
   native availability check. Never switch to paid fallback. If a request
   may have run, reconcile its original identity and effects before any
   further attempt. Availability elsewhere does not make replay safe.

These are acceptance requirements. Verify with independent provider loss,
new arrivals, total outage and recovery. Record live evidence separately
from simulations. See [UIF-1633](https://linear.app/maldous/issue/UIF-1633)
and [UIF-1658](https://linear.app/maldous/issue/UIF-1658).

These surfaces appear in current documentation for one or more products. Presence in documentation is not evidence that a live client is installed or currently authorized.

| Surface | Current documented boundary | Source paths |
| --- | --- | --- |
| Native Linear | Sole live intake for scope, dependencies, acceptance and durable coordination. A GitHub connection does not create another intake. | `docs/agents/skills-and-plugins.md`, `docs/architecture.md`, `docs/operations/business-as-usual.md` |
| GitHub/native Git | Read source and verify publication outcomes under the owning project's controls. Publication and destination verification remain separate from issue intake. | `docs/agents/skills-and-plugins.md`, `docs/agents/delivery-continuation.md`, `docs/operations/uif-publication-destinations.md` |
| Session controls | Use only the supported session-control surface actually exposed to the authorized owner. MCP shell execution does not imply session creation or resume rights. | `docs/agents/skills-and-plugins.md` |
| OpenCode via Itervox route | OpenCode runs as an isolated worker inside an Itervox OpenCode delivery route on the Foo host. The worker is restricted to read, edit and write within the scoped worktree and returns handoff text through the same route. Local inference is excluded from this effort (it is documented separately as “local inference” and not part of the OpenCode worker pool). | `docs/local-inference.md`, `docs/stock-products.md` |
| Shared hosted inference pool | Supports planning, edits, self-review and handoff within the OpenCode route. It is shared capacity, not a project selector or publication client. | `docs/local-inference.md`, `docs/stock-products.md` |

## Project profile map

| Product profile | Repository binding | Current documented client surfaces | Configuration boundary | Lifecycle boundary | Consent and verification boundary |
| --- | --- | --- | --- | --- | --- |
| UIF | `maldous/uif` | Native Linear intake, GitHub/native Git, eligible isolated execution. | Baseline `develop`; product instructions `AGENTS.md`; local sessions require verified Foo host, available local allowance, supported admission, project owner, shared-resource admission and current claim. | Native UIF pickup is standing project permission for fresh work from remote `develop`; one isolated worktree per issue; publication and destination verification are separate steps after implementation. | Verify current issue scope and ownership in Linear, candidate checks and publication destination separately. Self-review is sufficient but advisory. Source paths: `docs/agents/environment-profiles.json`, `docs/local-inference.md`, `docs/operations/business-as-usual.md`, `docs/agents/delivery-continuation.md`. |
| ANQR | `maldous/anqr-v3` | Native Linear intake, GitHub/native Git, eligible execution, shared policy and capability inventory. No separate ANQR client package is documented. | Baseline `develop`; follow current product `AGENTS.md`, toolchain pins and conformance contracts. | Use the owning project's existing review, publication and release rules; resolve repository, grant, publication destination and holds before admitting work. | Verify actual product instructions and later additions rather than inferring an ANQR-specific plugin or client. Preserve holds and current state. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/operations/business-as-usual.md`, `docs/project-integration.md`. |
| OffMenu | `maldous/offmenu` | Native Linear intake, GitHub/native Git, eligible execution, plus a documentation-only skill surface. | Baseline `develop`; `.agents/skills/offmenu-impeccable/SKILL.md` is documented as frontend guidance only and does not install an engine, hooks or server. | Existing acceptance evidence, publisher and production controls remain with OffMenu; resolve project-specific repository, grant, destination and holds before admitting work. | Distinguish the documentation-only skill from any executable client integration. Preserve separate publication and production custody. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/operations/business-as-usual.md`, `docs/project-integration.md`. |
| CircularQuay | `maldous/CircularQuay` | Native Linear intake, GitHub/native Git, eligible execution, plus portable product operations and UI metadata files. | Baseline `feature/initial-implementation` with an explicit bootstrap exception while `develop` is the empty initialization tree. `integrations/skills/cq/SKILL.md` and `agents/openai.yaml` describe operations and metadata only. | Revalidate the branch exception before any checkout or publication; resolve repository, grant, destination and holds before admitting work. | The documented files do not establish a client-plugin manifest, verified app binding or registry publication. Treat them as descriptions, not proof of an installed client surface. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/project-integration.md`. |
| CIX | `cix-project/cix` and `cix-project/cix-operations` | Native Linear intake, GitHub/native Git, eligible execution, with separate product and private-operations disclosure boundaries. | Baseline `develop`; repository isolation is explicit: public product and private operations remain separate. | Keep current state; no pause, start, restart, dispatch or transfer. Resolve product and private-operations destinations separately before any admitted work. | Product files called plugin are not evidence of an AI-agent plugin. Keep private operations material out of public packaging and preserve current holds. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/project-integration.md`. |
| Cloud infrastructure | `maldous/aldous-info-platform` | Native Linear intake, GitHub/native Git, authorized infrastructure capabilities, and existing infrastructure/provider adapters within the repository's own custody. | Ordinary source work starts from current remote `develop`; `main` remains the published infrastructure baseline; role kind `infrastructure-provider-adapter`; not a member of the five-product delivery matrix; public-safe config may live in the repository without exposing secrets. | Infrastructure assignment only; verify separately scoped destination and grant before publication. This role remains outside the five-product delivery matrix. | Distinguish infrastructure adapter work from the product delivery matrix. Public exports do not prove live equivalence, installed clients or provider authorization, and Cloud publisher verification remains separate and unverified here. Source paths: `docs/agents/environment-profiles.json`, `docs/agents/skills-and-plugins.md`, `docs/project-integration.md`, `docs/architecture.md`. |

## Configuration boundaries by executor profile

These are documented execution requirements, not proof that a client currently satisfies them.

| Executor profile | Documented boundary | Source path |
| --- | --- | --- |
| `cloud` | Requires an authorized environment, available reasoning and applicable project instructions. Optional connectors include native Git, GitHub, Linear. | `docs/agents/environment-profiles.json` |
| `foo_codex` | Optional profile. When selected, requires verified Foo host, available local allowance, supported session admission, project owner, shared-resource admission and current claim. | `docs/agents/environment-profiles.json` |
| `foo_mcp_user` | Historical profile only. Excluded from this rollout. | `docs/agents/environment-profiles.json` |
| `foo_mcp_root` | Historical profile only. Excluded from this rollout. | `docs/agents/environment-profiles.json` |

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
| Host operations | Verify the local Foo identity and the grant for the specific effect. A client login grants no system administration rights. | `AGENTS.md` |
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

## UIF-1720 Gateway qualification and model availability

The gateway qualification contract (SHA‑256 digest of the packaged `tool.json`) is now recorded in each deployment's `model_info` under the field `uif_qualification_contract_sha256`, as introduced in commit 9a459e8c and implemented in `tools/delivery/gateway/quota.py`. Admission requires that `contract_current()` confirms the recorded digest matches the current contract; otherwise the deployment is excluded. If the contract payload is malformed, `qualification_contract()` raises `ValueError` and no deployment may be admitted. Rows that are unmarked (missing the field) or stale (digest older than the current contract) must go through the `discover`/`qualify` cycle to be re‑qualified, after which the digest is updated.

Liveness, registration and eligibility each establish a distinct gate:
- **Liveness** – a model is live when it appears in the current provider catalog and its endpoints are operational (checked by the `openrouter`, `cloudflare`, `direct` probes in `availability()`).
- **Registration** – a deployment is registered when it is present in `llm_router.registry().deployments('uif-tools', source='named')` and its `litellm_params` are stored.
- **Eligibility** – a route is eligible when it is registered, has a current qualification digest, an active external binding (if applicable), and is not held or stale; `ready_routes()` and `external_binding_ready()` enforce this.

The shared alias (e.g. `uif-tools`) is distinct from the actual backing model. The alias is what the deployment identifier uses, while the backing model is the concrete model name resolved by `identity()` in `quota.py`. Confusing the two can cause admission mismatches because the qualification digest is tied to the alias, whereas the runtime uses the resolved model.

## Scope note

This document is limited to documented client integration boundaries by product. It does not change project behavior, activate any route or qualify any client for live use.
