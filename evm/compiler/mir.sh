#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Compile crates to MIR in the container that has Rattle's compiler, with no proof.
# Usage: bash evm/compiler/mir.sh OUTPUT_FOLDER CRATE...
# Name each crate after those that it uses. Its folder is evm/CRATE, and `evm` is evm/library. NAME=FOLDER is a
# crate in another folder.
set -euo pipefail
cd "$(dirname "$0")/.."
out=${1:?name a folder}
shift
box=${RATTLE_CONTAINER:-perch}
dir=${RATTLE_DIR:-/work/rattle}
mkdir -p "$out"
scratch=$(docker exec "$box" mktemp -d /tmp/mir.XXXXXXXX)
names=()
for crate in "$@"; do
  from=${crate#*=}
  crate=${crate%%=*}
  names+=("$crate")
  [[ $from == evm ]] && from=library
  docker cp -q "$from" "$box:$scratch/src-$crate"
done
docker exec -i -w "$dir" "$box" bash -s "$scratch" "${names[@]}" <<'IN'
set -euo pipefail
scratch=$1
shift
bin=bazel-out/k8-fastbuild/bin
known=()
for crate in core std; do
  known+=(--interface "$bin/library/$crate/$crate.rti" --codegen-interface "$bin/library/$crate/$crate.rtc")
done
"$bin/rattle" mir --crate-name core --library-crates core --threads 4 --output "$scratch/core.rtm" library/core/src/lib.rt &
for crate in "$@"; do
  root=$scratch/src-$crate/src/lib.rt
  "$bin/rattle" interface --crate-name "$crate" --output "$scratch/$crate.rti" --codegen-output "$scratch/$crate.rtc" "${known[@]}" "$root"
  "$bin/rattle" mir --crate-name "$crate" --output "$scratch/$crate.rtm" "${known[@]}" "$root"
  known+=(--interface "$scratch/$crate.rti" --codegen-interface "$scratch/$crate.rtc")
done
wait
IN
for crate in core "${names[@]}"; do docker cp -q "$box:$scratch/$crate.rtm" "$out/$crate.rtm"; done
