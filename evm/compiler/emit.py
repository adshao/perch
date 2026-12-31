# SPDX-License-Identifier: Apache-2.0
"""Turn lowered code into the EVM's bytecode, with one template for each statement.

Each register is a word of memory at a fixed address. A function's words come after
those of everything that can call it, so no call overwrites them. Between
statements, the stack only holds where the function returns to.
"""

from dataclasses import replace

from improve import calls, ends, mapped, order, parts, simplify, uses, walk, writes
from mir import require

CODES = {
    name: first + i
    for first, names in {
        0x00: "STOP ADD MUL SUB DIV SDIV MOD SMOD ADDMOD MULMOD EXP SIGNEXTEND",
        0x10: "LT GT SLT SGT EQ ISZERO AND OR XOR NOT BYTE SHL SHR SAR CLZ",
        0x20: "KECCAK256",
        0x30: "ADDRESS BALANCE ORIGIN CALLER CALLVALUE CALLDATALOAD CALLDATASIZE CALLDATACOPY CODESIZE CODECOPY "
        "GASPRICE EXTCODESIZE EXTCODECOPY RETURNDATASIZE RETURNDATACOPY EXTCODEHASH",
        0x40: "BLOCKHASH COINBASE TIMESTAMP NUMBER PREVRANDAO GASLIMIT CHAINID SELFBALANCE BASEFEE BLOBHASH "
        "BLOBBASEFEE",
        0x50: "POP MLOAD MSTORE MSTORE8 SLOAD SSTORE JUMP JUMPI PC MSIZE GAS JUMPDEST TLOAD TSTORE MCOPY PUSH0",
        0x80: "DUP1",
        0x90: "SWAP1",
        0xA0: "LOG0 LOG1 LOG2 LOG3 LOG4",
        0xF0: "CREATE CALL CALLCODE RETURN DELEGATECALL CREATE2",
        0xFA: "STATICCALL",
        0xFD: "REVERT INVALID SELFDESTRUCT",
    }.items()
    for i, name in enumerate(names.split())
}
# Words for hashing, then the address of the memory that is still free.
FREE = 64
FRAMES = 96


def push(n):
    if n == 0:
        return bytes([CODES["PUSH0"]])
    size = (n.bit_length() + 7) // 8
    return bytes([0x5F + size]) + n.to_bytes(size, "big")


def plain(e):
    """The same without what no instruction does."""
    if not isinstance(e, tuple):
        return e
    e = tuple(map(plain, e))
    if e[0] == "LEN":
        return ("MLOAD", e[1])
    if e[0] in ("CMP", "SCMP"):
        sign = e[0][:-3]
        return ("ADD", 1, ("SUB", (sign + "GT", *e[1:]), (sign + "LT", *e[1:])))
    return e


