#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
unset LEAN_PATH PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1 LEAN_NUM_THREADS=3
sha256sum --status -c SHA256SUMS
w=$(mktemp -d)
echo "Scratch $w"
python3 -B -m zipfile -e prior.zip "$w/prior"
if [[ ${1:-} == --verify ]];then
 mkdir "$w/input"
 python3 -B get.py "$w/input"
 for f in evidence.csv parents.csv actions.csv scope.csv crosswalk.csv Crosswalk.lean catalogue.csv links.csv review.csv findings.csv;do cmp "$f" "$w/input/$f";done
 bash "$w/prior/replay.sh" --verify
 exit 0
fi
[[ $# == 0 || ${1:-} == --chain ]]
lean --version | grep '611c117bfaf7b7ae1cfcf246ce6fba31e8f509e9'
z3 --version | grep '4.13.3 '
prev=()
if [[ ${1:-} == --chain ]];then prev=(--chain);fi
bash "$w/prior/replay.sh" "${prev[@]}" >"$w/prior.log" 2>&1 & a=$!
(
 python3 -B kernel.py "$w" >"$w/kernel.log" 2>&1 || { tail -14 "$w/kernel.log";exit 1; }
 cp Emit.lean "$w/kernel/"
 (cd "$w/kernel"; LEAN_PATH=. lean -DwarningAsError=true --run Emit.lean) >"$w/decisions.tsv" || exit 1
 python3 -B solver.py "$w" >"$w/solver.log" || exit 1
 for f in decisions.tsv claims.smt2 solver.log kernel.log roots.tsv axioms.log;do cmp "$f" "$w/$f" || exit 1;done
 cat "$w/kernel.log" "$w/solver.log"
) & b=$!
failed=0
wait "$a" || failed=1
wait "$b" || failed=1
head -13 "$w/prior.log"
tail -2 "$w/prior.log"
[[ $failed == 0 ]]
echo 'D22 and inherited replay matched.'
