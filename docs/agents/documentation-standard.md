# Maintaining the instruction index

UIF maintains the generator and shared vocabulary. The repository owner selects
local guides and keeps its product rules in AGENTS.md. Preserve nested rules,
privacy boundaries, existing reviews and any stricter project requirements.
A project using a different executor keeps its own toolchain.

## Discovery

Read the applicable environment instructions and project AGENTS.md first.
The generated index lists orientation material and decision history separately.
It intentionally excludes examples, snapshots, private work logs and general
corpus files by default. Consult mandatory historical contracts through the
project entrypoint. For wider searches use repository-docs-review with explicit
tracked scopes and an immutable revision. Never combine private indexes.

## Updating an overlay

In docs/agents/catalog.json use schema 1, the exact GitHub repository, role
and policy version from the environment profile, a short boundary statement
and a guides object mapping stable lowercase IDs to tracked Markdown paths.
Review changes to scope with the owner. Stable record IDs use repository/ID.
New decisions use docs/adr/NNNN-slug.md and the [MADR template](decision-template.md).
Keep old IDs. Record partial replacements explicitly. A review candidate cannot
change a hold. Implementation and runtime receipts need separate evidence.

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
