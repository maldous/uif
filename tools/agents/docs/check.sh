#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cd "${1:?supply a checkout root}"
python3 "$here/catalog.py" . check
markdownlint-cli2 --config "$here/.markdownlint-cli2.jsonc" docs/agents/index.md
lychee --offline --include-fragments --no-progress docs/agents/index.md
agnix AGENTS.md || echo 'Review agent diagnostics before adoption' >&2
