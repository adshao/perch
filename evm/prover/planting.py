# SPDX-License-Identifier: Apache-2.0
"""Try a contract's proof on Solidity sources with bugs and on correct rewrites."""

import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import export, solc


def plant(source, bugs, fine, preamble, claim):
    """The proof has to fail for each bug, and to hold for each correct rewrite.

    `claim` states and proves what the contract demands of a runtime.
    """

    def refused(item):
        """Whether the statement is refused, and refused for this theorem alone."""
        name, (old, new) = item
        assert source.count(old) == 1, name
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Vault.sol"
            path.write_text(source.replace(old, new))
            try:
                export(Path(tmp) / "out", preamble + claim(solc(path)))
            except ValueError as e:
                kind = re.search(r"(TypeMismatch|TacticRefused): in `solidityMeets`", str(e))
                if not kind or "1 rejected" not in str(e):
                    raise  # not a false goal, but a mistake of the generator
                return name, True
        return name, False

    with ThreadPoolExecutor(3) as pool:
        wrong = list(pool.map(refused, bugs.items()))
        right = list(pool.map(refused, fine.items()))
    for name, no in wrong:
        print("refused " if no else "ACCEPTED", name)
    for name, no in right:
        print("REFUSED " if no else "accepted", name)
    sys.exit(not all(no for _, no in wrong) or any(no for _, no in right))
