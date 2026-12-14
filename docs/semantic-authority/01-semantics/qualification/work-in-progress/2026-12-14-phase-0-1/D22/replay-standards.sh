#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
unset LEAN_PATH PYTHONOPTIMIZE
sha256sum --status -c SHA256SUMS
w=$(mktemp -d)
p="$PWD/prior.zip"
for d in d21 d20 d19;do
  python3 -m zipfile -e "$p" "$w/$d"
  p="$w/$d/prior.zip"
done
cmp "$w/d19/standards.log" standards.log
bash "$w/d19/replay-standards.sh" | tee "$w/project.txt"
sed '1s#^Replay directory .*#Replay directory <scratch>#' "$w/project.txt" | cmp - standards.log
echo 'Standards receipt matched after normalising the temporary path.'
