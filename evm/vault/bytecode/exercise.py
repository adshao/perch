# SPDX-License-Identifier: Apache-2.0
"""Run the proved Rattle runtime and the Solidity contract side by side."""

import shutil
import sys
from pathlib import Path

from core import forge
from prove import SOLIDITY

out = Path(sys.argv[1]).resolve()
folder = out / "forge"
folder.mkdir()
for name in ("Vault.sol", "Rules.t.sol"):
    shutil.copy(SOLIDITY.with_name(name), folder / name)
test = SOLIDITY.with_name("Compare.t.sol.in").read_text()
(folder / "Compare.t.sol").write_text(
    test.replace("@rattle@", (out / "rattle.bin").read_bytes().hex())
)
p = forge(folder, "-vvv")
lines = p.stdout.splitlines()
print("\n".join(x.strip() for x in lines if "[PASS]" in x or "[FAIL" in x or "Gas(" in x))
wanted = ("testFuzzSame(", "testFuzzSameRaw(", "testMalformed(", "testFuzzDeposit(", "testFuzzRedeem(")
if p.returncode or not all(any("[PASS] " + w in x for x in lines) for w in wanted):
    sys.exit("differential tests failed")
