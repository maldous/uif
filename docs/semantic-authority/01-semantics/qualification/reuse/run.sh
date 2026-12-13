#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
d=$(mktemp -d)
echo "Replay directory $d"
python replay.py "$d" z3 lean
python build.py "$d"
python evidence.py "$d"
python decisions.py "$d"
python verify.py "$d"
