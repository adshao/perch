#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build the sample projects with the tool, and compare each with the same contract in Solidity.
# `lists` has the lists of all types, and `test` has everything else.
# It needs Foundry, and Rattle's compiler: see ../compiler/mir.sh.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p ../build
out=$(mktemp -d ../build/tool.XXXXXXXX)
out=$(cd "$out" && pwd)
echo "Results in $out"
export FOUNDRY_DISABLE_NIGHTLY_WARNING=1
jobs=()
for name in test lists; do for how in better plain; do
  # Only the sample uses CLZ. All else has to run on Cancun.
  evm=$([[ $name == test ]] && echo osaka || echo cancun)
  v=$name-$how
  cp -R "$name" "$out/$v"
  cat >"$out/$v/foundry.toml" <<T
[profile.default]
src = "solidity"
test = "solidity"
out = "forge"
solc = "0.8.26"
evm_version = "$evm"
via_ir = true
optimizer = true
gas_limit = 9000000000
fs_permissions = [{ access = "read", path = "./" }]
[profile.default.fuzz]
runs = 3000
T
  (
    cd "$out/$v"
    options=()
    [[ $how == plain ]] && options=(--plain)
    python3 "$OLDPWD/perch.py" build . ${options[@]+"${options[@]}"}
    ARTIFACT=out/I$([[ $name == test ]] && echo Sample || echo Lists).json forge test -vvv >test.log 2>&1
  ) &
  jobs+=($!)
done; done
status=0
for job in "${jobs[@]}"; do wait "$job" || status=1; done
for v in {test,lists}-{better,plain}; do
  echo "$v:"
  grep -E '^Error|^\[(PASS|FAIL)|emit (Gas|Which|Different|Rate)' "$out/$v/test.log" || tail -30 "$out/$v/test.log"
done
exit $status
