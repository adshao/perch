# SPDX-License-Identifier: Apache-2.0
"""Turn a contract's bytecode into a program without a stack, as `src/Program.antt` does.

The compiler tells where each block starts and how many words it finds on the stack.
None of that is trusted: AnTT checks the blocks against the bytes, and its proof covers the rest.
"""

import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "compiler"))

from emit import CODES

NAMES = {code: name for name, code in CODES.items()}
MOVES = {0x50: "pop", 0x56: "jump", 0x57: "jumpi", 0x58: "counter", 0x5B: "dest"}
FINAL = {"STOP": 0, "RETURN": 2, "REVERT": 2, "INVALID": 0, "SELFDESTRUCT": 1}
SILENT = {
    **{f"LOG{i}": i + 2 for i in range(5)},
    **dict(MSTORE=2, MSTORE8=2, SSTORE=2, TSTORE=2, MCOPY=3, CALLDATACOPY=3, CODECOPY=3, RETURNDATACOPY=3),
    "EXTCODECOPY": 4,
}
VALUED = {
    **dict.fromkeys(
        "ADD MUL SUB DIV SDIV MOD SMOD EXP SIGNEXTEND LT GT SLT SGT EQ AND OR XOR BYTE SHL SHR SAR".split(), 2
    ),
    **dict.fromkeys(
        "ISZERO NOT CLZ BALANCE CALLDATALOAD EXTCODESIZE EXTCODEHASH BLOCKHASH BLOBHASH MLOAD SLOAD TLOAD".split(), 1
    ),
    **dict.fromkeys(
        "ADDRESS ORIGIN CALLER CALLVALUE CALLDATASIZE CODESIZE GASPRICE RETURNDATASIZE COINBASE TIMESTAMP NUMBER "
        "PREVRANDAO GASLIMIT CHAINID SELFBALANCE BASEFEE BLOBBASEFEE GAS MSIZE".split(),
        0,
    ),
    **dict(ADDMOD=3, MULMOD=3, KECCAK256=2, CREATE=3, CREATE2=4, CALL=7, CALLCODE=7, DELEGATECALL=6, STATICCALL=6),
}


@dataclass
class Block:
    at: int
    words: int
    inside: bool
    kind: str
    code: list = field(default_factory=list)
    room: int = 0
    body: list = None


class Stuck(Exception):
    pass


def instructions(code, start, end):
    at = start
    while at < end:
        b = code[at]
        if 0x5F <= b <= 0x7F:
            n = b - 0x5F
            yield at, ("push", n, int.from_bytes(code[at + 1 : at + 1 + n], "big"))
            at += n
        elif 0x80 <= b < 0x90:
            yield at, ("dup", b - 0x80)
        elif 0x90 <= b < 0xA0:
            yield at, ("swap", b - 0x90)
        elif b in MOVES:
            yield at, (MOVES[b],)
        else:
            yield at, ("op", b)
        at += 1


def width(i):
    return 1 + (i[1] if i[0] == "push" else 0)


def blocks(code, notes, end):
    """The blocks of the code up to `end`, given what the compiler noted at each address."""
    found, current = [], Block(0, 0, False, "block")
    for at, i in instructions(code, 0, end):
        if at in notes:
            found.append(current)
            current = Block(at, *notes[at])
        current.code.append(i)
    return [*found, current]


