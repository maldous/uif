#!/usr/bin/env bash
# Run with the repository's pinned Lean 4.36.0 toolchain on PATH.
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")" && pwd)
upstream=$(cd -- "$root/../lean" && pwd)
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
test "$(git hash-object "$root/../../specification/rc4.2-proposed-catalogue.json")" = 5536de6da12f7cb0d86d8ce1dbf2e33ea11dd3e0
lean --version | grep -Fq 'Lean (version 4.36.0,'
(cd "$root"; sha256sum -c SHA256SUMS)
cp -t "$scratch" "$upstream"/{*.lean,lakefile.toml,lean-toolchain}
names=()
for file in "$root"/*/*.lean; do
  name=$(basename "${file%.lean}")
  test ! -e "$scratch/$name.lean"
  cp "$file" "$scratch/$name.lean"
  printf '\n[[lean_lib]]\nname = "%s"\n' "$name" >> "$scratch/lakefile.toml"
  names+=("$name")
done
for name in "${names[@]}"; do printf 'import %s\n' "$name"; done > "$scratch/GreenfieldCheckpointReplay.lean"
printf '\n[[lean_lib]]\nname = "GreenfieldCheckpointReplay"\n' >> "$scratch/lakefile.toml"
cd "$scratch"
lake build GreenfieldCheckpointReplay
for name in "${names[@]}"; do
  lake env lean -DwarningAsError=true "$name.lean" > "$name.audit"
  if grep -F 'sorryAx' "$name.audit"; then
    echo "unapproved sorryAx in $name" >&2; exit 1
  fi
done
lake env leanchecker --fresh GreenfieldCheckpointReplay
echo "GREENFIELD_CHECKPOINT_FRESH_KERNEL_PASS (${#names[@]} detached modules)"
