#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build the sample project with the tool, and compare it with the same contract in Solidity.
# It needs Foundry, and Rattle's compiler: see ../compiler/mir.sh.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p ../build
out=$(mktemp -d ../build/tool.XXXXXXXX)
out=$(cd "$out" && pwd)
echo "Results in $out"
export FOUNDRY_DISABLE_NIGHTLY_WARNING=1
jobs=()
for v in better plain; do
  cp -R test "$out/$v"
  cat >"$out/$v/foundry.toml" <<'T'
[profile.default]
src = "solidity"
test = "solidity"
out = "forge"
solc = "0.8.26"
evm_version = "cancun"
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
    [[ $v == plain ]] && options=(--plain)
    python3 "$OLDPWD/perch.py" build . ${options[@]+"${options[@]}"}
    ARTIFACT=out/ISample.json forge test -vvv >test.log 2>&1
  ) &
  jobs+=($!)
done
status=0
for job in "${jobs[@]}"; do wait "$job" || status=1; done
for v in better plain; do
  echo "$v:"
  grep -E '^Error|^\[(PASS|FAIL)|emit (Gas|Which|Different)' "$out/$v/test.log" || tail -30 "$out/$v/test.log"
done
exit $status