class Emitter:
    def __init__(self, functions, entry, attached=b""):
        self.attached = attached
        functions = {name: replace(f, body=mapped(f.body, plain)) for name, f in functions.items()}
        self.functions, self.entry = functions, entry
        self.names = order(functions, entry)[::-1]
        self.code, self.labels = [], 0
        # For `lifter`: the words on the stack at each label, and what kind of block starts there.
        self.notes, self.places = {}, {}
        self.place()

    def place(self):
        """Give every function its memory, after that of all that can call it."""
        self.bases = {}
        for name in self.names:
            self.bases.setdefault(name, FRAMES)
            end = self.bases[name] + self.extent(name)
            for g in calls(self.functions[name]):
                self.bases[g] = max(self.bases.get(g, FRAMES), end)
        self.end = max(self.bases[n] + self.extent(n) for n in self.names)

    def extent(self, name):
        """The bytes of a function's registers, its results if there are several, and its memory."""
        f = self.functions[name]
        return 32 * (len(self.slots(name)) + (f.results if f.results > 1 else 0) + f.words)

    def slots(self, name):
        """The registers that the code uses, the most used first, each with its position."""
        f = self.functions[name]
        if not hasattr(f, "slots"):
            counts = dict.fromkeys(f.params, 0)
            for s in walk(f.body):
                for e in parts(s):
                    uses(e, counts)
                if s[0] in ("set", "call"):
                    for r in writes(s):
                        counts[r] = counts.get(r, 0) + 1
            f.slots = {r: i for i, r in enumerate(sorted(counts, key=lambda r: (-counts[r], r)))}
        return f.slots

    def register(self, name, r):
        return self.bases[name] + 32 * self.slots(name)[r]

    def result(self, name, i):
        return self.bases[name] + 32 * (len(self.slots(name)) + i)

    def memory(self, name):
        f = self.functions[name]
        return self.result(name, f.results if f.results > 1 else 0)

    # Pieces of code: bytes, ("push", label) and ("label", label).

    def op(self, name):
        self.code.append(bytes([CODES[name]]))

    def label(self):
        self.labels += 1
        return self.labels

    def jump(self, label, name="JUMP"):
        self.code.append(("push", label))
        self.op(name)

    def expression(self, e):
        if isinstance(e, int):
            self.code.append(push(e))
        elif e[0] == "r":
            self.code.append(push(self.register(self.name, e[1])))
            self.op("MLOAD")
        elif e[0] == "frame":
            self.code.append(push(self.memory(self.name) + e[1]))
        elif e[0] == "code":
            self.code.append(self.attachment(e[1]))
        elif e[0] == "FREE":
            self.code.append(push(FREE))
            self.op("MLOAD")
        else:
            require(e[0] in CODES, f"{self.name} needs {e} at run time")
            for x in reversed(e[1:]):
                self.expression(x)
            self.op(e[0])

    def attachment(self, what):
        """Where the attached code starts or ends, or its size."""
        return push(len(self.attached)) if what == "size" else ("push", self.rest if what == "start" else self.last)

    def store(self, address):
        self.code.append(push(address))
        self.op("MSTORE")

    def body(self, body, targets):
        for s in body:
            self.statement(s, targets)

    def statement(self, s, targets):
        kind = s[0]
        if kind == "set":
            self.expression(s[2])
            self.store(self.register(self.name, s[1]))
        elif kind in ("do", "stop"):
            for e in reversed(s[2:]):
                self.expression(e)
            self.op(s[1]) if s[1] != "FREE" else self.store(FREE)
        elif kind == "exit":
            self.jump(targets[-1 - s[1]])
        elif kind == "if":
            self.branch(s, targets)
        elif kind == "block":
            after = self.label()
            self.body(s[1], [*targets, after])
            self.mark(after)
        elif kind == "loop":
            top = self.label()
            self.mark(top)
            self.body(s[1], [*targets, top])
            if not ends(s[1]):
                self.jump(top)
        elif kind == "return":
            self.leave(s[1])
        elif kind == "panic":
            self.expression(s[1])
            self.jump(self.panic)
        else:
            self.call(*s[1:])

    def mark(self, label, words=None, kind="block"):
        self.code.append(("label", label))
        inside = kind == "function" or (kind == "block" and self.name != self.entry)
        self.notes[label] = (self.height() if words is None else words, inside, kind)

    def height(self):
        return 0

    def branch(self, s, targets):
        _, c, then, other = s
        if len(then) == 1 and then[0][0] == "exit":
            self.expression(c)
            self.jump(targets[-1 - then[0][1]], "JUMPI")
            self.body(other, targets)
            return
        after = self.label()
        if not then:
            self.expression(c)
            self.jump(after, "JUMPI")
            self.body(other, targets)
        elif not other:
            self.expression(simplify(("ISZERO", c)))
            self.jump(after, "JUMPI")
            self.body(then, targets)
        else:
            left = self.label()
            self.expression(c)
            self.jump(left, "JUMPI")
            self.body(other, targets)
            if not ends(other):
                self.jump(after)
            self.mark(left)
            self.body(then, targets)
        self.mark(after)

    def leave(self, results):
        require(self.name != self.entry, "the entry returns")
        for e in results:
            self.expression(e)
        if len(results) == 1:
            self.op("SWAP1")
        else:
            for i in reversed(range(len(results))):
                self.store(self.result(self.name, i))
        self.op("JUMP")

    def call(self, name, arguments, results):
        for e in arguments:
            self.expression(e)
        for r in reversed(self.functions[name].params):
            self.store(self.register(name, r))
        back = self.label()
        self.code.append(("push", back))
        self.jump(self.starts[name])
        self.mark(back, len(results) if len(results) == 1 else 0)
        if len(results) == 1:
            self.store(self.register(self.name, results[0]))
        else:
            for i, r in enumerate(results):
                self.code.append(push(self.result(name, i)))
                self.op("MLOAD")
                self.store(self.register(self.name, r))

    def run(self):
        self.starts = {name: self.label() for name in self.names}
        self.panic, self.rest, self.last = self.label(), self.label(), self.label()
        self.code.append(push(self.end))
        self.store(FREE)
        for name in self.names:
            self.name = name
            if name != self.entry:
                self.mark(self.starts[name], 0, "function")
            self.body(self.functions[name].body, [])
        return self.finish()

    def finish(self):
        if any(c == ("push", self.panic) for c in self.code):
            # The panic's code is on the stack.
            self.mark(self.panic, 1, "ending")
            self.code += [push(0x4E487B71 << 224), push(0)]
            self.op("MSTORE")
            self.store(4)
            self.code += [push(36), push(0)]
            self.op("REVERT")
        if self.attached:
            self.code += [("place", self.rest), self.attached]
        self.code.append(("place", self.last))
        return assemble(self.code, self.places)


def assemble(code, places):
    """Put the labels' addresses in, each with two bytes. They are left in `places`."""
    used = {c[1] for c in code if c[0] == "push" and isinstance(c, tuple)}
    code = [c for c in code if not (isinstance(c, tuple) and c[0] == "label" and c[1] not in used)]
    at = 0
    for c in code:
        if isinstance(c, bytes):
            at += len(c)
        elif c[0] == "push":
            at += 3
        else:
            places[c[1]] = at
            at += c[0] == "label"
    require(at < 1 << 16, "the code is too long for its jumps")
    out = b""
    for c in code:
        if isinstance(c, bytes):
            out += c
        elif c[0] == "push":
            out += b"\x61" + places[c[1]].to_bytes(2, "big")
        elif c[0] == "label":
            out += bytes([CODES["JUMPDEST"]])
    return out


def emit(functions, entry, attached=b""):
    return Emitter(functions, entry, attached).run()
