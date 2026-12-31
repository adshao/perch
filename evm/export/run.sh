#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check a contract with Rattle and compare its MIR with the pinned records.
# Usage: bash evm/export/run.sh vault|multivault|lockvault [--update]
# RATTLE_CONTAINER and RATTLE_DIR name a container with a built compiler.
set -euo pipefail
cd "$(dirname "$0")/../.."
name=${1:?name a contract, such as vault}
box=${RATTLE_CONTAINER:-perch}
dir=${RATTLE_DIR:-/work/rattle}
[[ -f evm/$name/src/main.rt ]] || { echo "no contract named $name" >&2; exit 2; }
mkdir -p evm/build
out=$(mktemp -d "$PWD/evm/build/$name-export.XXXXXXXX")
echo "Results in $out"
inside() { docker exec -i -w "$dir" "$box" bash -c 'export PATH=/root/.cargo/bin:$PATH; python3 - "$@"' _ "$@"; }
scratch=$(docker exec "$box" mktemp -d /tmp/export.XXXXXXXX)
docker exec "$box" rm -rf "$dir/$name"
docker cp -q "evm/$name" "$box:$dir/$name"
inside "$name" "$scratch/result" <evm/export/export.py
docker cp -q "$box:$scratch/result/." "$out/"
python3 evm/prover/mir.py "$name" "$out/program.mir" "${@:2}"
if [[ -f evm/$name/mistakes.json ]]; then
  inside "$name" <evm/export/mistakes.py
fi
