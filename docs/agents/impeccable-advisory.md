# Advisory design review with Impeccable

This proposal covers visual design review. The shared documentation maintainer
curates it. The AI skills owner retains the skills inventory. Project owners
choose the surfaces and accept their design results. Existing project guidance
and accepted pins apply until independently reviewed.

## Tested reference

Impeccable 4.13.22 is the shared tested reference. The isolated tooling
review exercised static detection and synthetic live boot on fixtures.
The UIF Operations team also used 4.13.22 to inspect the actual local web
presentation included in [UIF PR 660](https://github.com/maldous/uif/pull/660).
The UIF Operations review demonstrates explicit use. Automatic selection
across projects and clients remains unverified.

## Portfolio applicability

| Project | Repository and selected surfaces | Project evidence and open decisions |
| --- | --- | --- |
| UIF | `maldous/uif` includes the Operations workbench and showcase. Other UIF surfaces include docs, diagrams and CLI output. The UIF profile separately lists `maldous/uif-mcp`. | Operations has local 4.13.22 evidence from the PR 660 review. Its owner retains visual acceptance. MCP repository presentation applicability is unverified. Its profile binding establishes repository scope only. |
| OffMenu | `maldous/offmenu` has an existing web app and approved product and design records. | Preserve the documentation-only 4.6.0 pin under OffMenu's provenance record. Existing live configuration is source evidence. UI holds and decisions about a newer pin or live mode stay with the OffMenu owner. |
| Circular Quay | `maldous/CircularQuay` has web, native CLI and documentation surfaces. | Follow the web brief and preserve the selected brand. Configuration and critiques establish prior review scope. Current live-mode qualification is unknown. |
| ANQR | `maldous/anqr-v3` has docs, demos and product artefacts. `maldous/anqr-i18n` supplies translations. Review their wording in representative product layouts when selected. | The project instructions reference Impeccable for presentation. Preserve the QR and product contracts. Tool pin and real live-mode use are unverified. |
| CIX | `cix-project/cix` covers product CLI, SDK and docs. `cix-project/cix-operations` has separate operations docs and source. `maldous/colour-index-compression` is the historical research reference. Its presentation scope is existing docs, diagrams and CLI output. | Product instructions refer to selected presentation work. Operations applicability depends on the actual surface. Live-mode evidence is unverified for both repositories. |
| Cloud infrastructure | `maldous/aldous-info-platform` has a static site and supporting docs. | Its checkout instructions reference Impeccable for relevant visual work. Keep local visual review and publishing authority separate. Live-mode evidence is unverified. |
| Calculus | `maldous/calculus` has documents, diagrams and CLI or report output. | No web surface or live-mode evidence was established. Editorial applicability confers no proof work authority. The proof pause remains in force. |

The [reviewed UIF profiles](https://github.com/maldous/uif/blob/cd5f55852dbd703454061ca2d614b9749986bcf4/docs/agents/environment-profiles.json)
identify portfolio role bindings. The matrix also records related translation,
historical research and Calculus repositories without changing their custody.
A repository binding alone establishes neither a presentation surface nor
visual acceptance. USF V3 and Atlas are retired and outside this matrix.

## Record a scoped review

Use the project's accepted product and design records. On a real web
surface, check the selected task, responsive layout, keyboard interaction
and relevant accessibility with representative fixtures. Record detector
findings and rendered observations separately. For documents, diagrams and
CLI output, inspect the actual artefact for readability and accessibility.
Web-only checks are inapplicable to those surfaces. If the selected work has
no human-facing presentation, mark visual design review inapplicable. Use
the existing artefact where one is available.

Record the source revision, surface, tool version, fixture, observations and
owner disposition with the project's existing design evidence. Mark missing
rendered results as unknown. Keep private evidence in its authorised project.

This advisory applies to design review only. Release-quality planning remains
separate and the Calculus proof pause remains in force.
