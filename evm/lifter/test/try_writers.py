# SPDX-License-Identifier: Apache-2.0
"""Try `writers.py` on a contract with loops, and on others with a hidden way to change its owner.

python3 evm/lifter/test/try_writers.py [NUMBER...]
"""

import json
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parents[1] / "tool"), str(HERE.parents[1] / "compiler"), str(HERE.parents[1] / "lifter")]

import perch  # noqa: E402

LAST = "    function total() external view"
# For each: what it is, what is put before the last function or instead of what, which word, how it's compiled, and which
# functions may change that word as far as the tool can tell. It can't tell where a long string ends, so `rename` may. And
# where the compiler doesn't check how long an array gets, `hire` may.
OWNER, NAME, HIRE = "hand_over(address)", "rename(string)", "hire(address[],uint256[])"
CASES = [
    ("the contract as it is", "", "", 0, [], {OWNER, NAME, HIRE}),
    ("the same by another path of the compiler", "", "", 0, ["--via-ir"], {OWNER, NAME}),
    ("what was paid", "", "", 1, [], {"pay()", NAME, HIRE}),
    ("a loop that ends at the owner", LAST, "    function sweep(uint256 n) external { for (uint256 i = n; i > 0; i--) assembly { sstore(sub(i, 1), 0) } }\n", 0, [], {OWNER, NAME, HIRE, "sweep(uint256)"}),
    ("the code of others", LAST, "    function run(address a) external { a.delegatecall(''); }\n", 0, [], {OWNER, NAME, HIRE, "run(address)"}),
    ("payment to one is another", "            if (!done) continue;", "            if (!done) owner = staff[i];", 0, [], {OWNER, NAME, HIRE, "pay()"}),
    ("no function has this name", "    receive() external payable {}", "    receive() external payable { if (msg.value == 7) owner = msg.sender; }", 0, [], None),
]  # fmt: skip


def attempt(i):
    name, old, new, word, options, writers = CASES[i]
    source = (HERE / "Payroll.sol").read_text()
    if old and source.count(old) != 1:
        return i, f"the text to change isn't there: {old}"
    source = source.replace(old, new + (old if old == LAST else "")) if old else source
    with tempfile.TemporaryDirectory() as t:
        command = [str(perch.foundry_solc()), "--optimize", *options, "--combined-json", "abi,bin-runtime", "-"]
        made = json.loads(subprocess.run(command, input=source, capture_output=True, text=True, check=True).stdout)
        found = made["contracts"]["<stdin>:Payroll"]
        file = Path(t) / "Payroll.json"
        file.write_text(json.dumps({"abi": found["abi"], "deployedBytecode": found["bin-runtime"]}))
        p = subprocess.run([sys.executable, HERE.parent / "writers.py", file, str(word), "--jobs", "2"], capture_output=True, text=True)
    said = {line.split(" may change")[0] for line in p.stdout.splitlines() if " may change" in line}
    proved = p.returncode == 0 and "Both kernels accept the proof" in p.stdout
    if writers is None:
        return i, None if p.returncode and "not proved" in p.stderr else f"it was proved, or something else went wrong: {p.stdout} {p.stderr[-1500:]}"
    if not proved or said != writers:
        return i, f"it says {sorted(said)}, and {'proves' if proved else 'does not prove'} the rest\n{p.stderr[-1500:]}"
    return i, None


def main():
    chosen = [int(n) for n in sys.argv[1:]] or range(len(CASES))
    with ThreadPoolExecutor(3) as pool:
        wrong = 0
        for i, said in pool.map(attempt, chosen):
            wrong += said is not None
            print(f"{i} {CASES[i][0]}: {said or 'as expected'}", flush=True)
    return bool(wrong)


if __name__ == "__main__":
    sys.exit(main())