class Lifter:
    """The same steps as `lift` in `src/Program.antt`, which also finds how much room each block needs."""

    def __init__(self, found):
        self.found, self.table = found, {b.at: b for b in found}

    def run(self):
        for b in self.found:
            self.lift(b)
        for b in self.found:
            b.room = 0
        # The room is what the block's own words need, or what those that it leads to need.
        changed = True
        while changed:
            changed = False
            for b in reversed(self.found):
                room = max([b.high, *(kept + self.table[to].room for kept, to in b.needs)])
                changed |= room > b.room
                b.room = room
        return self.found

    def get(self, at):
        if at not in self.table:
            raise Stuck(f"a jump to {at}, where no block starts")
        return self.table[at]

    def split(self, inside, stack):
        if inside:
            if not stack or stack[-1] != "back":
                raise Stuck("the address to return to isn't at the end of the stack")
            stack = stack[:-1]
        if "back" in stack:
            raise Stuck("the address to return to is among the words")
        return stack

    def take(self, n, stack):
        if len(stack) < n:
            raise Stuck("too few words")
        return stack[:n], stack[n:]

    def proceed(self, at, stack, b):
        to = self.get(at)
        words = self.split(to.inside, stack)
        if len(words) != to.words or to.kind == "function":
            raise Stuck(f"{len(words)} words for the block at {at}, which takes {to.words}")
        b.needs.append((0, at))
        return words

    def lift(self, b):
        b.high, b.needs = b.words + b.inside, []
        try:
            b.body = self.body(b)
        except Stuck as e:
            b.body = [("stuck", str(e))]

    def body(self, b):
        out, new = [], b.words
        s = [("v", i) for i in range(b.words)] + ["back"] * b.inside
        at = b.at
        for i in b.code:
            at += width(i)
            kind = i[0]
            if kind == "push":
                s = [i[2], *s]
            elif kind == "counter":
                s = [at - 1, *s]
            elif kind == "dup":
                s = [self.take(i[1] + 1, s)[0][-1], *s]
            elif kind == "swap":
                top, rest = self.take(i[1] + 2, s)
                s = [top[-1], *top[1:-1], top[0], *rest]
            elif kind == "pop":
                s = self.take(1, s)[1]
            elif kind == "jump":
                (to,), s = self.take(1, s)
                return [*out, self.leap(to, s, b)]
            elif kind == "jumpi":
                (to, x), s = self.take(2, s)
                if not isinstance(to, int) or x == "back":
                    raise Stuck("a jump to an unknown place")
                if self.get(to).kind == "ending":
                    out.append(("guard", x, to, self.quit(to, s, b)))
                else:
                    out.append(("branch", x, to, self.proceed(to, s, b)))
            elif kind == "op":
                name = NAMES.get(i[1])
                if name in VALUED:
                    args, s = self.take(VALUED[name], s)
                    out.append(("given", new, name, self.split(False, args)))
                    s, new = [("v", new), *s], new + 1
                elif name in SILENT:
                    args, s = self.take(SILENT[name], s)
                    out.append(("done", name, self.split(False, args)))
                elif name in FINAL:
                    return [*out, ("final", name, self.split(False, self.take(FINAL[name], s)[0]))]
                else:
                    raise Stuck(f"instruction {i[1]:#x}")
            b.high = max(b.high, len(s))
        return [*out, ("goto", at, self.proceed(at, s, b))]

    def quit(self, at, s, b):
        to = self.get(at)
        args, rest = self.take(to.words, s)
        b.needs.append((len(rest), at))
        return self.split(False, args)

    def leap(self, to, s, b):
        if to == "back":
            return ("return", self.split(False, s))
        if not isinstance(to, int):
            raise Stuck("a jump to an unknown place")
        target = self.get(to)
        if target.kind == "ending":
            return ("leave", to, self.quit(to, s, b))
        if target.kind != "function":
            return ("goto", to, self.proceed(to, s, b))
        args, rest = self.take(target.words, s)
        if not rest or not isinstance(rest[0], int):
            raise Stuck("a call without an address to return to")
        after = self.get(rest[0])
        kept = self.split(after.inside, rest[1:])
        b.needs += [(len(rest) - 1, to), (0, rest[0])]
        return ("call", to, self.split(False, args), rest[0], kept)


def show(b):
    def word(x):
        return f"v{x[1]}" if isinstance(x, tuple) else (str(x) if x < 1000 else hex(x))

    def words(xs):
        return "(" + ", ".join(map(word, xs)) + ")"

    lines = [f"{b.kind} {b.at}({', '.join(f'v{i}' for i in range(b.words))})  # room {b.room}"]
    for s in b.body:
        match s:
            case ("given", r, name, xs):
                lines.append(f"  v{r} = {name}{words(xs)}")
            case ("done" | "final", name, xs):
                lines.append(f"  {name}{words(xs)}")
            case ("branch" | "guard", x, l, xs):
                lines.append(f"  if {word(x)} goto {l}{words(xs)}")
            case ("call", f, xs, k, ys):
                lines.append(f"  {f}{words(xs)} then {k}(results, {words(ys)[1:-1]})")
            case ("return", xs):
                lines.append(f"  return {words(xs)}")
            case ("goto" | "leave", l, xs):
                lines.append(f"  goto {l}{words(xs)}")
            case _:
                lines.append(f"  {s}")
    return "\n".join(lines)


def lifted(emitter, code):
    """The blocks of what this emitter just made."""
    notes = {at: emitter.notes[label] for label, at in emitter.places.items() if label in emitter.notes}
    end = emitter.places.get(emitter.rest, len(code))
    return Lifter(blocks(code, notes, end)).run()
