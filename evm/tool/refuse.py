# SPDX-License-Identifier: Apache-2.0
"""Plant mistakes in a contract, one at a time, and see that its proofs then fail."""

import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOL = Path(__file__).resolve().parent / "perch.py"


def in_rattle(project, mistake):
    """Make this mistake in the project's own source."""
    _, file, old, new = mistake
    return replace(project / "src" / file, old, new)


def replace(path, old, new):
    """Write `new` for `old`, which has to be there once. Return what else `perch prove` has to be told, or None."""
    text = path.read_text()
    if old and text.count(old) != 1:
        return None
    path.write_text(text.replace(old, new, 1) if old else text)
    return []


def attempt(project, mistake, change):
    """How far the contract with this mistake gets: `compile`, `accepted`, or which proofs fail."""
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / project.name
        shutil.copytree(project, copy, ignore=shutil.ignore_patterns("out", "cache"))
        try:
            options = change(copy, mistake)
        except subprocess.CalledProcessError:
            return "compile"
        if options is None:
            return "missing"
        p = subprocess.run([sys.executable, TOOL, "prove", copy, *options], capture_output=True, text=True)
        if not p.returncode:
            return "accepted"
        if "the proofs don't hold for this bytecode" not in p.stderr:
            return "compile"
        # Those that only rest on a failed one are left out.
        failed = re.findall(r"^\S*src/(\w+)\.antt:\d+:\d+: (?!DependsOn|note|warning)\w+: in `([^`]+)`", p.stderr, re.M)
        return "refused by " + ", ".join(dict.fromkeys(f"{module}.{name}" for module, name in failed))


def main(project, mistakes, workers=5, change=in_rattle, numbers=None):
    """Try all mistakes, or only those with these numbers, by default the ones that the command line gives."""
    mistakes = [mistakes[int(n)] for n in (sys.argv[1:] if numbers is None else numbers)] or mistakes
    with ThreadPoolExecutor(workers) as pool:
        tries = [("nothing", mistakes[0][1], "", ""), *mistakes]
        plain, *found = pool.map(lambda mistake: attempt(project, mistake, change), tries)
    print(f"without a mistake: {plain}")
    for mistake, result in zip(mistakes, found, strict=True):
        print(f"{result if result.startswith('refused') else result.upper()}: {mistake[0]}")
    return plain != "accepted" or not all(result.startswith("refused") for result in found)
