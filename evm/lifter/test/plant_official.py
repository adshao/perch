# SPDX-License-Identifier: Apache-2.0
"""Plant mistakes in a copy of the model of the EVM, and see that Ethereum's official tests notice each.

python3 evm/lifter/test/plant_official.py FOLDER [NUMBER...]
"""

import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

EVM = Path(__file__).resolve().parents[2]
JUMP = "eqb (read c at 1) 91)\n      (cond (ltb to at) false (walk fuel c (at + {}) to))"
ASKED = "request o (g ∷ to ∷ a ∷ n ∷ b ∷ k ∷ []) w =\n    record {{ kind = o; gas = g; target = to % 2 ^ 160; value = {};"
MCOPY = "(cond (eqb o 94) (mem (copy (arg 2 xs) w.memory (arg 0 xs) w.memory (arg {} xs)))"
# What it is, in which file, what is there, what is put there, and which tests are run.
MISTAKES = [
    ("SDIV rounds up", "World", "size_of a / size_of b", "suc (size_of a) / size_of b", "vmArithmetic"),
    ("SMOD has the other's sign", "World", "signed (below a) (over (size_of b)", "signed (below b) (over (size_of b)", "vmArithmetic"),
    ("BYTE counts from one", "World", "(31 - a) % 256", "(30 - a) % 256", "vmBitwise"),
    ("SAR by a lot gives zero", "World", "(cond (below b) (W - 1) 0)", "0", "stShift"),
    ("a reply may be read past its end", "World", "leb (arg 1 xs + arg 2 xs) w.reply_size", "leb (arg 1 xs) w.reply_size", "stReturnData"),
    ("a call that may only read may log", "World", "leb 160 o && leb o 164", "leb 160 o && leb o 163", "static_log"),
    ("the topics of a log", "World", "t ∷ topics n (a ∷ s ∷ ts)", "s ∷ topics n (a ∷ s ∷ ts)", "LogTest"),
    ("MCOPY from the wrong place", "World", MCOPY.format(1), MCOPY.format(0), "MCOPY"),
    ("a short reply fills all its room", "World", "cond (leb r.1 a.size) r.1 a.size", "r.1", "stReturnData"),
    ("MSTORE8 writes two bytes", "World", "(store 1 w.memory", "(store 2 w.memory", "vmIOandFlow"),
    ("one more word on the stack", "Machine", "leb (len st) 1024", "leb (len st) 1025", "stStackTests"),
    ("a jump into what is pushed", "Machine", JUMP.format("length_of (kind_of (read c at 1))"), JUMP.format("1"), "vmIOandFlow"),
    ("SWAP puts the word on top", "Machine", "(y ∷ put i x st) v", "(y ∷ put 0 x st) v", "vmTests"),
    ("TLOAD reads storage", "World", "(cond (eqb o 92) (w.chain.transient", "(cond (eqb o 92) (w.chain.storage", "transientStorage"),
    ("DELEGATECALL sends the value", "World", ASKED.format("0"), ASKED.format("C.value"), "stDelegatecall"),
]  # fmt: skip


def attempt(tests, i):
    name, file, old, new, only = MISTAKES[i]
    with tempfile.TemporaryDirectory() as root:
        root = Path(root).resolve()
        for part in ("lifter", "prover"):
            shutil.copytree(EVM / part, root / "evm" / part)
        (root / "antt").symlink_to(EVM.parent / "antt")
        model = root / f"evm/lifter/src/{file}.antt"
        text = model.read_text()
        if text.count(old) != 1:
            return name, f"the text to change is there {text.count(old)} times"
        model.write_text(text.replace(old, new))
        command = [sys.executable, root / "evm/lifter/official.py", tests, "--only", only, "--jobs", "2"]
        p = subprocess.run(command, capture_output=True, text=True)
        said = re.search(r"([\d,]+) differ\n", p.stdout)
        if not said:
            return name, (p.stdout + p.stderr)[-1500:]
        return name, None if said[1] != "0" else "no test notices it"


def main():
    tests, chosen = Path(sys.argv[1]).resolve(), [int(n) for n in sys.argv[2:]] or range(len(MISTAKES))
    missed = 0
    with ThreadPoolExecutor(3) as pool:
        for name, wrong in pool.map(lambda i: attempt(tests, i), chosen):
            missed += wrong is not None
            print(f"{wrong or 'noticed'}: {name}", flush=True)
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main())
