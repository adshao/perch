# SPDX-License-Identifier: Apache-2.0
"""How much of other people's contracts can be followed to the end.

python3 evm/lifter/score.py ARTIFACT.json... [--only NAME] [--out FOLDER] [--steps N] [--jobs N]

An artifact is what Foundry or Hardhat writes for a contract, with `abi` and `deployedBytecode`. Without `abi` the functions
are those whose selectors are in the bytecode, and `signatures` may give the names of some, as a list. The runs of each function
are cut into legs, as `src/Legs.antt` proves that they may be. A function counts if every way through every leg that a call
to it can come to is known to its end: the end of the call, or a post again. Work is limited by AnTT's steps rather than
by seconds, so the same bytecode gives the same score on any computer.
"""

import argparse
import collections
import json
import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), *(str(HERE.parent / d) for d in ("compiler", "prover", "tool"))]

import certify  # noqa: E402
import explain  # noqa: E402
import legs  # noqa: E402
from emit import CODES  # noqa: E402
from keccak import keccak  # noqa: E402

NAMES = {code: name for name, code in CODES.items()}


def kind(i):
    return "(" + ",".join(map(kind, i["components"])) + ")" + i["type"][5:] if i["type"].startswith("tuple") else i["type"]


def functions(abi):
    """Each function's signature, selector and whether it only reads."""
    for i in abi:
        if i["type"] == "function":
            signature = f"{i['name']}({','.join(map(kind, i['inputs']))})"
            yield signature, int.from_bytes(keccak(signature.encode())[:4], "big"), i.get("stateMutability") in ("view", "pure")


def compared(code):
    """The numbers of four bytes that the code compares with something, as it does with the selector of each of its functions.
    One that is compared with something else is no harm: a call to that function is then one to no function of the contract."""
    found, at, last = set(), 0, None
    while at < len(code):
        op = code[at]
        size = op - 0x5F if 0x60 <= op <= 0x7F else 0
        if 1 <= size <= 4:
            last = int.from_bytes(code[at + 1 : at + 1 + size].ljust(size, b"\0"), "big"), size
        elif last and NAMES.get(op) in ("EQ", "SUB", "XOR"):
            # A compiler writes a selector that begins with zeros with fewer bytes, and other small numbers so too.
            if last[1] >= 3:
                found.add(last[0])
            last = None
        elif not 0x80 <= op <= 0x9F:
            last = None
        at += 1 + size
    return sorted(found)


def named(code, signatures):
    """The functions that the code itself shows, with the names of those that are known."""
    names = {int.from_bytes(keccak(s.encode())[:4], "big"): s for s in signatures}
    return [(names.get(n, f"{n:#010x}"), n, False) for n in compared(code)]


def certificate(file, folder):
    found = json.loads(file.read_text())
    code = found["deployedBytecode"]
    code = bytes.fromhex((code["object"] if isinstance(code, dict) else code).removeprefix("0x"))
    (folder / "src").mkdir(parents=True)
    certify.project(folder, "contract")
    (folder / "src/Lib.antt").write_text(certify.source(code, certify.spans(code), foreign=True))
    certify.elaborate(folder)
    return code, list(functions(found["abi"])) if "abi" in found else named(code, found.get("signatures", []))


def judged(name, code, found, function):
    """What came of one function: `whole`, `part` with the instructions where it stops, or `long`."""
    signature, selector, reads = function
    row = {"contract": name, "function": signature, "reads": reads, "legs": 0, "stops": []}
    if selector in found.deep:
        return row | {"came": "long", "stops": ["recursion"]}
    of = found.of(selector)
    row["legs"] = len(of)
    stops = {NAMES.get(code[x[1]], hex(code[x[1]])) for ways in of.values() for x in ways or () if x[0] == "stuck"}
    return row | {"came": "long" if None in of.values() else "part" if stops else "whole", "stops": sorted(stops)}


def score(file, folder, pool, only):
    code, found = certificate(file, folder / "certificate")
    chosen = [f for f in found if not only or only in f[0]]
    of = legs.Legs(folder / "certificate", folder / "legs", code, [f[1] for f in chosen], pool)
    said = {str(leg): [post, ways] for leg, ways in of.found.items() for post in [of.posts.get(leg)]}
    (folder / "legs.json").write_text(json.dumps(said, indent=1) + "\n")
    rows = [judged(file.stem, code, of, f) for f in chosen]
    for row in rows:
        if row["came"] != "whole":
            print(f"{row['contract']}.{row['function']}: {row['came']} {' '.join(row['stops'])}", flush=True)
    print(f"{file.stem}: {len(rows)} functions, {sum(map(len, of.cuts.values()))} cuts, {len(of.found)} legs", flush=True)
    return rows


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("artifacts", nargs="+", type=Path)
    a.add_argument("--only", help="only functions whose signature has this in it")
    a.add_argument("--out", type=Path, help="keep the legs and `score.json` in this new folder")
    a.add_argument("--steps", type=int, default=40_000_000, help="AnTT's steps for one leg")
    a.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    a = a.parse_args()
    # Only a guard against a computer that is too busy.
    explain.STEPS, explain.SECONDS = a.steps, 600
    with tempfile.TemporaryDirectory() as t:
        out = a.out or Path(t)
        out.mkdir(parents=True, exist_ok=not a.out)
        out = out.resolve()
        with ThreadPoolExecutor(a.jobs) as pool, ThreadPoolExecutor(a.jobs) as contracts:
            rows = [row for of in contracts.map(lambda f: score(f, out / f.stem, pool, a.only), a.artifacts) for row in of]
        (out / "score.json").write_text(json.dumps(rows, indent=1) + "\n")
    count = collections.Counter()
    for row in rows:
        for of in (row["contract"], "all that read" if row["reads"] else "all that write", "all"):
            count[of, row["came"]] += 1
            count[of] += 1
    for of in [f.stem for f in a.artifacts] + ["all that read", "all that write", "all"]:
        if count[of]:
            print(f"{of}: {count[of, 'whole']} of {count[of]} whole ({100 * count[of, 'whole'] // count[of]}%), {count[of, 'part']} in part, {count[of, 'long']} too long")


if __name__ == "__main__":
    main()
