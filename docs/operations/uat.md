# Local Playwright evidence for UAT

The acceptance owner supplies the authoritative repository, branch, full Git
commit ID, build artifact SHA-256 and deployment identity. Keep those values
and the resulting index SHA-256 with the original acceptance receipt. The
[acceptance source](sources.md) separately evaluates the owner's
reviewed verdict, current target and validity interval.

## Create and verify an index

Capture only authorised test material. Keep the evidence directory outside the
checkout, build outputs and all served directories. Use an owner-only directory
and set `umask 077` before capture. Stop the capture before indexing. Use
relative filenames within that directory for every file you intend to retain.
The tool accepts reports in HTML, JSON or XML, screenshots in PNG, JPEG or
WebP, video in WebM or MP4, and Playwright trace ZIPs.

From the repository root in Bash, set the variables from the owner's exact
target and capture. Use the same artifact value spelling as the receipt, with
a `sha256:` prefix only when the receipt uses it.

```bash
target=(--root "$UIF_UAT_ROOT" --repository "$UIF_UAT_REPOSITORY"
  --branch "$UIF_UAT_BRANCH" --revision "$UIF_UAT_REVISION"
  --artifact "$UIF_UAT_ARTIFACT_SHA256" --deployment "$UIF_UAT_DEPLOYMENT")
python3 tools/operations/uat.py index "${target[@]}" \
  --report report.json --screenshot test-results/desktop.png \
  --video test-results/review.webm --trace test-results/trace.zip
python3 tools/operations/uat.py verify "${target[@]}" \
  --index-sha256 "$UIF_UAT_INDEX_SHA256"
```

Use the reported digest from indexing as `UIF_UAT_INDEX_SHA256` and retain it
independently of the evidence directory. Supply the current target from its
authoritative source when verifying. Both commands print a digest, file count
and byte count. The private `uat-index.json` records the bound target and each
selected relative filename, type, size and SHA-256. Verification checks the
recorded digest and each file's contents. Indexing creates a new index once per
directory. For a new or superseded capture, retain the original and use a new
directory.

Supply at least one file and at most 64. The combined limit is 512 MiB, with
128 MiB per file and 64 MiB per trace. Use ASCII letters, digits, underscores,
hyphens and dots in filenames and directory components. Start each component
with a letter or digit. Keep every component owner-only and use ordinary
files with a single filesystem link. Extra unindexed files fall outside the
verified evidence set.

## View an approved trace locally

Open traces only with permission to view the underlying test data. Traces can
hold screenshots, source, requests and responses. Use the reviewed local
Playwright installation in an isolated workstation or browser session with
network access restricted to loopback. Browse the trace through the local
viewer for the duration of the review.

The verified Playwright CLI version is `1.65.0-alpha-2026-10-30`. Point
`UIF_PLAYWRIGHT_CLI` at the absolute `playwright/cli.js` path in the existing
trusted installation. The command checks the version before use and runs the
installed CLI directly.

```bash
python3 tools/operations/uat.py view-trace "${target[@]}" \
  --index-sha256 "$UIF_UAT_INDEX_SHA256" --trace test-results/trace.zip \
  --playwright-cli "$UIF_PLAYWRIGHT_CLI"
```

Open the printed `127.0.0.1` address in the isolated session if the browser
does not open automatically. The viewer receives one verified ZIP in a
temporary private directory and listens on a temporary loopback port. Stop it
with Ctrl-C when finished. The tool removes the temporary copy on normal
exit or interruption. Keep the original capture and manifest with the
authorised owner.

Successful local verification establishes the binding and integrity of the
selected bytes. Live preview isolation, project permission and UAT completion
depend on observations and approval from the acceptance owner.
