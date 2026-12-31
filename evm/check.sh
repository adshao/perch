#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Prove a contract's runtimes from its pinned records, then try to break the proof.
# Usage: bash evm/check.sh vault|multivault|lockvault
set -euo pipefail
cd "$(dirname "$0")/.."
name=${1:?name a contract, such as vault}
steps=evm/$name/bytecode
[[ -f $steps/prove.py ]] || { echo "no contract named $name" >&2; exit 2; }
export PYTHONPATH=$PWD/evm/prover:$PWD/$steps
tools=$(python3 -c "import core; print(core.TOOLS)")
[[ -x $tools/antt-core ]] || { echo "run make tools first" >&2; exit 2; }
mkdir -p evm/build
out=$(mktemp -d "$PWD/evm/build/$name.XXXXXXXX")
echo "Results in $out"
python3 "$steps/prove.py" "$out/proof"
# The checks below only read the proof, so they run side by side.
python3 evm/prover/mutate.py "$out/proof" >"$out/mutate.log" 2>&1 &
mutate=$!
status=0
for step in exercise planted mistakes; do
  [[ $step != mistakes || -f evm/$name/mistakes.json ]] || continue
  # A contract may bring its own version of a step.
  file=$steps/$step.py
  [[ -f $file ]] || file=evm/prover/$step.py
  python3 "$file" "$out/proof" || status=1
done
wait "$mutate" || status=1
cat "$out/mutate.log"
((status)) && echo "$name FAILED" || echo "$name passed"
exit "$status"
