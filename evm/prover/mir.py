# SPDX-License-Identifier: Apache-2.0
"""Read Rattle's MIR files, and the function records that a contract pins from one.

Rattle checks a crate against its contracts before it writes the MIR. The pinned
records let everything after that step run without Rattle's compiler.
"""

import argparse
import json
import sys
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import iter_unpack

ROOT = Path(__file__).resolve().parents[2]
MASK = (1 << 64) - 1
SEED = 0x8F3AD52C69E41B7D
FACTOR = 0xD6B14C937E25A8F7

U128 = b"\x06\x04"
TAIL = bytes.fromhex("050502060200040505")
# Rattle's arithmetic operators and their EVM instructions.
OPS = {0: 0x01, 1: 0x03, 2: 0x02, 3: 0x04, 23: 0x10}


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def checksum(data):
    # compiler/encoding/src/checksum.rt includes one padded final block.
    def mix(s, w):
        x = s ^ ((w * FACTOR) & MASK)
        return (((x << 29) | (x >> 35)) * SEED) & MASK

    lanes = [SEED] * 4
    for i, (word,) in enumerate(iter_unpack("<Q", data + bytes(32 - len(data) % 32))):
        lanes[i % 4] = mix(lanes[i % 4], word)
    state = len(data)
    for w in lanes:
        state = mix(state, w)
    return state.to_bytes(8, "little")


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        end = self.pos + n
        require(0 <= n and end <= len(self.data), "truncated")
        value = self.data[self.pos : end]
        self.pos = end
        return value

    def number(self, n):
        return int.from_bytes(self.take(n), "little")

    def compact(self):
        x = self.number(1)
        if x != 255:
            return x
        x = self.number(4)
        require(x >= 255, "noncanonical compact")
        return x

    def end(self):
        require(self.pos == len(self.data), "trailing data")


@dataclass(frozen=True)
class Item:
    kind: str
    ident: int
    name: str
    data: bytes


def directory(raw):
    """Every function and declaration in a MIR file."""
    require(len(raw) > 20 and checksum(raw[:-8]) == raw[-8:], "file checksum")
    r = Reader(raw[:-8])
    require(r.number(4) == 128, "limits")
    main = r.number(8)
    items = {}
    for _ in range(r.compact()):
        for kind in ("fn", "decl"):
            for _ in range(r.compact()):
                ident = r.number(8)
                name = r.take(r.compact()).decode("utf-8")
                require(ident not in items and name and "\n" not in name, "ambiguous directory")
                items[ident] = Item(kind, ident, name, r.take(r.number(4)))
    require(main in items and items[main].kind == "fn", "missing entry")
    for _ in range(r.compact()):
        r.take(r.number(8))
        require(r.number(8) == 0, "sparse hints")
    r.end()
    return list(items.values())


def one(items, kind, name):
    hits = [v for v in items if v.kind == kind and v.name == name]
    require(len(hits) == 1, f"{len(hits)} items are named {name}")
    return hits[0]


def raw_list(r):
    count = r.compact()
    if count == 0:
        return 0, b""
    require(count > 1, "noncanonical empty list")
    return count - 1, r.take(r.number(4))


def push(n):
    """The instruction that pushes a number."""
    size = (n.bit_length() + 7) // 8
    return bytes([0x5F + size]) + n.to_bytes(size, "big")


def pinned(crate):
    """The crate's items, as they were in the MIR file that its mir.json names."""
    items = json.loads((ROOT / f"evm/{crate}/mir.json").read_text())["items"]
    return [Item(x["kind"], int(x["id"]), x["name"], bytes.fromhex(x["record"])) for x in items]


def pin(crate, raw):
    """What mir.json has to say about a MIR file."""
    items = sorted(
        (x for x in directory(raw) if x.name.startswith(crate + "::")),
        key=lambda x: (x.kind, x.name, x.ident),
    )
    # A 64-bit number is a string, since not every JSON reader keeps all its digits.
    rows = [dict(kind=x.kind, id=str(x.ident), name=x.name, record=x.data.hex()) for x in items]
    return dict(program_sha256=sha256(raw).hexdigest(), items=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare a MIR file with a crate's mir.json.")
    parser.add_argument("crate")
    parser.add_argument("mir", type=Path)
    parser.add_argument("--update", action="store_true", help="write mir.json instead")
    args = parser.parse_args()
    path = ROOT / f"evm/{args.crate}/mir.json"
    new = pin(args.crate, args.mir.read_bytes())
    if args.update:
        path.write_text(json.dumps(new, indent=1) + "\n")
    old = json.loads(path.read_text())
    if new["items"] != old["items"]:
        sys.exit(f"{path} does not have the records of this MIR file. Use --update to accept them.")
    # The rest of the file is Rattle's own library, which the contract does not run.
    same = "same" if new["program_sha256"] == old["program_sha256"] else "different"
    print(f"{len(new['items'])} pinned items of {args.crate} match, {same} file")
