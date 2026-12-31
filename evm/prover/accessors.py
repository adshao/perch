# SPDX-License-Identifier: Apache-2.0
"""Decode a vault from checked MIR and emit one runtime.

The accessors that a contract's main.rt names become storage operations.
The decoder and the emitter are untrusted, except for the signature and local
types of each record, which only the decoder reads.
"""

from mir import OPS, TAIL, U128, Reader, one, pinned, push, raw_list, require

# Which slot each number of the vault is in.
SLOTS = {"assets": 0, "supply": 1, "lock": 4}
# The kinds of an accessor's arguments and result, and the operation that it becomes.
CALLS = {
    "same": ("aa", "b", lambda d, a: ("same", d, *a)),
    "held": ("fa", "n", lambda d, a: ("held", d, *a)),
    "set_held": ("fan", "u", lambda d, a: ("setHeld", d, *a)),
    "pull": ("fan", "u", lambda d, a: ("ask", 1, d, *a)),
    "pay": ("fan", "u", lambda d, a: ("ask", 0, d, *a)),
    "tell": ("fann", "u", lambda d, a: ("inform", d, *a)),
}
for _name, _slot in SLOTS.items():
    CALLS[_name] = ("f", "n", lambda d, a, s=_slot: ("total", s, d, *a))
    CALLS["set_" + _name] = ("fn", "u", lambda d, a, s=_slot: ("setTotal", s, d, *a))
# u128, u32, their pair (an address) and then the vault. `kinds` relies on the order.
TERMS = bytes.fromhex("0006040006020440be3f457acc155503020000000001" + "04")


def load(crate, names):
    """The records of some functions, and the numbers of everything that they mention."""
    items = pinned(crate)
    here = {x.name.removeprefix(crate + "::") for x in items if x.kind == "fn"}
    find = lambda n: one(items, "fn", f"{crate}::{n}")  # noqa: E731
    idents = {n: find(n).ident for n in (*(n for n in CALLS if n in here), *names)}
    idents["Vault"] = one(items, "decl", crate + "::Vault").ident
    return {n: find(n).data for n in names}, idents


def kinds(data, count):
    """The types of `count` registers: b(ool), n(umber), a(ddress), f(rame), u(nit)."""
    r, out = Reader(data), ""
    for _ in range(count):
        tag = r.number(1)
        if tag in (6, 9):
            require(r.number(1) == (4 if tag == 6 else 2), "type")
        out += {0: "u", 1: "b", 5: "f", 6: "n", 9: "a"}[tag]
    return out, data[r.pos :]


def decode(data, idents):
    """Return the length of the header, the result register and the operations."""
    r = Reader(data)
    require(r.number(1) == 0, "generic record")
    _, terms = raw_list(r)
    require(terms == TERMS + idents["Vault"].to_bytes(8, "little") + b"\0", "types")
    arity, signature = raw_list(r)
    kind, rest = kinds(signature, arity)
    require(kind in ("fan", "faan") and not rest, "signature")
    require(r.number(1) == 1, "result type")
    count, packed = raw_list(r)
    local, rest = kinds(packed, count - 8)
    require(rest == TAIL, "locals trailer")
    require(r.number(1) == 0, "nested declarations")
    head = r.pos
    n, body = raw_list(r)
    r.end()
    require(local[0] == "b", "result register")
    b, types = Reader(body), kind + local
    names = {idents[k]: k for k in CALLS if k in idents}
    known, ops = set(range(arity)), []

    def reg(want):
        i = b.number(1)
        require(i in known and types[i] in want, "register")
        return i

    def arg(want):
        tag = b.number(1)
        if tag == 0:
            return ("reg", reg(want))
        require(tag == 1 and b.take(2) == U128, "operand")
        return ("num", b.number(8))

    def define(want):
        d = b.number(1)
        require(d not in known and types[d] in want, "destination")
        return d

    def operands(values, want):
        """The arguments of a call: registers, or numbers that main.rt spells out."""
        v, out = Reader(values), []
        for w in want:
            if v.number(1) == 0:
                i = v.number(1)
                require(i in known and types[i] == w, "arguments")
                out.append(i)
            else:
                require(w == "n" and v.take(2) == U128, "argument")
                out.append(("num", v.number(8)))
        v.end()
        return out

    for _ in range(n - 2):
        tag = b.number(1)
        if tag == 0:
            d = define("naufb")
            kind_ = b.number(1)
            if kind_ == 0:
                ops.append(("move", d, arg(types[d])))
            elif kind_ == 14:
                require(types[d] == "f" and b.take(5) == bytes.fromhex("0000090300"), "borrow")
                ops.append(("borrow", d))
            else:
                require(kind_ == 2, "assignment")
                op = b.number(1)
                require(op in OPS and (op == 23 or b.number(1) == 0), "operator")
                require(types[d] == ("b" if op == 23 else "n"), "result of an operator")
                require(b.take(2) == U128, "operand type")
                ops.append(("calc", op, d, arg("n"), arg("n")))
            known.add(d)
        elif tag == 4:
            d = b.number(1)
            require(b.number(1) == 0, "direct call")
            name = names[b.number(8)]
            require(b.number(1) == 0, "call")
            want, out, make = CALLS[name]
            size, values = raw_list(b)
            require(size == len(want), "arity")
            regs = operands(values, want)
            require(d not in known and types[d] == out, "call result")
            ops.append(make(d, regs))
            known.add(d)
        else:
            require(tag == 8 and b.number(1) == 0, "guard")
            flag = reg("b")
            require(b.take(8) == bytes.fromhex("020b0000000d0101"), "early return")
            value = b.number(1)
            require(value < 2 and b.take(8) == bytes(8), "early result")
            ops.append(("leave", flag, value))
    end = bytes([0, arity, 0, 1, 1, 1]) + bytes(7) + bytes([13, 0, arity])
    require(b.take(16) == end, "final result")
    b.end()
    return head, arity, ops


