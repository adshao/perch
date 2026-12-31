# SPDX-License-Identifier: Apache-2.0
"""Run both proved runtimes through the same random histories in Foundry."""

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import forge
from planted import BUGS, SOURCE
from prove import SOLIDITY

out = Path(sys.argv[1]).resolve()
TEST = SOLIDITY.with_name("Compare.t.sol.in").read_text()


def compare(name, source, *args):
    """Compare the Rattle runtime with a Solidity source."""
    folder = out / name
    folder.mkdir()
    (folder / "Vault.sol").write_text(source)
    test = TEST.replace("@rattle@", (out / "rattle.bin").read_bytes().hex()).replace(
        "@Vault@", "Vault"
    )
    (folder / "Compare.t.sol").write_text(test)
    return forge(folder, *args).stdout


log = compare("forge", SOURCE, "-vvvv")
passed = set(re.findall(r"\[PASS\] (\w+)\(", log))
for line in dict.fromkeys(x.strip() for x in log.splitlines()):
    if re.search(r"\[PASS\]|\[FAIL|emit Gas", line):
        print(line)
TESTS = ["Examples", "Attack", "FuzzHistory", "FuzzReentry", "FuzzAnswers", "FuzzRaw", "Gas"]
TESTS += [t for t in ("FuzzBorrower",) if f"test{t}(" in TEST]
if passed != {"test" + t for t in TESTS}:
    sys.exit("differential tests failed")


def hunt(item):
    """Which tests find the bug? Only the first has no calls back into the vault."""
    i, (name, (old, new)) = item
    log = compare(f"bug{i}", SOURCE.replace(old, new))
    return name, [t for t in TESTS if re.search(rf"\[FAIL.*\] test{t}\(", log)]


with ThreadPoolExecutor(3) as pool:
    found = list(pool.map(hunt, enumerate(BUGS.items())))
for name, tests in found:
    print("fuzzing caught" if "FuzzHistory" in tests else "fuzzing missed", name)
    print("  found by", ", ".join(tests) or "no test")
if not all(tests for _, tests in found):
    sys.exit("a planted bug has no failing run")
