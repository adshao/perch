# SPDX-License-Identifier: Apache-2.0
"""Runs in the container, in Rattle's workspace. Build a crate and save its MIR twice.

Bazel builds the crate only if Rattle proves all its contracts. This repeats the
command that decided it, and asks for the checked MIR in place of the executable.
"""

import json
import subprocess
import sys
from pathlib import Path

BAZEL = ["bazel", "--host_jvm_args=-Xmx1600m"]


def require(ok, reason):
    if not ok:
        raise SystemExit(reason)


def run(*args, cwd=None):
    print(" ".join(str(x) for x in args)[:100], flush=True)
    p = subprocess.run(args, cwd=cwd, capture_output=True)
    require(p.returncode == 0, p.stderr.decode(errors="replace")[-4000:])
    return p.stdout


name, out = sys.argv[1], Path(sys.argv[2]).resolve()
out.mkdir()
target = f"//{name}:{name}"
run(*BAZEL, "build", "--jobs=2", target)
query = f"mnemonic(RattleVerdict, {target})"
actions = json.loads(run(*BAZEL, "aquery", "--jobs=2", "--output=jsonproto", query))["actions"]
require(len(actions) == 1, "expected one verdict")
argv = actions[0]["arguments"]
require(argv[1] == "verdict" and argv.count("--output") == 1, "unexpected verdict arguments")
require(not set(argv) & {"--image", "--unproved", "--mir", "--axiom"}, "the verdict has exceptions")
require({"--checked-logic", "--logic-hashes"} <= set(argv), "the logic is not checked")
root = Path(run(*BAZEL, "info", "execution_root").decode().strip())
found = []
for i in range(2):
    mir = out / f"{i}.mir"
    args = argv.copy()
    args[args.index("--output") + 1] = str(mir)
    args.insert(2, "--mir")
    run(*args, cwd=root)
    require(not Path(f"{mir}.axioms").exists(), "the proof uses axioms")
    found.append(mir.read_bytes())
require(found[0] == found[1], "two exports differ")
(out / "0.mir").rename(out / "program.mir")
(out / "1.mir").unlink()
# The crate's main function calls the contract and fails if a result is wrong.
run(f"bazel-bin/{name}/{name}")
