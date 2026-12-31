# SPDX-License-Identifier: Apache-2.0
"""Plant mistakes in a contract, one at a time, and see whether its comparison with the original finds each.

A folder with a `check.sh` has a `plant.py` that lists the mistakes: a file, a text that it holds once, and what
to put there. With numbers as arguments, only those are planted.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

EVM = Path(__file__).resolve().parent.parent


def attempt(folder, mistake, parts, runs, test):
    """What came of planting this mistake: `found`, `alike`, or what went wrong."""
    file, old, new = mistake
    project = next(p for p in parts if p == "." or file.startswith(p + "/"))
    (EVM / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=EVM / "build") as work:
        copy = Path(work) / folder.name
        # The folder's other projects keep what `check.sh` left.
        shutil.copytree(folder, copy)
        source = copy / file
        text = source.read_text()
        if text.count(old) != 1:
            return "missing"
        source.write_text(text.replace(old, new))
        command = [sys.executable, EVM / "tool/perch.py", "build", copy / project]
        p = subprocess.run(command, capture_output=True, text=True)
        if p.returncode:
            return "compile: " + p.stderr[-300:]
        script = (copy / "check.sh").read_text().replace("../build", work).replace('"$PWD/' + work, '"' + work)
        (copy / "check.sh").write_text(script)
        env = os.environ | {"SKIP_BUILD": "1", "RUNS": str(runs), "PROTOCOLS": str(folder.parent)} | test.get("env", {})
        p = subprocess.run(
            ["bash", copy / "check.sh", "--match-test", test.get("name", "testFuzzSame"), *parts[project]],
            capture_output=True,
            text=True,
            env=env,
        )
        if not p.returncode:
            return "alike"
        said = test.get("says", ('"different', "FAIL: different"))
        return "found" if any(x in p.stdout for x in said) else p.stdout[-500:]


def main(folder, mistakes, same=(), parts=None, runs=900, test=None):
    """`same` has the numbers of the mistakes that change nothing, so they may not be found. `parts` has the
    folder's projects, each with the options that choose its tests.
    `test` has the `name` of another test, what it `says` when it finds something, and its `env`."""
    parts = parts or {".": []}
    chosen = [int(n) for n in sys.argv[1:]] or range(len(mistakes))
    with ThreadPoolExecutor(6) as pool:
        found = list(pool.map(lambda n: attempt(folder, mistakes[n], parts, runs, test or {}), chosen))
    for number, result in zip(chosen, found, strict=True):
        print(f"{number}: {result}  {' '.join(mistakes[number][1].split())[:80]}")
    return any((r != "found") != (n in same) for n, r in zip(chosen, found, strict=True))
