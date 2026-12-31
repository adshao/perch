# SPDX-License-Identifier: Apache-2.0
"""Plant source bugs in the Solidity vault. The proof must fail for each."""

import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import export, solc
from prove import SOLIDITY, claims, statement

SOURCE = SOLIDITY.read_text()
MINT = "amount * (s + 1) / (a + 1);"
BUGS = {
    "mint one share too many": (MINT, MINT[:-1] + " + 1;"),
    "round the mint up": (MINT, "(amount * (s + 1) + a) / (a + 1);"),
    "round the payment up": ("shares * (a + 1) / (s + 1);", "(shares * (a + 1) + s) / (s + 1);"),
    "capacity off by one": ("amount > CAP - a)", "amount > CAP - a + 1)"),
    "accept a zero mint": ("minted == 0 || ", ""),
    "forget the holder's balance": (" || shares > h", ""),
}


def attempt(item):
    name, (old, new) = item
    assert SOURCE.count(old) == 1, name
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "Vault.sol"
        path.write_text(SOURCE.replace(old, new))
        text, _ = claims("solidity", solc(path))
        try:
            export(Path(tmp) / "out", statement() + text)
        except ValueError as e:
            return name, "in `solidityMeets`" in str(e) and "1 rejected" in str(e)
    return name, False


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(attempt, BUGS.items()))
    for name, ok in results:
        print("refused " if ok else "ACCEPTED", name)
    sys.exit(not all(ok for _, ok in results))
