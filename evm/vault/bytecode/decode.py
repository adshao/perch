# SPDX-License-Identifier: Apache-2.0
"""Read guarded storage transitions from checked MIR and emit one runtime.

A function takes three `&mut u128` and one `u128` and returns a `bool`. False
leaves early, before the first write. Both the decoder and the emitter are
untrusted: AnTT encodes the decoded flow again and proves the runtime.
"""

from mir import OPS, TAIL, U128, Reader, push, raw_list, require

REFS, ARG, RESULT = 3, 3, 4


def decode(data):
    """Return the local types and the operations of one function record."""
    r = Reader(data)
    require(r.take(2) == bytes(2), "generic signature")
    arity, signature = raw_list(r)
    require(arity == 4 and signature == b"\x05" * 3 + U128, "signature")
    require(r.number(1) == 1, "result type")
    count, packed = raw_list(r)
    t = Reader(packed)
    types = []
    for _ in range(count - 8):
        tag = t.number(1)
        require(tag == 1 or (tag == 6 and t.number(1) == 4), "local type")
        types.append(tag)
    require(t.take(9) == TAIL, "locals trailer")
    t.end()
    require(r.number(1) == 0, "nested declarations")
    n, body = raw_list(r)
    r.end()
    b = Reader(body)
    known, ops = {ARG}, []

    def arg():
        tag = b.number(1)
        if tag == 0:
            i = b.number(1)
            require(i in known, "register before its definition")
            return ("reg", i)
        require(tag == 1 and b.take(2) == U128, "operand")
        return ("num", b.number(8))

    def slot():
        require(b.number(1) == 0, "place")
        s = b.number(1)
        require(s < REFS and b.take(2) == U128, "slot")
        return s

    for _ in range(n - 2):
        tag = b.number(1)
        if tag == 0:
            d, kind = b.number(1), b.number(1)
            require(d not in known and RESULT < d, "destination")
            if kind == 0:
                ops.append(("move", d, arg()))
            elif kind == 13:
                s = slot()
                require(b.number(1) == 0, "projection")
                ops.append(("fetch", d, s))
            else:
                require(kind == 2, "assignment")
                op = b.number(1)
                require(op in OPS and (op == 23 or b.number(1) == 0), "operator")
                require(b.take(2) == U128, "operand type")
                ops.append(("calc", op, d, arg(), arg()))
            known.add(d)
        elif tag == 8:
            require(b.number(1) == 0, "guard")
            ops.append(("deny", b.number(1)))
            require(b.take(17) == bytes.fromhex("020b0000000d0101" + "00" * 9), "early return")
        else:
            require(tag == 1, "statement")
            s = slot()
            require(b.number(1) == 0, "projection")
            ops.append(("write", s, arg()))
    end = bytes([0, RESULT, 0, 1, 1, 1]) + bytes(7) + bytes([13, 0, RESULT])
    require(b.take(16) == end, "final result")
    b.end()
    return types, ops


def body(ops, fail):
    """Registers live in memory at 32 times their number."""
    code = bytearray()

    def get(a):
        kind, v = a
        if kind == "num":
            code.extend(push(v))
        elif v == ARG:
            code.extend(b"\x60\x04\x35")
        else:
            code.extend(push(32 * v) + b"\x51")

    def save(d):
        code.extend(push(32 * d) + b"\x52")

    for op, *a in ops:
        if op == "move":
            get(a[1])
            save(a[0])
        elif op == "fetch":
            code.extend(push(a[1]) + b"\x54")
            save(a[0])
        elif op == "calc":
            get(a[3])
            get(a[2])
            code.append(OPS[a[0]])
            save(a[1])
        elif op == "deny":
            get(("reg", a[0]))
            code.extend(b"\x61" + fail.to_bytes(2, "big") + b"\x57")
        else:
            get(a[1])
            code.extend(push(a[0]) + b"\x55")
    return bytes(code) + bytes.fromhex("60015f5260205ff3")


def emit(functions):
    """A complete runtime from (selector, operations) pairs."""
    size = 5 + 8 + 5 + 11 * len(functions) + 4
    fail = size - 4
    head = b"\x34\x61" + fail.to_bytes(2, "big") + b"\x57"
    head += b"\x60\x24\x36\x10\x61" + fail.to_bytes(2, "big") + b"\x57"
    head += bytes.fromhex("5f3560e01c")
    parts, at = [], size
    for selector, ops in functions:
        head += b"\x80\x63" + selector.to_bytes(4, "big") + b"\x14\x61" + at.to_bytes(2, "big") + b"\x57"
        parts.append(b"\x5b" + body(ops, fail))
        at += len(parts[-1])
    head += bytes.fromhex("5b5f5ffd")
    require(len(head) == size, "layout")
    return head + b"".join(parts)