# transfer(address,uint256) and transferFrom(address,address,uint256)
TOKEN = {0: 0xA9059CBB, 1: 0x23B872DD}
# onLoan(uint256,uint256), which a borrower answers
TELL = 0x22364784
# Calldata offsets for registers 2 and 3. Register 1 is the caller.
INPUT = {2: 4, 3: 36}


def body(ops, fail, done, bubble):
    code = bytearray()
    top = 32 * (1 + max((x for _, *a in ops for x in a if isinstance(x, int)), default=0))

    def get(a):
        kind, v = a if isinstance(a, tuple) else ("reg", a)
        if kind == "num":
            code.extend(push(v))
        elif v == 1:
            code.append(0x33)
        elif v in INPUT:
            code.extend(push(INPUT[v]) + b"\x35")
        else:
            code.extend(push(32 * v) + b"\x51")

    def save(d):
        code.extend(push(32 * d) + b"\x52")

    def slot(who):
        get(who)
        code.extend(bytes.fromhex("5f52600260205260405f20"))

    for op, *a in ops:
        if op == "move":
            # Only addresses and numbers are copied, and both fit one word.
            get(a[1])
            save(a[0])
        elif op == "calc":
            get(a[3])
            get(a[2])
            code.append(OPS[a[0]])
            save(a[1])
        elif op == "same":
            get(a[2])
            get(a[1])
            code.append(0x14)
            save(a[0])
        elif op == "total":
            code.extend(push(a[0]) + b"\x54")
            save(a[1])
        elif op == "held":
            slot(a[2])
            code.append(0x54)
            save(a[0])
        elif op == "setTotal":
            get(a[3])
            code.extend(push(a[0]) + b"\x55")
        elif op == "setHeld":
            get(a[3])
            slot(a[2])
            code.append(0x55)
        elif op == "leave":
            get(a[0])
            code.extend(b"\x61" + (done if a[1] else fail).to_bytes(2, "big") + b"\x57")
        elif op in ("ask", "inform"):
            # The selector and the arguments go above the registers.
            if op == "ask":
                kind, _, _, who, amount = a
                words = [who, *([None] if kind else []), amount]
                target, selector = push(3) + b"\x54\x73" + b"\xff" * 20 + b"\x16", TOKEN[kind]
            else:
                who, *words = a[2:]
                target, selector = None, TELL
            code.extend(b"\x7f" + (selector << 224).to_bytes(32, "big") + push(top) + b"\x52")
            for i, word in enumerate(words):
                if word is None:
                    code.append(0x30)
                else:
                    get(word)
                code.extend(push(top + 4 + 32 * i) + b"\x52")
            size = 4 + 32 * len(words)
            code.extend(push(32) + push(top) + push(size) + push(top) + push(0))
            if target:
                code.extend(target)
            else:
                get(who)
            code.extend(b"\x5a\xf1")
            # A failed call forwards its error. A good one has to answer 1.
            code.extend(b"\x15\x61" + bubble.to_bytes(2, "big") + b"\x57")
            code.extend(push(32) + b"\x3d\x10\x61" + fail.to_bytes(2, "big") + b"\x57")
            code.extend(
                push(1) + push(top) + b"\x51\x14\x15\x61" + fail.to_bytes(2, "big") + b"\x57"
            )
    return bytes(code) + b"\x61" + done.to_bytes(2, "big") + b"\x56"


def emit(functions):
    """A runtime from (selector, arity, operations) triples."""
    finish = bytes.fromhex("5b60015f5260205ff3")
    revert, forward = bytes.fromhex("5b5f5ffd"), bytes.fromhex("5b3d5f5f3e3d5ffd")
    size = 10 + 11 * len(functions) + len(revert + forward + finish)
    done = size - len(finish)
    bubble = done - len(forward)
    fail = bubble - len(revert)
    to_fail = b"\x61" + fail.to_bytes(2, "big") + b"\x57"
    head, parts, at = b"\x34" + to_fail + bytes.fromhex("5f3560e01c"), [], size
    for selector, arity, ops in functions:
        head += (
            b"\x80\x63"
            + selector.to_bytes(4, "big")
            + b"\x14\x61"
            + at.to_bytes(2, "big")
            + b"\x57"
        )
        short = push(4 + 32 * (arity - 2)) + b"\x36\x10" + to_fail
        # An address argument must not have bits above the 160th.
        clean = bytes.fromhex("60043560a01c") + to_fail if arity == 4 else b""
        parts.append(b"\x5b" + short + clean + body(ops, fail, done, bubble))
        at += len(parts[-1])
    head += revert + forward + finish
    require(len(head) == size, "layout")
    return head + b"".join(parts)
