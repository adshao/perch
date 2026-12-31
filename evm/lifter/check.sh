#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Check the lifter's proof and compare its model with Foundry's EVM. Then prove the token's
# rules, and see that changed bytes are refused.
set -euo pipefail
cd "$(dirname "$0")/.."
tools=$(PYTHONPATH=prover python3 -c "import core; print(core.TOOLS)")
(cd lifter && "$tools/antt" check --no-cache src | tail -1)
python3 tool/perch.py prove token
python3 lifter/mutate.py token/out/certificate
python3 lifter/compare.py 3000 "${SEED:-1}"
