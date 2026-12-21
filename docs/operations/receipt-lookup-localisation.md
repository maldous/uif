# Receipt lookup localisation boundary

This inventory covers the operator-facing text around `tools/delivery/evidence_lookup.py` and its user guide in `docs/operations/evidence-lookup.md`. The tool itself emits JSON for machines on standard output and one fixed command-line diagnostic on standard error. Localise only human guidance that an operator reads as explanatory prose or help text. Do not localise exact selectors, JSON keys, machine identifiers, repository names, scope names, receipt keys, statuses, exit codes or error payloads.

## Localisable and invariant text by location

| Location | Actual message or group | Safe to localise | Keep invariant |
| --- | --- | --- | --- |
| `tools/delivery/evidence_lookup.py:47` | `Expected one or more distinct exact selectors. See --help.` | Full sentence if operators are expected to read the diagnostic in another language. | Exit code `2`; exact selector spellings such as `--help`; behaviour that this path is a command-line error. |
| `tools/delivery/evidence_lookup.py:51` with module docstring line 1 | CLI description from `Read exact receipt metadata from the operator's configured evidence scope.` | Human-facing description text. | Tool path, JSON output contract and lookup semantics. |
| `tools/delivery/evidence_lookup.py:54-57` | Help text for `--pr` and `--run`: `publication receipt number in a single-prefix PR index`; `exact originating run in a scope that records run IDs as provenance` | Explanatory wording after the option names. | Option names `--pr`, `--run`; metavar `NUMBER`, `RUN_ID`; the exact underlying concepts `PR`, `run IDs`, `provenance`. |
| `docs/operations/evidence-lookup.md` title and prose | Operator instructions, cautions and interpretation text throughout the guide. | Narrative headings, paragraphs, table descriptions and examples when they describe process to a human. | Literal command examples unless intentionally duplicated as translated explanation; option spellings; JSON field names such as `state`, `freshness`, `snapshot`, `hits`, `truncated`; states `hit`, `miss`, `held`, `unavailable`; exact file paths, repository references, GraphQL field names and receipt naming patterns. |
| `docs/operations/evidence-lookup.md` selector table | Human descriptions in the `Value` column such as `Issue key such as` and `Positive PR number...` | Descriptive phrases around the examples. | Selector names in the `Selector` column; exact sample formats like `UIF-9`, `publish-next/pr-receipts/42.checks.json`, lowercase hex requirements and other machine-checked syntax. |
| `docs/operations/evidence-lookup.md` state table | Interpretation text for each state. | Explanation of what a state means to an operator. | State values `hit`, `miss`, `held`, `unavailable`; exit values `0`, `1`, `2`; the rule that JSON is on standard output for normal results and diagnostics are on standard error for command-line errors. |

## Translation boundary notes

- Treat selector names, JSON property names and example receipt keys as product interface text, not prose.
- Treat `hit`, `miss`, `held` and `unavailable` as stable machine-visible status values. Translate their surrounding explanation, not the values themselves.
- Keep issue keys, UUIDs, digests, source revisions, provenance IDs, repository names and paths unchanged.
- Keep examples that show exact syntax in monospace form even when surrounding prose is translated.
- The tool currently has one explicit operator diagnostic and several argparse-generated affordances such as `--help`. This note does not claim additional translated strings exist elsewhere.

## Representative localisation checks

These checks confirm layout and boundary handling only. They do not claim translated strings are already available.

### en-AU

- Confirm the current English guidance still distinguishes operator advice from exact interface tokens.
- Check examples keep Australian operators on the same invariant selector and status values.
- Verify punctuation or spelling updates in prose do not alter commands, JSON keys or receipt patterns.

### es-MX

- Review translated headings, prose and table explanations while keeping selectors such as `--issue` and statuses such as `miss` unchanged.
- Check long sentences around configuration and scope remain clear without translating receipt key examples or hex syntax.
- Confirm any translated diagnostic still tells the operator to use `--help` with that token unchanged.

### ar RTL

- Check right-to-left rendering does not reorder option names, issue keys, JSON keys, digests or receipt paths inside mixed-direction text.
- Keep code blocks, inline code and table cells containing identifiers isolated so selectors and paths remain readable left-to-right.
- Verify status values such as `held` remain exact Latin-script tokens even when the surrounding explanation is Arabic.

### ja-JP

- Check concise translated guidance still preserves the exact distinction between `--pr` and `--receipt-key`.
- Verify full-width punctuation or spacing is not introduced inside commands, JSON keys, digests or file names.
- Confirm explanatory text around exit codes and state meanings can be localised without changing the numeric codes or status values.
