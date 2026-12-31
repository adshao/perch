#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Get AnTT, Rattle and x86-model as Anthropic published them, and apply this project's changes to them.
# Usage: bash upstream/fetch.sh [--force]
# PERCH_UPSTREAM names another copy of the repository, such as a folder on this computer.
# It makes the folders antt, rattle and x86-model, which Git ignores here. --force replaces them.
set -euo pipefail
cd "$(dirname "$0")/.."
commit=3237c1496bb7566637d2bacf51c67d8c984d4e56
from=${PERCH_UPSTREAM:-https://github.com/anthropics/rattle.git}
patch=$PWD/upstream/perch.patch
folders=(antt rattle x86-model)
stamp="$commit $(git hash-object "$patch")"
if [[ -f upstream/.fetched && $(<upstream/.fetched) == "$stamp" && ${1:-} != --force ]]; then
  echo "antt, rattle and x86-model are here already"
  exit
fi
for folder in "${folders[@]}"; do
  [[ ! -e $folder || ${1:-} == --force ]] || { echo "$folder is from another version. To replace it: bash upstream/fetch.sh --force" >&2; exit 1; }
done
work=$(mktemp -d "$PWD/upstream/fetch.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
git init -q "$work"
git -C "$work" fetch -q --depth 1 "$from" "$commit"
git -C "$work" checkout -q FETCH_HEAD
git -C "$work" apply --whitespace=nowarn "$patch"
rm -f upstream/.fetched
for folder in "${folders[@]}"; do
  # What Cargo has built stays, so that it need not build everything again.
  if [[ $folder == antt && -d antt/target ]]; then mv antt/target "$work/antt/target"; fi
  rm -rf "$folder"
  mv "$work/$folder" "$folder"
done
echo "$stamp" >upstream/.fetched
echo "Made antt, rattle and x86-model from $commit and upstream/perch.patch"
