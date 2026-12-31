# SPDX-License-Identifier: Apache-2.0
"""See that the tool refuses what it can't compile rightly. Each mistake is made alone, in a copy of `lists`."""

import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOUD = """
pub struct Loud<'a> {
    at: &'a mut u32,
}

impl<'a> Drop for Loud<'a> {
    fn drop(&mut self) {
        *self.at += 1;
    }
}

pub fn many("""
MANY = "-> Outcome<[U256; 20]> {\n"
MISTAKES = [
    ("numbers that overlap", "src/contract.rt", "Packed<160, 24>", "Packed<152, 24>", "packed numbers overlap"),
    ("a number that reaches the next one", "src/contract.rt", "Packed<184, 8>", "Packed<184, 9>", "packed numbers overlap"),
    ("no first number", "src/contract.rt", "pub owner: Packed<0, 160>", "pub owner: Packed<8, 152>", "packed numbers overlap"),
    ("a number that is too wide", "src/contract.rt", "Packed<192, 56>", "Packed<192, 65>", "no 65 bits after 192"),
    ("a later number alone in a map", "src/contract.rt", "pub entries: Map<Kept>,", "pub entries: Map<Kept>,\n    pub odd: Map<Packed<8, 8>>,", "stands alone"),
    (
        "a list of values that do something at their end",
        "src/contract.rt",
        MANY,
        MANY + "    let mut n = 0;\n    {\n        let mut loud = Items::new(1);\n        loud.push(Loud { at: &mut n });\n    }\n",
        "do something when they are dropped",
    ),
    ("a contract in the source, which nothing would check", "src/contract.rt", MANY, MANY.replace(" {", "\n    ensures { 1 ≡ 2 }\n{"), "`ensures` isn't checked by Perch"),
    ("lists of flags with `loose`", "perch.toml", 'name = "lists"\n', 'name = "lists"\nloose = true\n', "with `loose`"),
]


def attempt(mistake):
    _, file, old, new, expected = mistake
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "lists"
        shutil.copytree(HERE / "lists", copy, ignore=shutil.ignore_patterns("out"))
        path = copy / file
        text = path.read_text()
        if text.count(old) != 1:
            return "missing"
        text = text.replace(old, new)
        if "Loud" in new:
            text = text.replace("\npub fn many(", LOUD)
        if "odd" in new:
            text = text.replace("    state.last.set(total);\n", "    state.last.set(total);\n    state.odd.at_mut(id).set(total);\n")
        path.write_text(text)
        p = subprocess.run([sys.executable, HERE / "perch.py", "build", copy], capture_output=True, text=True)
        return "refused" if p.returncode and expected in p.stderr else f"NOT REFUSED: {p.stderr[-600:]}"


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(attempt, MISTAKES))
    for mistake, result in zip(MISTAKES, found, strict=True):
        print(f"{mistake[0]}: {result}")
    sys.exit(any(result != "refused" for result in found))
