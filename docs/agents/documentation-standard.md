# Maintaining the instruction index

UIF maintains the generator and shared vocabulary. The repository owner selects
local guides and keeps its product rules in AGENTS.md. Preserve nested rules,
privacy boundaries, existing reviews and any stricter project requirements.
A project using a different executor keeps its own toolchain.

## Discovery

Read the applicable environment instructions and project AGENTS.md first.
The index presents required instructions, scoped references and active decisions.
It intentionally excludes examples, snapshots, private work logs and general
corpus files by default. Consult mandatory historical contracts through the
project entrypoint. For wider searches use repository-docs-review with explicit
tracked scopes and an immutable revision. Never combine private indexes.

## Current guidance and archive

Use one descriptive title per guide. Open with the task and its scope, then
state the owner, relevant preconditions, steps, observable result and response
to failure. Link to the canonical procedure instead of copying it. State the
effective rule in the present tense. Verify names, links and commands against
the selected source. Treat deployment, permissions and acceptance as distinct
observations. Avoid dates, issue transcripts and incident narratives in normal
guidance. An unresolved hold remains active until its owner resolves it.

Keep one archive gateway per project. Place superseded guides and dated
observations under docs/archive or the project's existing equivalent. Retain
the source identity and approval boundaries. Keep immutable, legally required,
generated and path-bound material intact. Exclude it from routine retrieval.
Check links and preserve stable targets when moving files. Test archive
exclusion and confirm the current entrypoint is first in fresh searches.

## Coordinating policy versions

Match each overlay to the tools from its reviewed UIF version. During the
2.1.1 transition, use the existing 2.1.0 checkout for projects still pinned
to 2.1.0. Keep that checkout available until its last consumer migrates.
Run the new tools against a clean candidate containing the matching policy
reference, guide and catalogue before changing any installed pointer. Verify
the index, links, export, brief and search. A version mismatch must stop the
affected check. Do not rewrite a project pin just to satisfy a newer tool.

## Updating an overlay

In docs/agents/catalog.json use schema 1, the exact GitHub repository, role
and policy version from the environment profile, a short boundary statement
and a guides object mapping stable lowercase IDs to tracked Markdown paths.
Review changes to scope with the owner. Stable record IDs use repository/ID.
New decisions use docs/adr/NNNN-slug.md and the [MADR template](decision-template.md).
Use current_decisions only for explicit four-digit IDs with an accepted,
adopted, active or current status. Omission selects no decisions. Preserve IDs. Put exactly
one status in the header before any section. Remove a superseded decision
from the active selection and record which clauses its replacement governs.
A review candidate cannot change a hold. Implementation and runtime receipts need separate evidence.

When the project carries a policy reference, match its repository, role and
required version to the overlay. In an indexed reference guide, identify the
version as `UIF operating policy X.Y.Z`. Link other guides to that reference
so they cannot drift independently. Use source-relative Markdown links in ADR
status lines. The brief resolves them at the selected commit.

Run these commands from a reviewed UIF checkout with the target directory in
PROJECT. Stage new source guides before generation. Review generated changes.

```sh
python3 tools/agents/docs/catalog.py "$PROJECT" write
python3 tools/agents/docs/catalog.py "$PROJECT" check
```

For the full local check use [the tooling instructions](../../tools/agents/docs/README.md).
Run on each documentation change. Fix the source of any drift and regenerate.
Use export for machine-readable records and brief for a ChatGPT Project handoff
only after committing. Both print to stdout. Keep output within the authorised
repository audience. Verify the exact revision is accessible to the recipient
before using the brief. Confirm the selected policy digest, project scope and
retained holds in a fresh session. Record adoption separately in Linear.
