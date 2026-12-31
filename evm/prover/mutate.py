# SPDX-License-Identifier: Apache-2.0
"""Change one instruction or record byte at a time. Both kernels must refuse."""

import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core import kernel
from symbolic import le

out = Path(sys.argv[1]).resolve()
core = (out / "vault.core.antt").read_text()
report = json.loads((out / "report.json").read_text())
work = out / "changes"
work.mkdir()
SWAP = {0x01: 0x03, 0x03: 0x01, 0x02: 0x01, 0x04: 0x02, 0x10: 0x11, 0x11: 0x10,
        0x14: 0x10, 0x15: 0x50, 0x20: 0x01, 0x33: 0x34, 0x34: 0x5F, 0x54: 0x51, 0x55: 0x52,
        0x16: 0x17, 0x19: 0x15, 0x30: 0x33, 0x3D: 0x34, 0x3E: 0x37, 0x5A: 0x5F, 0xF1: 0xF4}  # fmt: skip


def constant(name):
    head = f'"vault.{name}" = \\nat '
    start = core.index(head) + len(head)
    n = int(core[start : core.index("\n", start)])
    return n.to_bytes((n.bit_length() + 7) // 8, "little")[:-1]


def instructions(code):
    pc = 0
    while pc < len(code):
        yield pc, code[pc]
        pc += 1 + (code[pc] - 0x5F if 0x5F <= code[pc] <= 0x7F else 0)


def upto(theorem):
    """The core file up to a theorem, without the long proofs that it does not use."""
    parts = core[: core.index("\nsymbol ", core.index(f'\nsealed "vault.{theorem}" :'))]
    names = [f"{x}Meets" for x in ("rattle", "solidity") if x + "Meets" != theorem]
    form = r'(symbol "vault\.@\{NAME\}"|"vault\.NAME\.@|sealed "vault\.NAME")'
    long = re.compile("|".join(form.replace("NAME", x) for x in names))
    kept, gone = [], set()
    for item in parts.split("\n\n"):
        name, *used = re.findall(r'"([^"\n]+)"', item) or [""]
        # What rests on a proof that is left out has to go too.
        if long.match(item) or gone.intersection(used):
            gone.add(name)
        else:
            kept.append(item)
    assert f"vault.{theorem}" not in gone, theorem
    return "\n\n".join(kept) + "\n"


def stands(theorem):
    """Without a change, both kernels accept what the changed files are made from."""
    path = work / f"{theorem}.core.antt"
    path.write_text(PARTS[theorem])
    ok = all(kernel(k, path).returncode == 0 for k in ("new", "proved"))
    path.unlink()
    return ok


def refused(case):
    name, theorem, data, at, value = case
    bad = bytearray(data)
    bad[at] = value
    part = PARTS[theorem]
    old, new = (f'"vault.{name}" = \\nat {le(bytes(x))}\n' for x in (data, bad))
    assert part.count(old) == 1 and old != new
    path = work / f"{name}-{at}.core.antt"
    path.write_text(part.replace(old, new))
    results = []
    for k in ("new", "proved"):
        p = kernel(k, path)
        results.append(p.returncode == 1 and f"vault.{theorem}" in p.stdout + p.stderr)
    path.unlink()
    return all(results), f"{name}@{at}"


cases = []
for label in ("rattle", "solidity"):
    code = constant(label + "Image")
    # Solidity's Panic block is unreachable, so changes there are harmless.
    panic = code.index(bytes.fromhex("634e487b71")) if label == "solidity" else len(code)
    idle = range(panic, code.find(0xFD, panic) + 1)
    for pc, op in instructions(code):
        if op in SWAP and pc not in idle:
            cases.append((label + "Image", label + "Meets", code, pc, SWAP[op]))
for name in [t[:-4] for t in report["theorems"] if t.endswith("Wire")]:
    data = constant(name + "Record")
    for at in range(0, len(data), 13):
        cases.append((name + "Record", name + "Wire", data, at, data[at] ^ 1))
PARTS = {t: upto(t) for t in dict.fromkeys(c[1] for c in cases)}
with ThreadPoolExecutor(min(8, max(1, (os.cpu_count() or 2) * 3 // 4))) as pool:
    if not all(pool.map(stands, PARTS)):
        sys.exit("the unchanged proof is not accepted")
    results = list(pool.map(refused, cases))
work.rmdir()
accepted = [name for ok, name in results if not ok]
(out / "changes.json").write_text(
    json.dumps(dict(cases=len(cases), accepted=accepted), indent=2) + "\n"
)
print(f"{len(cases)} changes, {len(accepted)} not refused at the expected theorem", accepted)
sys.exit(bool(accepted))
