#!/usr/bin/env bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cd "${1:?supply a checkout root}"
python3 -B "$here/catalog.py" . check
python3 -B "$here/check_links.py" .
